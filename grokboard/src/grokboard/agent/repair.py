"""Bounded repair turns. The model replaces the CircuitSpec. It never sees copper."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from grokboard.agent.client import ModelReplyError, NotLoggedIn, looks_like_kicad, parse_model
from grokboard.models.catalog import load_catalog
from grokboard.models.circuit import CircuitSpec, ExtraPartsForbidden, normalize_circuit
from grokboard.models.run import NormalizedViolation

MAX_REPAIRS = 3

_INSTRUCTIONS = (
    "Replace the circuit with one complete CircuitSpec. "
    "Use only placeable catalog ids. Do not emit gnd, p5v, p3v3, or pwr_flag as parts. "
    "If a violation says two courtyards overlap or a part is off the board, move those parts. "
    "Keep at least 2 mm between courtyard boxes and at least 2 mm inside the outline. "
    "Do not return KiCad S-expressions, .dsn, .ses, track points, or via coordinates. "
    "Keep layer_count at 2 and the outline rectangular."
)


@dataclass
class StageOutcome:
    repairs: int
    passed: bool


def run_bounded_repairs(
    check_fn: Callable[[], bool],
    repair_fn: Callable[[int], None],
    *,
    max_repairs: int = MAX_REPAIRS,
) -> StageOutcome:
    """Run a stage. Attempt 0 is the first check. Repairs stop at 3."""
    cap = min(max_repairs, MAX_REPAIRS)
    if cap < 0:
        cap = 0
    passed = bool(check_fn())
    repairs = 0
    while not passed and repairs < cap:
        repairs += 1
        repair_fn(repairs)
        passed = bool(check_fn())
    if repairs > MAX_REPAIRS:
        raise RuntimeError("repair counter exceeded 3")
    return StageOutcome(repairs=repairs, passed=passed)


def _payload(spec: CircuitSpec, violations: list[NormalizedViolation]) -> str:
    catalog = [
        {"id": part.id, "role": part.role, "keywords": part.keywords, "placeable": part.placeable}
        for part in load_catalog()
    ]
    body = {
        "circuit": spec.model_dump(mode="json"),
        "violations": [item.model_dump() for item in violations],
        "catalog": catalog,
    }
    text = json.dumps(body)
    if looks_like_kicad(text):
        raise ModelReplyError("repair payload contained KiCad text")
    return text


def request_replacement(
    spec: CircuitSpec,
    violations: list[NormalizedViolation],
    *,
    forbid_extra_parts: bool = False,
    max_turns: int | None = 1,
    cwd: Path | None = None,
    image: Path | None = None,
    parse=None,
) -> CircuitSpec | None:
    """Ask for a full replacement spec. ``None`` means the reply did not parse.

    Schematic repair keeps ``max_turns=1``. Board repair passes ``max_turns=None``
    and, when a render exists, ``image`` so the session uses ``--prompt-json``.
    """
    if parse is None:
        def caller(fmt, instructions, content):
            return parse_model(
                fmt,
                instructions,
                content,
                max_turns=max_turns,
                cwd=cwd,
                image=image,
            )
    else:
        caller = parse
    try:
        parsed = caller(CircuitSpec, _INSTRUCTIONS, _payload(spec, violations))
    except (ModelReplyError, ExtraPartsForbidden, NotLoggedIn):
        return None
    except Exception as exc:
        if looks_like_kicad(str(exc)):
            return None
        return None
    if not isinstance(parsed, CircuitSpec):
        return None
    try:
        return normalize_circuit(parsed, forbid_extra_parts=forbid_extra_parts)
    except ExtraPartsForbidden:
        return None
