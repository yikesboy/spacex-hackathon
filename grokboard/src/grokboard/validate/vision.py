"""Placement inspection. Courtyard math is authoritative for the two blocking classes."""

from __future__ import annotations

from pathlib import Path

from grokboard.agent.client import ModelReplyError, parse_model
from grokboard.models.inspection import PlacementInspection
from grokboard.models.run import NormalizedViolation


def geometry_violations(defects: dict) -> list[NormalizedViolation]:
    violations: list[NormalizedViolation] = []
    for ref in defects.get("off_board") or []:
        violations.append(
            NormalizedViolation(
                source="geometry",
                severity="error",
                code="off_board",
                message=f"{ref} courtyard is outside the outline",
                refs=[ref],
            )
        )
    for pair in defects.get("overlaps") or []:
        if len(pair) != 2:
            continue
        left, right = pair
        violations.append(
            NormalizedViolation(
                source="geometry",
                severity="error",
                code="overlap",
                message=f"{left} and {right} courtyards overlap",
                refs=[left, right],
            )
        )
    return violations


def _prompt(defects: dict) -> str:
    lines = ["Courtyard boxes are millimeters, x1 y1 x2 y2, KiCad Y grows downward."]
    outline = defects.get("outline") or []
    if len(outline) == 4:
        lines.append(
            f"outline {outline[0]} {outline[1]} {outline[2]} {outline[3]}"
        )
    for ref, box in (defects.get("courtyards") or {}).items():
        lines.append(f"{ref} {' '.join(str(value) for value in box)}")
    lines.append("Report parts that cross the outline and pairs that overlap.")
    return "\n".join(lines)


def inspect_png(png: Path, defects: dict, *, parse=None) -> PlacementInspection:
    """Send the render and the courtyard list. Drop names the board does not have.

    The default caller is a multi-turn ``grok -p`` session. ``--prompt-json``
    carries the PNG and the courtyard text. ``--max-turns`` is omitted.
    """
    text = _prompt(defects)
    if parse is None:
        def caller(fmt, instructions, payload):
            return parse_model(
                fmt,
                instructions,
                payload,
                max_turns=None,
                cwd=png.parent,
                image=png,
            )
    else:
        caller = parse
    inspection = caller(
        PlacementInspection,
        "Return only a PlacementInspection. Do not return tracks, vias, or KiCad text.",
        text,
    )
    if not isinstance(inspection, PlacementInspection):
        raise ModelReplyError("vision reply did not parse")
    known = set((defects.get("courtyards") or {}))
    off = [ref for ref in inspection.off_board_refs if ref in known]
    pairs: list[tuple[str, str]] = []
    for pair in inspection.overlap_pairs:
        if len(pair) != 2:
            continue
        left, right = pair
        if left in known and right in known:
            pairs.append((left, right))
    return PlacementInspection(off_board_refs=off, overlap_pairs=pairs, notes=list(inspection.notes))


def merge_inspection(
    inspection: PlacementInspection,
    defects: dict,
) -> list[NormalizedViolation]:
    """Geometry always blocks. A model finding blocks only when geometry agrees.

    Model-only findings become notes and do not fail the attempt.
    """
    violations = geometry_violations(defects)
    geo_off = set(defects.get("off_board") or [])
    geo_pairs = {tuple(sorted(pair)) for pair in (defects.get("overlaps") or []) if len(pair) == 2}
    notes = list(inspection.notes)
    for ref in inspection.off_board_refs:
        if ref not in geo_off:
            notes.append(f"model reported {ref} off the board; courtyard geometry does not agree")
    for left, right in inspection.overlap_pairs:
        if tuple(sorted((left, right))) not in geo_pairs:
            notes.append(
                f"model reported overlap {left} and {right}; courtyard geometry does not agree"
            )
    for note in notes:
        violations.append(
            NormalizedViolation(
                source="vision",
                severity="warning",
                code="note",
                message=note,
                refs=[],
            )
        )
    return violations
