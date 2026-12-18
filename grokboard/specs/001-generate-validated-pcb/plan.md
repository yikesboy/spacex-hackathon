# Implementation Plan: Generate a Validated Two-Layer Board

**Branch**: `001-generate-validated-pcb` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-generate-validated-pcb/spec.md`

## Summary

GrokBoard takes one English hardware request and either refuses it or returns
a validated two-layer KiCad 10 project. A logged-in `grok` CLI session
(`grok -p`, model `grok-4.7`) writes the `CircuitSpec` in one turn. The PCB
session may take several turns to read the render and the board reports and
adapt placement. Every session ends as one Pydantic object. It does not call
the xAI HTTP API. kiutils compiles the
schematic. pcbnew compiles the unrouted board and exchanges Specctra with
headless Freerouting. `kicad-cli` produces ERC JSON, DRC JSON, a 3D PNG, SVG,
Gerbers, and drill files. Each of the schematic and board stages may rebuild
from a replacement `CircuitSpec` at most three times. Streamlit shows the
timeline, the render, a read-only KiCanvas preview, and one labeled zip.

Research for the host, file writers, router flags, and vision rule is in
[research.md](research.md).

## Technical Context

**Language/Version**: Python 3.12, managed by uv

**Primary Dependencies**: Pydantic v2; the logged-in `grok` CLI
(`grok -p` with `--json-schema`; `--max-turns 1` for the circuit spec and
several turns for PCB design; no `XAI_API_KEY` in that process); kiutils for
`.kicad_sch`; pcbnew from the installed KiCad 10
for `.kicad_pcb` and Specctra `.dsn` / `.ses`; Freerouting CLI
(`java -jar freerouting.jar`); `kicad-cli` for ERC, DRC, PNG, SVG, Gerber,
and drill; Streamlit with a vendored KiCanvas `<kicanvas-embed>`

**Storage**: One directory per run under `runs/`. No database.

**Testing**: pytest. Default tests do not call Grok. Integration tests call
`kicad-cli`, pcbnew, and Freerouting when those tools are installed.

**Target Platform**: Linux desktop with KiCad 10, Java, and a local browser
for the Streamlit demo.

**Project Type**: Single Python package plus a Streamlit page.

**Performance Goals**: A supported prompt with no repairs finishes within 10
minutes. Every run ends within 20 minutes. Each routing attempt is killed at
180 seconds. An out-of-scope request is refused within 1 minute.

**Constraints**: Model output is Pydantic only. Builders are the only writers
of KiCad files. Copper comes only from headless Freerouting. ERC, DRC, and a
PNG are required. At most 3 schematic repairs and 3 board repairs. Catalog is
18 verified KiCad 10 stock entries (15–20 allowed). One active run. Two copper
layers and a rectangle only.

**Scale/Scope**: One operator, one board per request, three prepared prompts,
one Streamlit page.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

### I. Minimal Demo-Ready Scope — PASS

One request path, one page, no accounts, no editor, no fab ordering. SVG and
KiCanvas are views of the same generated files, not a second way to design a
board.

### II. Structured Generation, Never Raw KiCad — PASS

The circuit-spec session is one turn and ends as a `RequestDecision` or a
`CircuitSpec`. The PCB session may use multiple turns to verify the render
and the board reports and adapt placement, then ends as a `CircuitSpec` or a
`PlacementInspection`. `--json-schema` makes that final object. kiutils
writes the schematic. pcbnew writes the board. A session that does not end
on that object is a failed repair, not a file. The session has no shell and
no writer that can emit KiCad or copper.

### III. Deterministic Routing — PASS

The router command uses `--gui.enabled=false` and writes a `.ses` file. pcbnew
imports that file. The model is not given track fields. A timeout throws the
attempt away rather than keeping a partial hand edit.

### IV. Automatic Validation and Bounded Repair — PASS

ERC JSON, DRC JSON, and a PNG are produced for every revision that reaches
that step. Schematic repairs stop at 3. Board repairs stop at 3. The run is
labeled validated only when both reports have zero errors, the PNG exists, and
blocking placement defects are zero. Vision runs on every render. Courtyard
geometry confirms the two blocking defect types so a vision hallucination does
not consume a repair. That rule is stricter than trusting the picture, which
matches the constitution.

### V. Curated KiCad 10 Catalog — PASS

Eighteen stock entries, four of them schematic-only power symbols. A test
resolves every id against the installed KiCad 10 libraries. Generated designs
cannot name anything else.

### Technology constraints — PASS

Application code is Python. The design document is Pydantic v2. Output is
KiCad 10. Validation is `kicad-cli`. Routing is headless Freerouting. No
second EDA path.

### Post-design re-check — PASS

Phase 1 adds a run directory, four contracts, and a normalizer that may add a
resistor or a capacitor inside `CircuitSpec`. Those additions are still schema
edits followed by a full rebuild. Only the PCB session may take several
turns before it returns that schema. The builders still compile it, and the
three-repair cap still limits full rebuilds. The `xvfb-run` contingency is
only a display
shim if the installed pcbnew lacks the headless Specctra import. KiCanvas is
read-only and its download control is disabled. No constitution gate failed.

## Project Structure

### Documentation (this feature)

```text
specs/001-generate-validated-pcb/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── circuit-spec.md
│   ├── run-events.md
│   ├── tool-commands.md
│   └── ui.md
└── tasks.md             # /speckit-tasks, not this command
```

### Source Code (repository root)

```text
pyproject.toml
src/grokboard/
├── catalog/
│   └── parts.toml
├── models/
│   ├── circuit.py
│   ├── catalog.py
│   ├── inspection.py
│   └── run.py
├── agent/
│   ├── client.py
│   └── repair.py
├── sch/
│   └── builder.py
├── pcb/
│   ├── template.kicad_pro
│   ├── assemble.py
│   └── route.py
├── validate/
│   ├── kicad.py
│   └── vision.py
├── pipeline.py
├── archive.py
└── ui/
    ├── app.py
    └── static/
        └── kicanvas.js
