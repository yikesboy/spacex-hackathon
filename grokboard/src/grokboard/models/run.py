"""Run records, the events log, and the single-active-run lock."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from grokboard.models.circuit import DesignRequest, RequestDecision

RunStatus = Literal[
    "idle",
    "classifying",
    "refused",
    "building_schematic",
    "repairing_schematic",
    "failed_schematic",
    "building_board",
    "repairing_board",
    "failed_board",
    "validated",
]
TERMINAL_STATUSES = {"refused", "failed_schematic", "failed_board", "validated"}
EventName = Literal[
    "classified",
    "spec_ready",
    "attempt_finished",
    "repair_started",
    "terminal",
]


class RunBusy(RuntimeError):
    """A second start was refused because ``runs/ACTIVE`` is held."""


class NormalizedViolation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["erc", "drc", "geometry", "vision"]
    severity: Literal["error", "warning"]
    code: str
    message: str
    refs: list[str] = Field(default_factory=list)


class SchematicRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt: int = Field(ge=0, le=3)
    circuit_path: str
    sch_path: str
    erc_path: str
    error_count: int = Field(ge=0)
    warning_count: int = Field(ge=0)
    passed: bool

    @model_validator(mode="after")
    def passed_only_with_zero_errors(self) -> SchematicRevision:
        if self.passed != (self.error_count == 0):
            raise ValueError("passed is true only when error_count is 0")
        return self


class BoardRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt: int = Field(ge=0, le=3)
    circuit_path: str
    pcb_path: str
    dsn_path: str
    ses_path: str | None = None
    drc_path: str
    render_path: str | None = None
    svg_dir: str
    inspection_path: str
    geometry_defects: list[NormalizedViolation] = Field(default_factory=list)
    error_count: int = Field(ge=0)
    passed: bool

    @model_validator(mode="after")
    def passed_requires_clean_board(self) -> BoardRevision:
        if self.passed and self.error_count != 0:
            raise ValueError("passed is true only when error_count is 0")
        if self.passed and not self.render_path:
            raise ValueError("passed requires a render")
        return self


class RepairAttempt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: Literal["schematic", "board"]
    attempt: int = Field(ge=1, le=3)
    findings: list[NormalizedViolation]
    passed: bool
    circuit_changed: bool


class Run(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    request: DesignRequest
    status: RunStatus = "idle"
    decision: RequestDecision | None = None
    schematic_repairs: int = Field(default=0, ge=0, le=3)
    board_repairs: int = Field(default=0, ge=0, le=3)
    validated_revision: int | None = None
    archive_path: str | None = None
    archive_label: Literal["validated", "not_validated"] | None = None

    @model_validator(mode="after")
    def label_follows_status(self) -> Run:
        if self.archive_label == "validated" and self.status != "validated":
            raise ValueError("archive_label is validated only when status is validated")
        if self.status in TERMINAL_STATUSES and self.status != "validated":
            if self.archive_label == "validated":
                raise ValueError("a failed or refused run is not validated")
        return self


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def append_event(run_dir: Path, event: dict) -> None:
    """Append one JSON line and flush it so the page can read it immediately."""
    path = run_dir / "events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(event)
    payload.setdefault("ts", utc_now())
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def read_events(run_dir: Path) -> list[dict]:
    path = run_dir / "events.jsonl"
    if not path.is_file():
        return []
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def acquire_lock(runs_root: Path, run_id: str) -> None:
    runs_root.mkdir(parents=True, exist_ok=True)
    path = runs_root / "ACTIVE"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as exc:
        holder = path.read_text(encoding="utf-8").strip() if path.is_file() else "unknown"
        raise RunBusy(f"A run is already active ({holder}).") from exc
    os.write(fd, (run_id + "\n").encode())
    os.close(fd)


def release_lock(runs_root: Path, run_id: str) -> None:
    path = runs_root / "ACTIVE"
    if not path.is_file():
        return
    if path.read_text(encoding="utf-8").strip() == run_id:
        path.unlink()


def active_run_id(runs_root: Path) -> str | None:
    path = runs_root / "ACTIVE"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8").strip()
    return text or None
