"""Logged-in ``grok -p`` sessions. The child process never sees ``XAI_API_KEY``."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import signal
import subprocess
import uuid
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

MODEL = "grok-4.7"
CLASSIFY_TIMEOUT = 180.0
SESSION_TIMEOUT = 120.0

# Real tool ids. Display names such as Bash and Edit remove nothing and warn.
# Read tools are included because a single circuit-spec turn must be the answer.
_DISALLOWED_TOOLS = ",".join(
    (
        "run_terminal_cmd",
        "task",
        "Agent",
        "spawn_subagent",
        "search_replace",
        "StrReplace",
        "EditNotebook",
        "hashline_edit",
        "write",
        "Delete",
        "read_file",
        "hashline_read",
        "grep",
        "hashline_grep",
        "list_dir",
        "web_search",
        "web_fetch",
        "CallMcpTool",
        "FetchMcpResource",
        "ListMcpResources",
        "GenerateImage",
        "Shell",
        "ReadLints",
        "SwitchMode",
        "AskQuestion",
        "CreatePlan",
    )
)
_SYSTEM_PROMPT = (
    "Reply in this turn with only the structured object for the schema. "
    "Do not call tools, read files, or write KiCad text."
)
_LOGGED_IN_MODES = {"oidc", "oauth"}
_API_KEY_MODES = {"api_key", "apikey", "api", "user", "token"}
_KICAD_TEXT = re.compile(r"\(kicad_(?:sch|pcb)\b|\(segment\b", re.IGNORECASE)

T = TypeVar("T", bound=BaseModel)


class NotLoggedIn(RuntimeError):
    """``grok`` is missing or has no subscription login. The request was not sent."""


class ModelReplyError(RuntimeError):
    """The session did not end as the requested model. Callers count this as a failed repair."""


def looks_like_kicad(text: str) -> bool:
    return bool(_KICAD_TEXT.search(text or ""))


def redact(message: str) -> str:
    key = os.environ.get("XAI_API_KEY", "")
    if key and key in message:
        return message.replace(key, "[redacted]")
    return message


def auth_path() -> Path:
    root = Path(os.environ.get("GROK_HOME", Path.home() / ".grok"))
    return root / "auth.json"


def grok_executable() -> str | None:
    return shutil.which("grok")


def assert_logged_in() -> None:
    """Refuse before a session when the CLI has no oauth or oidc login.

    An ``XAI_API_KEY`` in the parent environment is not a login. The child
    drops that variable so a session cannot bill the API key.
    """
    if grok_executable() is None:
        raise NotLoggedIn("grok is not on PATH, so this request was not sent to a model.")
    path = auth_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise NotLoggedIn("grok is not logged in, so this request was not sent to a model.") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise NotLoggedIn("grok is not logged in, so this request was not sent to a model.") from exc
    if not _has_login(data):
        raise NotLoggedIn("grok is not logged in, so this request was not sent to a model.")


def _has_login(data: object) -> bool:
    records: list[dict] = []
    if isinstance(data, dict):
        if "auth_mode" in data or "refresh_token" in data:
            records.append(data)
        else:
            records.extend(item for item in data.values() if isinstance(item, dict))
    for record in records:
        mode = str(record.get("auth_mode", "")).strip().lower()
        if mode in _API_KEY_MODES:
            continue
        refresh = record.get("refresh_token")
        if isinstance(refresh, str) and refresh.strip() and mode not in _API_KEY_MODES:
            return True
        if mode in _LOGGED_IN_MODES:
            key = record.get("key")
            if isinstance(key, str) and key.strip():
                return True
    return False


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("XAI_API_KEY", None)
    return env


def _user_text(instructions: str, content: object) -> str:
    if isinstance(content, str):
        body = content
    else:
        body = json.dumps(content)
    instructions = instructions.strip()
    body = body.strip()
    if instructions and body:
        return f"{instructions}\n\n{body}"
    return instructions or body


def _content_blocks(text: str, image: Path | None) -> str:
    blocks: list[dict[str, object]] = []
    if image is not None:
        encoded = base64.standard_b64encode(image.read_bytes()).decode("ascii")
        blocks.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": encoded,
                },
            }
        )
    blocks.append({"type": "text", "text": text})
    return json.dumps(blocks)


def _leader_socket() -> Path:
    """A private socket so this session does not join an interactive Grok leader."""
    directory = Path.home() / ".grok"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"leader-grokboard-{os.getpid()}-{uuid.uuid4().hex[:8]}.sock"


def _argv(
    executable: str,
    schema: str,
    *,
    prompt: str | None,
    prompt_json: str | None,
    max_turns: int | None,
    leader_socket: Path,
) -> list[str]:
    # --prompt-json already starts a headless session. Combining it with -p
    # makes this CLI exit before it reads the picture.
    argv = [executable]
    if prompt_json is None:
        argv.append("-p")
    argv.extend(
        [
        "--model",
        MODEL,
        "--system-prompt-override",
        _SYSTEM_PROMPT,
        "--json-schema",
        schema,
        "--output-format",
        "json",
        "--leader-socket",
        str(leader_socket),
        "--no-subagents",
        "--no-plan",
        "--disable-web-search",
        "--disallowed-tools",
        _DISALLOWED_TOOLS,
        ]
    )
    if max_turns is not None:
        argv.extend(["--max-turns", str(max_turns)])
    if prompt_json is not None:
        argv.extend(["--prompt-json", prompt_json])
    else:
        argv.extend(["--", prompt or ""])
    return argv


def _kill_group(proc: subprocess.Popen[str]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def _load_json_object(text: str) -> dict:
    stripped = text.strip()
    if looks_like_kicad(stripped):
        raise ModelReplyError("KiCad S-expression text is not a structured reply")
    start = stripped.find("{")
    if start < 0:
        raise ModelReplyError("grok session did not return JSON")
    try:
        payload, _ = json.JSONDecoder().raw_decode(stripped[start:])
    except json.JSONDecodeError as exc:
        raise ModelReplyError("grok session did not return JSON") from exc
    if not isinstance(payload, dict):
        raise ModelReplyError("grok session did not return JSON")
    return payload


def _structured_field(payload: dict) -> object | None:
    for key in ("structured_output", "structuredOutput"):
        if key in payload and payload[key] is not None:
            return payload[key]
    return None


def _structured_output(payload: dict) -> object:
    value = _structured_field(payload)
    if value is None:
        result = payload.get("result")
        if isinstance(result, dict):
            value = _structured_field(result)
    if value is None:
        raise ModelReplyError("grok session ended without structured_output")
    if isinstance(value, str):
        if looks_like_kicad(value):
            raise ModelReplyError("KiCad S-expression text is not a structured reply")
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ModelReplyError("structured_output was not JSON") from exc
    return value


def parse_model(
    text_format: type[T],
    instructions: str,
    content: object,
    *,
    timeout: float = SESSION_TIMEOUT,
    max_turns: int | None = 1,
    cwd: Path | None = None,
    image: Path | None = None,
) -> T:
    """Run one headless session and validate ``structured_output``.

    ``max_turns=1`` is the circuit-spec session. ``max_turns=None`` omits
    ``--max-turns`` so a PCB session can take several turns. A PCB session,
    and any session with ``image``, sends ``--prompt-json``.
    """
    assert_logged_in()
    executable = grok_executable()
    if executable is None:
        raise NotLoggedIn("grok is not on PATH, so this request was not sent to a model.")
    text = _user_text(instructions, content)
    if looks_like_kicad(text):
        raise ModelReplyError("KiCad S-expression text is not a structured reply")
    use_blocks = image is not None or max_turns is None
    prompt_json = _content_blocks(text, image) if use_blocks else None
    schema = json.dumps(text_format.model_json_schema())
    leader_socket = _leader_socket()
    argv = _argv(
        executable,
        schema,
        prompt=None if use_blocks else text,
        prompt_json=prompt_json,
        max_turns=max_turns,
        leader_socket=leader_socket,
    )
    if any(flag in argv for flag in ("--yolo", "--always-approve")):
        raise ModelReplyError("grok session must not auto-approve tools")
    proc = subprocess.Popen(
        argv,
        cwd=str(cwd) if cwd is not None else None,
        env=_child_env(),
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _kill_group(proc)
            raise ModelReplyError("grok session timed out") from exc
        stdout = stdout or ""
        stderr = stderr or ""
        if looks_like_kicad(stdout) or looks_like_kicad(stderr):
            raise ModelReplyError("KiCad S-expression text is not a structured reply")
    finally:
        for suffix in ("", ".daemon"):
            try:
                leader_socket.with_name(leader_socket.name + suffix).unlink(missing_ok=True)
            except OSError:
                pass
    if proc.returncode != 0:
        detail = redact(stderr.strip() or stdout.strip() or "grok session failed")
        raise ModelReplyError(detail[:500])
    payload = _load_json_object(stdout)
    structured = _structured_output(payload)
    try:
        return text_format.model_validate(structured)
    except ValidationError as exc:
        raise ModelReplyError(redact(str(exc))[:500]) from exc
