"""One Streamlit page for the active run. Credentials are never written here."""

from __future__ import annotations

import base64
import json
import threading
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from grokboard.models.run import TERMINAL_STATUSES, active_run_id, read_events
from grokboard.pipeline import execute, runs_root_from

_JS = Path(__file__).resolve().parent / "static" / "kicanvas.js"
_LAYER_PANEL = "kc-board-layers-panel"


def status_word(status: str | None) -> str:
    if status == "validated":
        return "Validated"
    if status == "refused":
        return "Refused"
    if status in {"failed_schematic", "failed_board"}:
        return "Not validated"
    return "Running"


def _latest(run_dir: Path, name: str) -> Path | None:
    matches = [
        path
        for path in run_dir.rglob(name)
        if path.is_file() and "archive" not in path.parts
    ]
    if not matches:
        return None

    def key(path: Path) -> tuple[int, float]:
        attempt = -1
        for part in path.parts:
            if part.startswith("attempt-"):
                try:
                    attempt = int(part.split("-", 1)[1])
                except ValueError:
                    attempt = -1
        return attempt, path.stat().st_mtime

    return max(matches, key=key)


def _run_dir(root: Path) -> Path | None:
    active = active_run_id(root)
    if active and (root / active).is_dir():
        return root / active
    candidates = [path for path in root.iterdir() if path.is_dir() and path.name != "archive"]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


def _repair_counts(events: list[dict]) -> tuple[int, int]:
    schematic = sum(
        1 for event in events if event.get("event") == "repair_started" and event.get("stage") == "schematic"
    )
    board = sum(
        1 for event in events if event.get("event") == "repair_started" and event.get("stage") == "board"
    )
    return schematic, board


def _preview_html(schematic: str | None, board: str | None) -> str:
    script = _JS.read_text(encoding="utf-8") if _JS.is_file() else ""
    sources = []
    if schematic is not None:
        sources.append(("board.kicad_sch", schematic))
    if board is not None:
        sources.append(("board.kicad_pcb", board))
    blobs = []
    elements = []
    for index, (name, text) in enumerate(sources):
        blobs.append(
            f"const url{index} = URL.createObjectURL(new Blob([{json.dumps(text)}], "
            "{type: 'text/plain'}));"
        )
        elements.append(
            f"const src{index} = document.createElement('kicanvas-source');"
            f"src{index}.setAttribute('name', {json.dumps(name)});"
            f"src{index}.setAttribute('src', url{index});"
            f"embed.append(src{index});"
        )
    blob_js = "\n".join(blobs)
    element_js = "\n".join(elements)
    return f"""
    <div id="view" style="height:640px"></div>
    <script>{script}</script>
    <script>
      {blob_js}
      const embed = document.createElement("kicanvas-embed");
      embed.setAttribute("controls", "full");
      embed.setAttribute("nodownload", "");
      embed.setAttribute("controlslist", "nodownload");
      embed.style.display = "block";
      embed.style.height = "640px";
      {element_js}
      document.getElementById("view").append(embed);
    </script>
    """


def _show_png(path: Path) -> None:
    """Show a PNG without Streamlit's image widget.

    That widget imports NumPy. On NixOS the venv NumPy cannot load
    ``libstdc++``, and the failure stops the fragment before the download.
    """
    encoded = base64.standard_b64encode(path.read_bytes()).decode("ascii")
    st.caption("3D render")
    components.html(
        f'<img alt="3D render" src="data:image/png;base64,{encoded}" style="max-width:100%"/>',
        height=480,
    )


def _show_svg(path: Path) -> None:
    st.caption(path.name)
    components.html(path.read_text(encoding="utf-8"), height=480)


def _layer_fallback_needed() -> bool:
    if not _JS.is_file():
        return True
    text = _JS.read_text(encoding="utf-8")
    return "kicanvas-embed" not in text or _LAYER_PANEL not in text


