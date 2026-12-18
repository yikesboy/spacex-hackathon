"""Headless Freerouting. The SES file is not edited."""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

from grokboard.toolchain import java_bin


class RouteError(RuntimeError):
    """The router timed out or did not write a SES file."""


def freerouting_jar() -> Path | None:
    from grokboard.toolchain import load_local_env

    load_local_env()
    env = os.environ.get("FREEROUTING_JAR", "")
    if not env:
        return None
    path = Path(env)
    return path if path.is_file() else None


def route_board(dsn: Path, project: Path, board: Path, ses: Path, *, timeout: float = 180) -> None:
    jar = freerouting_jar()
    if jar is None:
        raise RouteError("FREEROUTING_JAR is absent")
    java = java_bin()
    if java is None:
        raise RouteError("Java 25 or newer is required to run Freerouting and was not found")
    command = [
        str(java),
        "-jar",
        str(jar),
        "--gui.enabled=false",
        "--feature_flags.offline_mode=true",
        "--router.optimizer.enabled=false",
        "--router.autorouter.max_passes=20",
        "-de",
        f"{dsn}+{project}+{board}",
        "-do",
        str(ses),
    ]
    proc = subprocess.Popen(
        command,
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _kill_group(proc)
        raise RouteError("Freerouting exceeded 180 seconds") from exc
    if proc.returncode not in (0, None) or not ses.is_file():
        raise RouteError("Freerouting did not write a SES file")


def _kill_group(proc: subprocess.Popen[str]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    proc.wait(timeout=5)
