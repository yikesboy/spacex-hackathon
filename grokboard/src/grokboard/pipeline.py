"""Turn one English request into a checked board, or a labeled failure.

``python -m grokboard.pipeline`` reads the prompt from the arguments or stdin.
"""

from __future__ import annotations

import re
import shutil
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from grokboard.agent.client import (
    CLASSIFY_TIMEOUT,
    ModelReplyError,
    NotLoggedIn,
    assert_logged_in,
    parse_model,
    redact,
)
from grokboard.agent.repair import request_replacement, run_bounded_repairs
from grokboard.archive import pack_archive
from grokboard.models.catalog import load_catalog
from grokboard.models.circuit import (
    CircuitSpec,
    DesignRequest,
    ExtraPartsForbidden,
    RequestDecision,
    normalize_circuit,
)
from grokboard.models.inspection import PlacementInspection
from grokboard.models.run import (
    BoardRevision,
    NormalizedViolation,
    SchematicRevision,
    acquire_lock,
    active_run_id,
    append_event,
    release_lock,
)
from grokboard.pcb.assemble import invoke as invoke_assemble
from grokboard.pcb.route import RouteError, route_board
from grokboard.sch.builder import build_schematic, pad_nets
from grokboard.toolchain import footprint_dir
from grokboard.validate.kicad import (
    export_board_svg,
    export_schematic_svg,
    render_board,
    run_drc,
    run_erc,
)
from grokboard.validate.vision import inspect_png, merge_inspection

WALL_SECONDS = 20 * 60
_TEMPLATE = Path(__file__).resolve().parent / "pcb" / "template.kicad_pro"
_LAYER_REFUSAL = re.compile(
    r"\b(?:four|4|one|single|1|six|6|eight|8|three|3)[-\s]?layers?\b",
    re.IGNORECASE,
)
_SHAPE_REFUSAL = re.compile(r"\b(?:circular|round|oval|flex|non-rectangular)\b", re.IGNORECASE)
_BOARD_REFUSAL = re.compile(
    r"\b(?:two boards|multiple boards|multi-board|more than one board)\b",
    re.IGNORECASE,
)
_PART_REFUSAL = re.compile(
    r"not in the catalog|unknown part|part that is not",
    re.IGNORECASE,
)


class Deadline(RuntimeError):
    """The run is still going at 20 minutes."""


@dataclass
class RunResult:
    status: str
    run_dir: Path | None
    reason: str
    report_path: Path | None = None
    archive_path: Path | None = None


def runs_root_from(path: Path | None) -> Path:
    return path if path is not None else Path.cwd() / "runs"


def local_refusal(text: str) -> str | None:
    reasons: list[str] = []
    if _LAYER_REFUSAL.search(text):
        reasons.append("Only a rectangular two-layer board is supported.")
    if _SHAPE_REFUSAL.search(text):
        reasons.append("Only a rectangular board outline is supported.")
    if _BOARD_REFUSAL.search(text):
        reasons.append("Only one board can be generated.")
    if _PART_REFUSAL.search(text):
        reasons.append("A requested part is outside the catalog.")
    if not reasons:
        return None
    return " ".join(reasons)


def _catalog_prompt() -> str:
    lines = []
    for part in load_catalog():
        lines.append(
            f"{part.id} role={part.role} placeable={str(part.placeable).lower()} "
            f"symbol={part.symbol_lib_id} footprint={part.footprint_lib_id or '-'} "
            f"keywords={', '.join(part.keywords)}"
        )
    return "\n".join(lines)