def main() -> None:
    st.set_page_config(page_title="GrokBoard", layout="wide")
    st.title("GrokBoard")
    root = runs_root_from(None)
    root.mkdir(parents=True, exist_ok=True)
    busy = active_run_id(root) is not None
    prompt = st.text_area("Hardware request", disabled=busy, height=120)
    if st.button("Generate", disabled=busy or not prompt.strip()):
        threading.Thread(target=execute, args=(prompt,), daemon=True).start()
        st.rerun()

    @st.fragment(run_every=1)
    def live() -> None:
        run_dir = _run_dir(root)
        if run_dir is None:
            st.info("No run yet.")
            return
        events = read_events(run_dir)
        status = events[-1]["status"] if events else "classifying"
        st.subheader(status_word(status))
        decision_path = run_dir / "decision.json"
        circuit_path = run_dir / "circuit.json"
        if circuit_path.is_file():
            circuit = json.loads(circuit_path.read_text(encoding="utf-8"))
            st.markdown("**Parts**")
            for part in circuit.get("parts", []):
                st.write(f"{part['ref']} {part['catalog_id']} {part.get('value', '')}")
            st.markdown("**Nets**")
            st.write(", ".join(net["name"] for net in circuit.get("nets", [])) or "none")
            defaults = circuit.get("applied_defaults") or []
            st.markdown("**Applied defaults**")
            st.write("\n".join(defaults) if defaults else "none")
        elif decision_path.is_file():
            decision = json.loads(decision_path.read_text(encoding="utf-8"))
            st.write(decision.get("reason", ""))
        schematic_repairs, board_repairs = _repair_counts(events)
        st.write(f"Schematic repairs: {schematic_repairs} of at most 3")
        st.write(f"Board repairs: {board_repairs} of at most 3")
        st.markdown("**Timeline**")
        for event in events:
            findings = event.get("findings") or []
            messages = "; ".join(item.get("message", "") for item in findings if isinstance(item, dict))
            passed = event.get("passed")
            label = ""
            if passed is True:
                label = "pass"
            elif passed is False:
                label = "fail"
            attempt = event.get("attempt", "")
            st.write(
                f"{event.get('stage', '')} {event.get('event', '')} {attempt} {label} {messages}".strip()
            )
        render = _latest(run_dir, "render.png")
        if render is not None:
            _show_png(render)
        schematic = _latest(run_dir, "board.kicad_sch")
        board = _latest(run_dir, "board.kicad_pcb")
        if schematic is not None or board is not None:
            st.caption("The Layers panel shows or hides F.Cu and B.Cu. The preview does not save edits.")
            components.html(
                _preview_html(
                    schematic.read_text(encoding="utf-8") if schematic else None,
                    board.read_text(encoding="utf-8") if board else None,
                ),
                height=680,
            )
        if _layer_fallback_needed():
            svg_dir = None
            if board is not None:
                candidate = board.parent / "svg"
                if candidate.is_dir():
                    svg_dir = candidate
            if svg_dir is not None:
                choice = st.radio("Copper layer", ["F.Cu", "B.Cu"], horizontal=True)
                token = "F_Cu" if choice == "F.Cu" else "B_Cu"
                images = [path for path in svg_dir.glob("*.svg") if token in path.name]
                if images:
                    _show_svg(images[0])
        terminal = status in TERMINAL_STATUSES
        archive = None
        if terminal:
            validated = run_dir / "archive" / "grokboard-validated.zip"
            failed = run_dir / "archive" / "grokboard-not-validated.zip"
            if validated.is_file():
                archive = validated
            elif failed.is_file():
                archive = failed
        if archive is not None:
            label = "Validated" if archive.name.endswith("validated.zip") and "not-validated" not in archive.name else "Not validated"
            st.download_button(
                label,
                data=archive.read_bytes(),
                file_name=archive.name,
                key="download-archive",
            )

    live()


if __name__ == "__main__":
    main()
