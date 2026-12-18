"""The model client is a logged-in grok session and does not call the HTTP API."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from grokboard.agent.client import ModelReplyError, NotLoggedIn, assert_logged_in, parse_model
from grokboard.models.circuit import RequestDecision
from grokboard.models.inspection import PlacementInspection
from grokboard.pipeline import classify_request, execute

_FAKE = """#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
capture = os.environ.get("GROKBOARD_CAPTURE")
if capture:
    Path(capture).write_text(json.dumps({
        "argv": sys.argv,
        "has_api_key": "XAI_API_KEY" in os.environ,
        "cwd": os.getcwd(),
    }))
delay = os.environ.get("GROKBOARD_SLEEP")
if delay:
    time.sleep(float(delay))
raw = os.environ.get("GROKBOARD_FAKE_STDOUT", "")
sys.stdout.write(raw)
sys.exit(int(os.environ.get("GROKBOARD_EXIT", "0")))
"""


def _login(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "auth.json").write_text(
        json.dumps({"auth_mode": "oidc", "refresh_token": "refresh-token", "key": "session-token"}),
        encoding="utf-8",
    )


def _install_grok(directory: Path) -> Path:
    binary = directory / "grok"
    binary.write_text(_FAKE, encoding="utf-8")
    binary.chmod(0o755)
    return binary


def _env(monkeypatch: pytest.MonkeyPatch, home: Path, binary_dir: Path, **extra: str) -> None:
    monkeypatch.setenv("GROK_HOME", str(home))
    monkeypatch.setenv("PATH", str(binary_dir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("XAI_API_KEY", "sk-test-secret")
    for key, value in extra.items():
        monkeypatch.setenv(key, value)


def test_circuit_session_is_one_turn_and_drops_the_api_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _login(home)
    _install_grok(bindir)
    capture = tmp_path / "capture.json"
    decision = {"accepted": False, "reason": "not a circuit", "circuit": None}
    _env(
        monkeypatch,
        home,
        bindir,
        GROKBOARD_CAPTURE=str(capture),
        GROKBOARD_FAKE_STDOUT=json.dumps({"text": "no", "structured_output": decision}),
    )
    work = tmp_path / "attempt"
    work.mkdir()
    parsed = parse_model(RequestDecision, "Decide.", "a request", timeout=5, max_turns=1, cwd=work)
    assert parsed.accepted is False
    recorded = json.loads(capture.read_text(encoding="utf-8"))
    argv = recorded["argv"]
    assert recorded["has_api_key"] is False
    assert recorded["cwd"] == str(work)
    assert "--max-turns" in argv
    assert argv[argv.index("--max-turns") + 1] == "1"
    assert "--prompt-json" not in argv
    assert "--output-format" in argv
    assert "--json-schema" in argv
    assert "--no-subagents" in argv
    assert "--no-plan" in argv
    assert "--disable-web-search" in argv
    assert "--system-prompt-override" in argv
    assert "--leader-socket" in argv
    denied = argv[argv.index("--disallowed-tools") + 1].split(",")
    assert "read_file" in denied
    assert "run_terminal_cmd" in denied
    assert "Bash" not in denied
    assert "Edit" not in denied
    assert "--yolo" not in argv
    assert "--always-approve" not in argv
    assert "https://api.x.ai" not in " ".join(argv)
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    assert "accepted" in schema["properties"]


def test_pcb_session_sends_the_png_and_omits_max_turns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _login(home)
    _install_grok(bindir)
    capture = tmp_path / "capture.json"
    png = tmp_path / "render.png"
    png.write_bytes(b"png-bytes")
    inspection = {"off_board_refs": [], "overlap_pairs": [], "notes": ["clear"]}
    _env(
        monkeypatch,
        home,
        bindir,
        GROKBOARD_CAPTURE=str(capture),
        GROKBOARD_FAKE_STDOUT=json.dumps({"structured_output": inspection}),
    )
    parsed = parse_model(
        PlacementInspection,
        "Inspect.",
        "outline 0 0 10 10",
        timeout=5,
        max_turns=None,
        cwd=tmp_path,
        image=png,
    )
    assert parsed.notes == ["clear"]
    recorded = json.loads(capture.read_text(encoding="utf-8"))
    argv = recorded["argv"]
    assert "--max-turns" not in argv
    assert "-p" not in argv
    raw = argv[argv.index("--prompt-json") + 1]
    blocks = json.loads(raw)
    assert blocks[0]["type"] == "image"
    assert blocks[0]["source"]["media_type"] == "image/png"
    assert blocks[0]["source"]["data"]
    assert blocks[1]["type"] == "text"
    assert "outline 0 0 10 10" in blocks[1]["text"]
    assert recorded["has_api_key"] is False


def test_camel_case_structured_output_parses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _login(home)
    _install_grok(bindir)
    decision = {"accepted": False, "reason": "not a circuit", "circuit": None}
    _env(
        monkeypatch,
        home,
        bindir,
        GROKBOARD_FAKE_STDOUT=json.dumps({"text": "no", "structuredOutput": decision}),
    )
    parsed = parse_model(RequestDecision, "Decide.", "a request", timeout=5, max_turns=1)
    assert parsed.reason == "not a circuit"


def test_missing_structured_output_is_a_failed_reply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _login(home)
    _install_grok(bindir)
    _env(monkeypatch, home, bindir, GROKBOARD_FAKE_STDOUT=json.dumps({"text": "(kicad_pcb (segment 0))"}))
    with pytest.raises(ModelReplyError, match="KiCad"):
        parse_model(PlacementInspection, "Inspect.", "boxes", timeout=5, max_turns=1)


def test_session_timeout_kills_the_process_group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _login(home)
    _install_grok(bindir)
    _env(monkeypatch, home, bindir, GROKBOARD_SLEEP="30")
    with pytest.raises(ModelReplyError, match="timed out"):
        parse_model(RequestDecision, "Decide.", "wait", timeout=0.4, max_turns=1)


def test_api_key_mode_is_not_a_login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "auth.json").write_text(
        json.dumps({"auth_mode": "api_key", "key": "sk-test"}),
        encoding="utf-8",
    )
    bindir = tmp_path / "bin"
    bindir.mkdir()
    marker = tmp_path / "called"
    binary = bindir / "grok"
    binary.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("GROK_HOME", str(home))
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("XAI_API_KEY", "sk-parent")
    with pytest.raises(NotLoggedIn, match="not logged in"):
        assert_logged_in()
    decision = classify_request("5V supply, pushbutton, and an LED")
    assert decision.accepted is False
    assert "not logged in" in decision.reason
    assert not marker.exists()


def test_live_run_refuses_before_kicad_when_grok_is_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    monkeypatch.setenv("GROK_HOME", str(home))
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    result = execute("5V supply, pushbutton, and an LED that lights while the button is held.", tmp_path / "runs")
    assert result.status == "refused"
    assert result.run_dir is not None
    names = sorted(path.name for path in result.run_dir.iterdir())
    assert names == ["decision.json", "events.jsonl", "request.json"]
    assert "not on PATH" in result.reason
    assert list(result.run_dir.rglob("*.kicad_sch")) == []
    assert list(result.run_dir.rglob("*.zip")) == []