def classify_request(text: str, *, cwd: Path | None = None) -> RequestDecision:
    reason = local_refusal(text)
    if reason:
        return RequestDecision(accepted=False, reason=reason, circuit=None)
    try:
        assert_logged_in()
    except NotLoggedIn as exc:
        return RequestDecision(accepted=False, reason=str(exc), circuit=None)
    instructions = (
        "Decide whether the request is one rectangular two-layer circuit using only placeable catalog ids. "
        "Do not emit gnd, p5v, p3v3, or pwr_flag as parts. The builder adds those symbols. "
        "Use net names GND, +5V, and +3V3. "
        "Refuse unknown parts, non-rectangular outlines, layer counts other than 2, "
        "more than one board, and text that is not a circuit. "
        "On acceptance return a CircuitSpec. Do not return KiCad text."
    )
    prompt = f"Catalog:\n{_catalog_prompt()}\n\nRequest:\n{text}"
    try:
        return parse_model(
            RequestDecision,
            instructions,
            prompt,
            timeout=CLASSIFY_TIMEOUT,
            max_turns=1,
            cwd=cwd,
        )
    except (ModelReplyError, NotLoggedIn) as exc:
        return RequestDecision(accepted=False, reason=redact(str(exc)), circuit=None)


def _board_payload(spec: CircuitSpec) -> dict:
    data = spec.model_dump(mode="json")
    mapped = pad_nets(spec)
    for part in data["parts"]:
        part["pins"] = mapped.get(part["ref"], {})
    return data


def _footprints() -> dict[str, str]:
    return {
        part.id: part.footprint_lib_id
        for part in load_catalog()
        if part.placeable and part.footprint_lib_id
    }


