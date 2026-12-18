"""Pack one labeled zip. Validated and not-validated names are never both present."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

from grokboard.models.run import TERMINAL_STATUSES
from grokboard.validate import kicad as kicad_tools

VALIDATED_NAME = "grokboard-validated.zip"
NOT_VALIDATED_NAME = "grokboard-not-validated.zip"
# KiCad 10 writes silk as F_Silkscreen / B_Silkscreen when asked for F.SilkS / B.SilkS.
_LAYER_MARKERS = (
    "F_Cu",
    "B_Cu",
    "F_Mask",
    "B_Mask",
    "F_Silkscreen",
    "B_Silkscreen",
    "Edge_Cuts",
)


@dataclass
class PackedArchive:
    label: str
    path: Path


def _attempt_number(path: Path) -> int:
    for part in path.parts:
        if part.startswith("attempt-"):
            try:
                return int(part.split("-", 1)[1])
            except ValueError:
                return -1
    return -1


def _latest(run_dir: Path, name: str) -> Path | None:
    matches = [
        path
        for path in run_dir.rglob(name)
        if "archive" not in path.parts and path.is_file()
    ]
    if not matches:
        return None
    return max(matches, key=lambda path: (_attempt_number(path), path.stat().st_mtime))


def _kicad_files(run_dir: Path) -> list[Path]:
    found: list[Path] = []
    for name in ("board.kicad_pro", "board.kicad_sch", "board.kicad_pcb"):
        path = _latest(run_dir, name)
        if path is not None:
            found.append(path)
    return found


def pack_archive(run_dir: Path, status: str) -> PackedArchive | None:
    """Write the one archive this status is allowed to offer."""
    archive_dir = run_dir / "archive"
    validated = archive_dir / VALIDATED_NAME
    not_validated = archive_dir / NOT_VALIDATED_NAME
    if status not in TERMINAL_STATUSES:
        return None
    if status == "refused" and not _kicad_files(run_dir):
        return None
    if status == "validated":
        label = "validated"
        filename = VALIDATED_NAME
        other = not_validated
    elif status in {"failed_schematic", "failed_board"}:
        if not _kicad_files(run_dir):
            return None
        label = "not_validated"
        filename = NOT_VALIDATED_NAME
        other = validated
    else:
        return None
    if label == "validated" and status != "validated":
        raise RuntimeError("archive_label is validated only when status is validated")

    archive_dir.mkdir(parents=True, exist_ok=True)
    if other.is_file():
        other.unlink()
    destination = archive_dir / filename
    if destination.is_file():
        destination.unlink()

    board = _latest(run_dir, "board.kicad_pcb")
    staging = archive_dir / "_staging"
    if staging.exists():
        for child in staging.iterdir():
            child.unlink()
    else:
        staging.mkdir(parents=True)
    fabricated: list[Path] = []
    if board is not None:
        kicad_tools.export_gerbers(board, staging)
        kicad_tools.export_drill(board, staging)
        fabricated = [path for path in staging.iterdir() if path.is_file()]

    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in _kicad_files(run_dir):
            archive.write(path, arcname=path.name)
        for name in ("erc.json", "drc.json", "render.png"):
            path = _latest(run_dir, name)
            if path is not None:
                archive.write(path, arcname=path.name)
        for path in fabricated:
            if path.suffix.lower() in {".dsn", ".ses"}:
                continue
            archive.write(path, arcname=path.name)
    for child in staging.iterdir():
        child.unlink()
    staging.rmdir()
    return PackedArchive(label=label, path=destination)


def layer_markers() -> tuple[str, ...]:
    return _LAYER_MARKERS
