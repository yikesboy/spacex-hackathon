"""Wrappers for the KiCad 10 CLI commands in the tool contract.

Exit code 5 means the JSON report contains violations. It is not a crash.
Error severity fails an attempt. Warning severity is stored and does not.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from grokboard.models.run import NormalizedViolation
from grokboard.toolchain import kicad_cli

_REF = re.compile(r"\b([A-Z]{1,4}\d+)\b")
GERBER_LAYERS = "F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,Edge.Cuts"
_VIOLATION_EXIT = 5


class KicadToolError(RuntimeError):
    """``kicad-cli`` exited with a code other than 0 or 5."""


@dataclass
class ToolResult:
    returncode: int
    stdout: str
    stderr: str
    json_body: dict | None = None
    violations: list[NormalizedViolation] = field(default_factory=list)
    error_count: int = 0
    warning_count: int = 0
    crashed: bool = False


def _cli() -> str:
    path = kicad_cli()
    if path is None:
        raise KicadToolError("kicad-cli was not found")
    return str(path)


def _run(args: list[str]) -> ToolResult:
    proc = subprocess.run(
        [_cli(), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    crashed = proc.returncode not in (0, _VIOLATION_EXIT)
    return ToolResult(
        returncode=proc.returncode,
        stdout=proc.stdout,
        stderr=proc.stderr,
        crashed=crashed,
    )


def _refs_from(text: str) -> list[str]:
    found: list[str] = []
    for match in _REF.findall(text or ""):
        if match not in found:
            found.append(match)
    return found


def _collect_raw(body: dict) -> list[dict]:
    raw: list[dict] = []
    if isinstance(body.get("violations"), list):
        raw.extend(item for item in body["violations"] if isinstance(item, dict))
    for sheet in body.get("sheets") or []:
        if isinstance(sheet, dict) and isinstance(sheet.get("violations"), list):
            raw.extend(item for item in sheet["violations"] if isinstance(item, dict))
    return raw


def parse_report(path: Path, source: str) -> ToolResult:
    """Read an ERC or DRC JSON report. Missing file yields a crash result."""
    if not path.is_file():
        return ToolResult(returncode=1, stdout="", stderr=f"missing {path}", crashed=True)
    body = json.loads(path.read_text(encoding="utf-8"))
    violations: list[NormalizedViolation] = []
    errors = 0
    warnings = 0
    for item in _collect_raw(body):
        severity = str(item.get("severity", "error")).lower()
        if severity not in {"error", "warning"}:
            continue
        description = str(item.get("description") or item.get("message") or "")
        code = str(item.get("type") or item.get("code") or "violation")
        refs = _refs_from(description)
        for nested in item.get("items") or []:
            if isinstance(nested, dict):
                refs.extend(
                    ref
                    for ref in _refs_from(str(nested.get("description", "")))
                    if ref not in refs
                )
        violations.append(
            NormalizedViolation(
                source=source,  # type: ignore[arg-type]
                severity=severity,  # type: ignore[arg-type]
                code=code,
                message=description or code,
                refs=refs,
            )
        )
        if severity == "error":
            errors += 1
        else:
            warnings += 1
    return ToolResult(
        returncode=0,
        stdout="",
        stderr="",
        json_body=body,
        violations=violations,
        error_count=errors,
        warning_count=warnings,
    )


def _with_report(result: ToolResult, output: Path, source: str) -> ToolResult:
    if result.crashed:
        detail = (result.stderr or result.stdout or "kicad-cli failed").strip()
        result.violations = [
            NormalizedViolation(
                source=source,  # type: ignore[arg-type]
                severity="error",
                code="tool",
                message=detail[:500],
                refs=[],
            )
        ]
        result.error_count = 1
        return result
    if output.is_file():
        parsed = parse_report(output, source)
        result.json_body = parsed.json_body
        result.violations = parsed.violations
        result.error_count = parsed.error_count
        result.warning_count = parsed.warning_count
    return result


def upgrade_schematic(schematic: Path) -> ToolResult:
    result = _run(["sch", "upgrade", str(schematic)])
    if result.returncode != 0:
        result.crashed = True
    return result


def run_erc(schematic: Path, output: Path) -> ToolResult:
    output.parent.mkdir(parents=True, exist_ok=True)
    result = _run(
        [
            "sch",
            "erc",
            "--format",
            "json",
            "--output",
            str(output),
            "--severity-error",
            "--severity-warning",
            "--units",
            "mm",
            "--exit-code-violations",
            str(schematic),
        ]
    )
    return _with_report(result, output, "erc")


def export_schematic_svg(schematic: Path, output_dir: Path) -> ToolResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    return _run(["sch", "export", "svg", "--output", str(output_dir), str(schematic)])


def run_drc(board: Path, output: Path) -> ToolResult:
    output.parent.mkdir(parents=True, exist_ok=True)
    result = _run(
        [
            "pcb",
            "drc",
            "--format",
            "json",
            "--output",
            str(output),
            "--severity-error",
            "--severity-warning",
            "--units",
            "mm",
            "--schematic-parity",
            "--exit-code-violations",
            str(board),
        ]
    )
    return _with_report(result, output, "drc")


def render_board(board: Path, output: Path) -> ToolResult:
    output.parent.mkdir(parents=True, exist_ok=True)
    # ``-h`` is both help and height. Always pass ``--height``.
    result = _run(
        [
            "pcb",
            "render",
            "--output",
            str(output),
            "--side",
            "top",
            "--quality",
            "basic",
            "--width",
            "1280",
            "--height",
            "720",
            "--rotate",
            "-45,0,45",
            str(board),
        ]
    )
    if result.returncode != 0 or not output.is_file():
        result.crashed = True
        result.error_count = 1
        result.violations = [
            NormalizedViolation(
                source="drc",
                severity="error",
                code="render",
                message=(result.stderr or "pcb render did not write a PNG")[:500],
                refs=[],
            )
        ]
    return result


def export_board_svg(board: Path, output_dir: Path) -> ToolResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    return _run(
        [
            "pcb",
            "export",
            "svg",
            "--output",
            str(output_dir),
            "--layers",
            "F.Cu,B.Cu,Edge.Cuts",
            "--mode-multi",
            str(board),
        ]
    )


def export_gerbers(board: Path, output_dir: Path) -> ToolResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    return _run(
        [
            "pcb",
            "export",
            "gerbers",
            "--output",
            str(output_dir),
            "--layers",
            GERBER_LAYERS,
            str(board),
        ]
    )


def export_drill(board: Path, output_dir: Path) -> ToolResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    return _run(["pcb", "export", "drill", "--output", str(output_dir), str(board)])
