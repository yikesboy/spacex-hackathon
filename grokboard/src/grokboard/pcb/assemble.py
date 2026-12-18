"""Headless board assembly for KiCad's Python.

Run this file with ``KICAD_PYTHON``. The uv environment must not import pcbnew.
The venv calls ``invoke``, which starts that interpreter as a subprocess.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _mm(pcbnew, value: float) -> int:
    return int(pcbnew.FromMM(value))


def _ensure_net(board, pcbnew, name: str):
    existing = board.FindNet(name)
    if existing is not None and str(existing.GetNetname()) == name:
        return existing
    net = pcbnew.NETINFO_ITEM(board, name)
    board.Add(net)
    found = board.FindNet(name)
    return found if found is not None else net


def _edge(board, pcbnew, x1: float, y1: float, x2: float, y2: float) -> None:
    shape = pcbnew.PCB_SHAPE(board)
    shape.SetShape(pcbnew.SHAPE_T_SEGMENT)
    shape.SetLayer(pcbnew.Edge_Cuts)
    shape.SetStart(pcbnew.VECTOR2I(_mm(pcbnew, x1), _mm(pcbnew, y1)))
    shape.SetEnd(pcbnew.VECTOR2I(_mm(pcbnew, x2), _mm(pcbnew, y2)))
    shape.SetWidth(_mm(pcbnew, 0.1))
    board.Add(shape)


def _bbox_mm(pcbnew, footprint) -> tuple[float, float, float, float]:
    shape = footprint.GetCourtyard(pcbnew.F_CrtYd)
    if shape is not None and not shape.IsEmpty():
        box = shape.BBox()
    else:
        box = footprint.GetBoundingBox()
    left = box.GetLeft() / 1_000_000
    top = box.GetTop() / 1_000_000
    right = box.GetRight() / 1_000_000
    bottom = box.GetBottom() / 1_000_000
    if top > bottom:
        top, bottom = bottom, top
    if left > right:
        left, right = right, left
    return left, top, right, bottom


def _overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _orientation(pcbnew, degrees: float):
    for name in ("DEGREES_T", "DEGREES"):
        unit = getattr(pcbnew, name, None)
        if unit is not None:
            return pcbnew.EDA_ANGLE(degrees, unit)
    return pcbnew.EDA_ANGLE(degrees, 10)


def _place(pcbnew, payload: dict, board_path: Path, dsn_path: Path, defects_path: Path) -> None:
    spec = payload["spec"]
    footprints = payload["footprints"]
    root = Path(payload["footprint_dir"])
    outline = spec["outline"]
    x0 = float(outline["corner_x_mm"])
    y0 = float(outline["corner_y_mm"])
    x1 = x0 + float(outline["width_mm"])
    y1 = y0 + float(outline["height_mm"])

    board = pcbnew.BOARD()
    board.SetCopperLayerCount(2)
    _edge(board, pcbnew, x0, y0, x1, y0)
    _edge(board, pcbnew, x1, y0, x1, y1)
    _edge(board, pcbnew, x1, y1, x0, y1)
    _edge(board, pcbnew, x0, y1, x0, y0)

    nets = {}
    for net in spec.get("nets", []):
        nets[net["name"]] = _ensure_net(board, pcbnew, net["name"])

    courtyards: dict[str, tuple[float, float, float, float]] = {}
    for part in spec.get("parts", []):
        ref = part["ref"]
        lib_id = footprints[part["catalog_id"]]
        library, name = lib_id.split(":", 1)
        footprint = pcbnew.FootprintLoad(str(root / f"{library}.pretty"), name)
        if footprint is None:
            raise RuntimeError(f"footprint {lib_id} did not load")
        footprint.SetReference(ref)
        footprint.SetValue(part.get("value") or "")
        footprint.SetPosition(
            pcbnew.VECTOR2I(_mm(pcbnew, float(part["x_mm"])), _mm(pcbnew, float(part["y_mm"])))
        )
        footprint.SetOrientation(_orientation(pcbnew, float(part.get("rotation_deg") or 0)))
        board.Add(footprint)
        pins = part.get("pins") or {}
        for pad in footprint.Pads():
            number = str(pad.GetNumber())
            net_name = pins.get(number)
            if net_name is None:
                continue
            net = nets.get(net_name)
            if net is None:
                net = _ensure_net(board, pcbnew, net_name)
                nets[net_name] = net
            pad.SetNet(net)
        courtyards[ref] = _bbox_mm(pcbnew, footprint)

    off_board = []
    for ref, box in courtyards.items():
        if box[0] < x0 or box[1] < y0 or box[2] > x1 or box[3] > y1:
            off_board.append(ref)
    overlaps = []
    refs = list(courtyards)
    for index, left_ref in enumerate(refs):
        for right_ref in refs[index + 1 :]:
            if _overlaps(courtyards[left_ref], courtyards[right_ref]):
                overlaps.append([left_ref, right_ref])

    pcbnew.SaveBoard(str(board_path), board)
    exported = pcbnew.ExportSpecctraDSN(board, str(dsn_path))
    if exported is False:
        raise RuntimeError("ExportSpecctraDSN failed")
    defects_path.write_text(
        json.dumps(
            {
                "off_board": off_board,
                "overlaps": overlaps,
                "courtyards": {ref: list(box) for ref, box in courtyards.items()},
                "outline": [x0, y0, x1, y1],
            }
        ),
        encoding="utf-8",
    )


def _import_ses(pcbnew, board_path: Path, ses_path: Path, defects_path: Path) -> None:
    board = pcbnew.LoadBoard(str(board_path))
    try:
        imported = pcbnew.ImportSpecctraSES(board, str(ses_path))
    except TypeError:
        sys.exit(42)
    if imported is False:
        raise RuntimeError("ImportSpecctraSES failed")
    pcbnew.SaveBoard(str(board_path), board)
    if defects_path.is_file():
        return
    defects_path.write_text(
        json.dumps({"off_board": [], "overlaps": [], "courtyards": {}, "outline": []}),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    import pcbnew

    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", required=True)
    parser.add_argument("--board", required=True)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--defects", required=True)
    parser.add_argument("--ses", default="")
    parser.add_argument("--mode", choices=("place", "import"), required=True)
    args = parser.parse_args(argv)
    payload = json.loads(Path(args.payload).read_text(encoding="utf-8"))
    if args.mode == "place":
        _place(pcbnew, payload, Path(args.board), Path(args.dsn), Path(args.defects))
    else:
        _import_ses(pcbnew, Path(args.board), Path(args.ses), Path(args.defects))
    return 0


def invoke(
    spec: dict,
    footprints: dict[str, str],
    footprint_dir: Path,
    work: Path,
    *,
    mode: str,
    ses: Path | None = None,
) -> dict:
    """Run this module under KiCad's Python. Exit 42 retries once under xvfb."""
    import subprocess

    from grokboard.toolchain import kicad_python

    located = kicad_python()
    if located is None:
        raise RuntimeError("KICAD_PYTHON cannot import pcbnew")
    python, env = located
    work.mkdir(parents=True, exist_ok=True)
    payload_path = work / f"{mode}-payload.json"
    payload_path.write_text(
        json.dumps(
            {"spec": spec, "footprints": footprints, "footprint_dir": str(footprint_dir)}
        ),
        encoding="utf-8",
    )
    defects_path = work / "defects.json"
    command = [
        str(python),
        str(Path(__file__).resolve()),
        "--payload",
        str(payload_path),
        "--board",
        str(work / "board.kicad_pcb"),
        "--dsn",
        str(work / "board.dsn"),
        "--defects",
        str(defects_path),
        "--mode",
        mode,
    ]
    if ses is not None:
        command.extend(["--ses", str(ses)])

    def _call(prefix: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*prefix, *command],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    result = _call([])
    if result.returncode == 42:
        result = _call(["xvfb-run", "-a"])
        if result.returncode == 42:
            raise RuntimeError("ImportSpecctraSES board overload is missing")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "pcb assembly failed").strip()
        raise RuntimeError(detail[:800])
    if defects_path.is_file():
        return json.loads(defects_path.read_text(encoding="utf-8"))
    return {"off_board": [], "overlaps": [], "courtyards": {}, "outline": []}


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