tests/
├── unit/
└── integration/
runs/                    # generated, not committed
```

**Structure Decision**: One uv package. Streamlit is `src/grokboard/ui/app.py`,
not a separate frontend. `assemble.py` is the only module executed with
`KICAD_PYTHON`, because pcbnew is not installed into the uv environment.
`runs/` is gitignored output.

## Pipeline

1. Take the prompt. If a run is active, refuse locally.
2. Run one `grok -p` session with `--max-turns 1`. It must end as a
   `RequestDecision`. On refusal, record the reason and stop.
3. Normalize the `CircuitSpec` (defaults, series resistor, decoupling
   capacitor, grid placement). Show `applied_defaults`.
4. kiutils writes the schematic, `kicad-cli sch upgrade` normalizes it, ERC
   JSON is stored. Errors with repairs remaining replace the spec and repeat.
   Three failures stop before the board stage.
5. pcbnew places footprints and the rectangle, exports `.dsn`, Freerouting
   writes `.ses` within 180 seconds, pcbnew imports the session.
6. DRC JSON with schematic parity, PNG render, SVG, and a multi-turn
   vision-plus-geometry session. Failures with repairs remaining start another
   multi-turn PCB session that replaces the spec, then repeat from step 4.
   Three failures label the run not validated.
7. On a clean board, write `grokboard-validated.zip`. Otherwise, if files
   exist, write `grokboard-not-validated.zip`.
8. The Streamlit page polls `events.jsonl` through the whole sequence.

Command argv is fixed in [contracts/tool-commands.md](contracts/tool-commands.md).
States and fields are fixed in [data-model.md](data-model.md).

## Complexity Tracking

No constitution violations require justification. The KiCanvas-plus-SVG
preview and the optional `xvfb-run` shim are documented in
[research.md](research.md) and do not add a generation path.