def evaluate_board(spec: CircuitSpec, work: Path) -> dict:
    """Compile, route, and check one board. Does not call the model."""
    work.mkdir(parents=True, exist_ok=True)
    spec.model_dump_json(indent=2)
    (work / "circuit.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    schematic = work / "board.kicad_sch"
    build_schematic(spec, schematic)
    erc = run_erc(schematic, work / "erc.json")
    export_schematic_svg(schematic, work / "svg")
    project = work / "board.kicad_pro"
    shutil.copy(_TEMPLATE, project)
    libraries = footprint_dir()
    if libraries is None:
        raise RuntimeError("KiCad footprint directory was not found")
    defects = invoke_assemble(
        _board_payload(spec),
        _footprints(),
        libraries,
        work,
        mode="place",
    )
    route_message = ""
    try:
        route_board(work / "board.dsn", project, work / "board.kicad_pcb", work / "board.ses")
    except RouteError as exc:
        route_message = str(exc)
    if (work / "board.ses").is_file():
        defects = invoke_assemble(
            _board_payload(spec),
            _footprints(),
            libraries,
            work,
            mode="import",
            ses=work / "board.ses",
        )
    drc = run_drc(work / "board.kicad_pcb", work / "drc.json")
    render = render_board(work / "board.kicad_pcb", work / "render.png")
    export_board_svg(work / "board.kicad_pcb", work / "svg")
    violations = list(erc.violations) + list(drc.violations)
    if route_message:
        violations.append(
            NormalizedViolation(
                source="drc",
                severity="error",
                code="route",
                message=route_message,
                refs=[],
            )
        )
    if render.crashed:
        violations.extend(render.violations)
    from grokboard.validate.vision import geometry_violations

    violations.extend(geometry_violations(defects))
    geometry_errors = len(geometry_violations(defects))
    error_count = (
        drc.error_count
        + geometry_errors
        + (1 if route_message else 0)
        + (1 if render.crashed else 0)
    )
    png = work / "render.png"
    passed = error_count == 0 and png.is_file() and erc.error_count == 0
    return {
        "passed": passed,
        "error_count": error_count + erc.error_count,
        "warning_count": erc.warning_count + drc.warning_count,
        "violations": violations,
        "erc_errors": erc.error_count,
        "drc_errors": drc.error_count,
        "render": png,
        "defects": defects,
        "geometry_errors": geometry_errors,
    }


def _event(run_dir: Path, name: str, status: str, stage: str, **extra: object) -> None:
    append_event(run_dir, {"event": name, "status": status, "stage": stage, **extra})


def _finish(
    run_dir: Path,
    runs_root: Path,
    run_id: str,
    status: str,
    *,
    reason: str = "",
    report: Path | None = None,
) -> RunResult:
    packed = pack_archive(run_dir, status)
    label = packed.label if packed is not None else None
    _event(
        run_dir,
        "terminal",
        status,
        "archive",
        archive_label=label,
        reason=reason,
    )
    release_lock(runs_root, run_id)
    return RunResult(
        status=status,
        run_dir=run_dir,
        reason=reason,
        report_path=report,
        archive_path=packed.path if packed is not None else None,
    )


def execute(text: str, runs_root: Path | None = None) -> RunResult:
    from grokboard.toolchain import load_local_env

    load_local_env()
    root = runs_root_from(runs_root)
    try:
        request = DesignRequest(text=text)
    except ValueError as exc:
        return RunResult(status="refused", run_dir=None, reason=str(exc))
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    try:
        acquire_lock(root, run_id)
    except Exception as exc:
        return RunResult(status="refused", run_dir=None, reason=str(exc))
    run_dir = root / run_id
    run_dir.mkdir(parents=True)
    deadline = time.monotonic() + WALL_SECONDS
    stage = "classify"
    try:
        (run_dir / "request.json").write_text(request.model_dump_json(indent=2), encoding="utf-8")
        decision = classify_request(request.text, cwd=run_dir)
        spec: CircuitSpec | None = None
        if decision.accepted and decision.circuit is not None:
            try:
                spec = normalize_circuit(
                    decision.circuit,
                    forbid_extra_parts=request.forbid_extra_parts,
                )
            except ExtraPartsForbidden as exc:
                decision = RequestDecision(accepted=False, reason=exc.reason, circuit=None)
                spec = None
        (run_dir / "decision.json").write_text(decision.model_dump_json(indent=2), encoding="utf-8")
        _event(
            run_dir,
            "classified",
            "building_schematic" if decision.accepted else "refused",
            "classify",
            accepted=decision.accepted,
            reason=decision.reason,
        )
        if not decision.accepted or spec is None:
            return _finish(run_dir, root, run_id, "refused", reason=decision.reason)
        (run_dir / "circuit.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        _event(
            run_dir,
            "spec_ready",
            "building_schematic",
            "schematic",
            applied_defaults=spec.applied_defaults,
        )
        stage = "schematic"
        holder: dict = {"spec": spec, "violations": [], "attempt": 0, "error_count": 0, "warning_count": 0}

        def _check_time() -> None:
            if time.monotonic() > deadline:
                raise Deadline()

        def check_schematic() -> bool:
            _check_time()
            attempt = holder["attempt"]
            attempt_dir = run_dir / "schematic" / f"attempt-{attempt}"
            attempt_dir.mkdir(parents=True, exist_ok=True)
            current = holder["spec"]
            (attempt_dir / "circuit.json").write_text(
                current.model_dump_json(indent=2), encoding="utf-8"
            )
            schematic = attempt_dir / "board.kicad_sch"
            try:
                build_schematic(current, schematic)
                erc = run_erc(schematic, attempt_dir / "erc.json")
            except Exception as exc:
                erc_error = NormalizedViolation(
                    source="erc",
                    severity="error",
                    code="build",
                    message=redact(str(exc))[:500],
                    refs=[],
                )
                holder["violations"] = [erc_error]
                holder["error_count"] = 1
                holder["warning_count"] = 0
                holder["report"] = attempt_dir / "erc.json"
                return False
            holder["violations"] = erc.violations
            holder["error_count"] = erc.error_count
            holder["warning_count"] = erc.warning_count
            holder["report"] = attempt_dir / "erc.json"
            SchematicRevision(
                attempt=attempt,
                circuit_path=str(attempt_dir / "circuit.json"),
                sch_path=str(schematic),
                erc_path=str(attempt_dir / "erc.json"),
                error_count=erc.error_count,
                warning_count=erc.warning_count,
                passed=erc.error_count == 0,
            )
            return erc.error_count == 0

        def repair_schematic(number: int) -> None:
            _event(
                run_dir,
                "attempt_finished",
                "repairing_schematic",
                "schematic",
                attempt=holder["attempt"],
                passed=False,
                error_count=holder["error_count"],
                warning_count=holder["warning_count"],
                findings=[item.model_dump() for item in holder["violations"]],
            )
            _event(
                run_dir,
                "repair_started",
                "repairing_schematic",
                "schematic",
                attempt=number,
            )
            replacement = request_replacement(
                holder["spec"],
                holder["violations"],
                forbid_extra_parts=request.forbid_extra_parts,
                max_turns=1,
                cwd=run_dir / "schematic" / f"attempt-{holder['attempt']}",
            )
            if replacement is not None:
                holder["spec"] = replacement
                (run_dir / "circuit.json").write_text(
                    replacement.model_dump_json(indent=2), encoding="utf-8"
                )
            holder["attempt"] = number

        schematic_outcome = run_bounded_repairs(check_schematic, repair_schematic)
        schematic_status = "building_board" if schematic_outcome.passed else "failed_schematic"
        _event(
            run_dir,
            "attempt_finished",
            schematic_status,
            "schematic",
            attempt=holder["attempt"],
            passed=schematic_outcome.passed,
            error_count=holder["error_count"],
            warning_count=holder["warning_count"],
            findings=[item.model_dump() for item in holder["violations"]],
        )
        if not schematic_outcome.passed:
            return _finish(
                run_dir,
                root,
                run_id,
                "failed_schematic",
                reason="Schematic ERC errors remain after 3 repairs.",
                report=holder.get("report"),
            )

        stage = "board"
        board_holder: dict = {
            "spec": holder["spec"],
            "violations": [],
            "attempt": 0,
            "error_count": 0,
            "warning_count": 0,
            "report": None,
            "render": None,
        }

        def check_board() -> bool:
            _check_time()
            attempt = board_holder["attempt"]
            attempt_dir = run_dir / "board" / f"attempt-{attempt}"
            current = board_holder["spec"]
            try:
                outcome = evaluate_board(current, attempt_dir)
            except Exception as exc:
                failure = NormalizedViolation(
                    source="drc",
                    severity="error",
                    code="build",
                    message=redact(str(exc))[:500],
                    refs=[],
                )
                board_holder["violations"] = [failure]
                board_holder["error_count"] = 1
                board_holder["warning_count"] = 0
                board_holder["report"] = attempt_dir / "drc.json"
                return False
            violations = list(outcome["violations"])
            png = outcome["render"]
            inspection_path = attempt_dir / "inspection.json"
            if png.is_file():
                try:
                    inspection = inspect_png(png, outcome["defects"])
                except (ModelReplyError, NotLoggedIn) as exc:
                    inspection = PlacementInspection(notes=[])
                    violations.append(
                        NormalizedViolation(
                            source="vision",
                            severity="error",
                            code="vision",
                            message=redact(str(exc))[:500],
                            refs=[],
                        )
                    )
                    outcome["passed"] = False
                    outcome["error_count"] += 1
                else:
                    violations = [
                        item
                        for item in violations
                        if not (item.source == "geometry")
                    ]
                    # geometry stays authoritative inside merge_inspection
                    from grokboard.validate.vision import geometry_violations

                    violations = [
                        item for item in violations if item.source != "geometry"
                    ]
                    violations.extend(merge_inspection(inspection, outcome["defects"]))
            else:
                inspection = PlacementInspection(notes=["render.png is missing"])
            inspection_path.write_text(inspection.model_dump_json(indent=2), encoding="utf-8")
            error_count = sum(1 for item in violations if item.severity == "error")
            warning_count = sum(1 for item in violations if item.severity == "warning")
            passed = error_count == 0 and png.is_file()
            board_holder["violations"] = violations
            board_holder["error_count"] = error_count
            board_holder["warning_count"] = warning_count
            board_holder["report"] = attempt_dir / "drc.json"
            board_holder["render"] = png if png.is_file() else None
            BoardRevision(
                attempt=attempt,
                circuit_path=str(attempt_dir / "circuit.json"),
                pcb_path=str(attempt_dir / "board.kicad_pcb"),
                dsn_path=str(attempt_dir / "board.dsn"),
                ses_path=str(attempt_dir / "board.ses") if (attempt_dir / "board.ses").is_file() else None,
                drc_path=str(attempt_dir / "drc.json"),
                render_path=str(png) if png.is_file() else None,
                svg_dir=str(attempt_dir / "svg"),
                inspection_path=str(inspection_path),
                geometry_defects=[item for item in violations if item.source == "geometry"],
                error_count=error_count,
                passed=passed,
            )
            return passed

        def repair_board(number: int) -> None:
            _event(
                run_dir,
                "attempt_finished",
                "repairing_board",
                "board",
                attempt=board_holder["attempt"],
                passed=False,
                error_count=board_holder["error_count"],
                warning_count=board_holder["warning_count"],
                findings=[item.model_dump() for item in board_holder["violations"]],
            )
            _event(run_dir, "repair_started", "repairing_board", "board", attempt=number)
            render = board_holder.get("render")
            replacement = request_replacement(
                board_holder["spec"],
                board_holder["violations"],
                forbid_extra_parts=request.forbid_extra_parts,
                max_turns=None,
                cwd=run_dir / "board" / f"attempt-{board_holder['attempt']}",
                image=render if isinstance(render, Path) and render.is_file() else None,
            )
            if replacement is not None:
                board_holder["spec"] = replacement
                (run_dir / "circuit.json").write_text(
                    replacement.model_dump_json(indent=2), encoding="utf-8"
                )
            board_holder["attempt"] = number

        board_outcome = run_bounded_repairs(check_board, repair_board)
        if board_outcome.passed:
            packed_status = "validated"
            reason = ""
        else:
            packed_status = "failed_board"
            reason = "Board checks failed after 3 repairs."
        # Pack before the passing event so a validated status already has its zip.
        if board_outcome.passed:
            packed = pack_archive(run_dir, "validated")
        _event(
            run_dir,
            "attempt_finished",
            packed_status,
            "board",
            attempt=board_holder["attempt"],
            passed=board_outcome.passed,
            error_count=board_holder["error_count"],
            warning_count=board_holder["warning_count"],
            findings=[item.model_dump() for item in board_holder["violations"]],
        )
        if board_outcome.passed:
            _event(
                run_dir,
                "terminal",
                "validated",
                "archive",
                archive_label=packed.label if packed is not None else None,
            )
            release_lock(root, run_id)
            return RunResult(
                status="validated",
                run_dir=run_dir,
                reason="",
                report_path=board_holder.get("report"),
                archive_path=packed.path if packed is not None else None,
            )
        return _finish(
            run_dir,
            root,
            run_id,
            "failed_board",
            reason=reason,
            report=board_holder.get("report"),
        )
    except Deadline:
        status = "failed_board" if stage == "board" else "failed_schematic"
        finding = {
            "source": "drc" if stage == "board" else "erc",
            "severity": "error",
            "code": "timeout",
            "message": "The run reached the 20 minute limit.",
            "refs": [],
        }
        _event(
            run_dir,
            "attempt_finished",
            status,
            stage if stage != "classify" else "schematic",
            attempt=0,
            passed=False,
            error_count=1,
            warning_count=0,
            findings=[finding],
        )
        return _finish(run_dir, root, run_id, status, reason=finding["message"])
    except Exception as exc:
        status = "failed_board" if stage == "board" else "failed_schematic"
        message = redact(str(exc))[:500]
        return _finish(run_dir, root, run_id, status, reason=message)
    finally:
        if active_run_id(root) == run_id:
            release_lock(root, run_id)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    text = " ".join(args).strip() if args else sys.stdin.read().strip()
    result = execute(text)
    print(f"status={result.status}")
    if result.reason:
        print(result.reason)
    if result.status != "validated" and result.report_path is not None:
        print(f"report={result.report_path}")
    return 0 if result.status == "validated" else 1


if __name__ == "__main__":
    sys.exit(main())
