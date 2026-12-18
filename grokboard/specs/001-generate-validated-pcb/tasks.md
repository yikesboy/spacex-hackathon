---
description: "Task list for the validated two-layer board feature"
---

# Tasks: Generate a Validated Two-Layer Board

**Input**: Design documents from `/specs/001-generate-validated-pcb/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: plan.md and quickstart.md name the pytest files below. Those tasks are included. Write each test so it fails before its implementation task, then make it pass. Do not add tests beyond that list.

**Organization**: Tasks are grouped by user story so each story can be implemented and tested on its own.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an incomplete task)
- **[Story]**: User story label. Setup, Foundational, and Polish tasks have no story label.
- Every task names a file path.

## Path Conventions

- Single uv package: `src/grokboard/`, `tests/` at the repository root
- Generated run output: `runs/` (gitignored)

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Create the Python 3.12 uv package from plan.md

- [X] T001 Create `pyproject.toml` with `requires-python >=3.12`, dependencies `pydantic>=2`, `openai`, `kiutils`, and `streamlit`, pytest as a dev dependency, and the package root `src/grokboard`
- [X] T002 [P] Create `src/grokboard/__init__.py` and empty `__init__.py` files under `src/grokboard/agent/`, `src/grokboard/catalog/`, `src/grokboard/models/`, `src/grokboard/sch/`, `src/grokboard/pcb/`, `src/grokboard/validate/`, and `src/grokboard/ui/`
- [X] T003 [P] Add `.gitignore` entries for `runs/`, `.venv/`, `.env`, `__pycache__/`, and `*.egg-info`
- [X] T004 [P] Add `.env.example` with `XAI_API_KEY`, `KICAD_PYTHON`, and `FREEROUTING_JAR` and no real secret

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Shared models, catalog, run store, and KiCad command wrappers that every story uses

**⚠️ CRITICAL**: No user story work starts until this phase is complete

- [X] T005 [P] Implement `CatalogPart` in `src/grokboard/models/catalog.py` with required `id` (stable slug, unique; the model may name only these ids), `role`, `symbol_lib_id` (KiCad 10 stock `Library:Name` that must resolve on disk), `footprint_lib_id` (stock `Library:Name` for placeable parts; empty for the four power symbols), `placeable` (false only for `GND`, `+5V`, `+3V3`, and `PWR_FLAG`), and `keywords`
- [X] T006 [P] Implement `DesignRequest`, `RequestDecision`, `CircuitSpec`, `Outline`, `PlacedPart`, and `NetSpec` in `src/grokboard/models/circuit.py`. Enforce: empty `text` never starts a run; `forbid_extra_parts` is true when the text refuses added supporting parts; `accepted` is false for unknown parts, non-rectangular outlines, layer counts other than 2, more than one board, or text that is not a circuit; `layer_count` is the literal `2`; part references are unique; net names are unique legal KiCad labels; power nets use `GND`, `+5V`, or `+3V3`; `is_ground` is true only for `GND`; `outline.kind` is the literal `rectangle`; `width_mm` is positive and ≤ 100; `height_mm` is positive and ≤ 80; KiCad Y grows downward; `rotation_deg` is one of 0, 90, 180, 270; every pin connection names a net in `nets`
- [X] T007 [P] Implement `PlacementInspection` in `src/grokboard/models/inspection.py` with required `off_board_refs`, `overlap_pairs`, and `notes`, and with no fields for tracks, vias, or KiCad text
- [X] T008 [P] Implement `Run`, `SchematicRevision`, `BoardRevision`, `RepairAttempt`, and `NormalizedViolation` in `src/grokboard/models/run.py`, including `events.jsonl` append-and-flush and the `runs/ACTIVE` lock. Attempt numbers are 0 for the first build and 1, 2, or 3 for repairs. `passed` on a schematic revision is true only when `error_count` is 0. Warnings are stored and do not fail the attempt. A second start is refused while `runs/ACTIVE` is held. Terminal statuses are `refused`, `failed_schematic`, `failed_board`, and `validated`
- [X] T009 Write the 18-row catalog in `src/grokboard/catalog/parts.toml` and load it from `src/grokboard/models/catalog.py`. Count of rows is 15 to 20. The MVP catalog has 18 rows: 14 placeable parts sufficient for the three prepared prompts (resistor, capacitor, polarized capacitor, LED, diode, pushbutton, pin header, barrel jack or a second header, linear regulator, ATmega-class microcontroller, crystal, ferrite or inductor, N-channel MOSFET, mounting hole) and the four power symbols `GND`, `+5V`, `+3V3`, and `PWR_FLAG`. Verify every `symbol_lib_id` and every placeable `footprint_lib_id` against the installed KiCad 10 stock libraries and replace any id that does not resolve with another stock id of the same role
- [X] T010 [P] Implement the command wrappers in `src/grokboard/validate/kicad.py` for every command in `specs/001-generate-validated-pcb/contracts/tool-commands.md`: `sch upgrade`, `sch erc --format json`, `sch export svg`, `pcb drc --format json` with `--schematic-parity`, `pcb render` PNG, `pcb export svg`, `pcb export gerbers` for `F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,Edge.Cuts`, and `pcb export drill`. Exit code 5 means the JSON contains violations and is not a crash. Error severity fails the attempt. Warning severity does not
- [X] T011 [P] Add a two-layer KiCad 10 project template at `src/grokboard/pcb/template.kicad_pro` with net-class minimum track width and clearance, and no inner copper layers

**Checkpoint**: Models, catalog, run lock, and KiCad wrappers are ready. User stories can start.

---

## Phase 3: User Story 1 - Describe hardware and receive a checked board (Priority: P1) 🎯 MVP

**Goal**: One English request becomes a structured circuit from the catalog, a net-labeled schematic, and a routed two-layer board, or a clearly labeled failure. Each stage repairs at most three times. No manual edit.

**Independent Test**: On a fresh session, run `uv run python -m grokboard.pipeline` with the prepared prompt `5V supply, pushbutton, and an LED that lights while the button is held.` The process prints either status `validated` or a not-validated status that includes the electrical report path. No KiCad file is edited by hand.

### Tests for User Story 1

> Write these tests first and confirm they fail before T017–T024.

- [X] T012 [P] [US1] Add schema tests in `tests/unit/test_circuit_schema.py` that reject an unknown catalog id, `layer_count` other than `2`, `outline.kind` other than `rectangle`, `width_mm` above 100, `height_mm` above 80, and `rotation_deg` outside 0, 90, 180, and 270
- [X] T013 [P] [US1] Add normalizer tests in `tests/unit/test_normalize.py` for a missing supply becoming 5 V, a regulator with no voltages becoming 5 V in and 3.3 V out, an LED gaining a series resistor recorded in `applied_defaults`, an IC gaining a decoupling capacitor on the same terms, `forbid_extra_parts` refusing those additions, and missing placement filled on a 0.5 mm grid inside 100 mm by 80 mm with a 2 mm margin
- [X] T014 [P] [US1] Add retry-cap tests in `tests/unit/test_repair_cap.py` that stop the schematic stage when ERC errors remain and `schematic_repairs` is 3, stop the board stage when board checks fail and `board_repairs` is 3, and never let either counter exceed 3
- [X] T015 [P] [US1] Add `tests/integration/test_catalog.py` asserting the loaded catalog has between 15 and 20 parts inclusive, every symbol id and placeable footprint id resolves in the KiCad 10 stock libraries, and the three prepared prompts can be named with those entries
- [X] T016 [P] [US1] Add `tests/integration/test_button_led_builders.py` that feeds a fixed button-and-LED `CircuitSpec` through the schematic builder, ERC, pcbnew, Freerouting, and DRC without calling Grok. Expect zero ERC errors, zero DRC errors, an existing `render.png`, and no off-board or overlapping courtyards. Skip with a clear reason when `kicad-cli` or `FREEROUTING_JAR` is absent

### Implementation for User Story 1

- [X] T017 [P] [US1] Implement `normalize_circuit` in `src/grokboard/models/circuit.py` so it applies the defaults and safety parts from T013, records each change in `applied_defaults`, and fills missing `x_mm` and `y_mm` on a 0.5 mm grid. Width and height stay at most 100 mm and 80 mm, with courtyards at least 2 mm inside the outline
- [X] T018 [P] [US1] Implement the Grok client in `src/grokboard/agent/client.py` using the OpenAI SDK, `base_url="https://api.x.ai/v1"`, model `grok-4.7`, and `client.responses.parse` with Pydantic `text_format`. Read `XAI_API_KEY` from the environment only. A reply that does not parse as the requested model is a failed repair of the stage that asked for it. If that host does not serve the Responses API, change only the base URL constant to `https://api.grok.com/v1`
- [X] T019 [P] [US1] Implement the kiutils schematic builder in `src/grokboard/sch/builder.py`. Copy each stock symbol into `lib_symbols`. Give every pin a short wire and a local net label. Join distant pins with those labels rather than unlabeled wires. Add the matching power symbol and `PWR_FLAG` on power nets. Place symbols with a deterministic packer, not model coordinates. Call `kicad-cli sch upgrade` before ERC
- [X] T020 [P] [US1] Implement headless board assembly in `src/grokboard/pcb/assemble.py`, executed with `KICAD_PYTHON`. Set exactly two copper layers, draw one closed rectangular `Edge.Cuts` outline, load stock footprints from the catalog, place them from `CircuitSpec`, and assign pad nets from `CircuitSpec`. Export with `pcbnew.ExportSpecctraDSN(board, dsn_path)` and import with the board-taking `ImportSpecctraSES` overload, then `SaveBoard`. Compute courtyard defects for parts outside the outline and for overlapping parts. If that import overload is missing, run the same module once under `xvfb-run -a` and stop if it is still missing
- [X] T021 [P] [US1] Implement `src/grokboard/pcb/route.py` to run `java -jar "$FREEROUTING_JAR"` with `--gui.enabled=false`, `--feature_flags.offline_mode=true`, `--router.optimizer.enabled=false`, `--router.autorouter.max_passes=20`, and `-de <dsn>+<kicad_pro>+<kicad_pcb> -do <ses>`. Kill the process group at 180 seconds. A timeout or a missing `.ses` fails that board attempt and consumes one board repair. Do not edit the SES file
- [X] T022 [US1] Implement schematic and board repair turns in `src/grokboard/agent/repair.py`. Each turn asks for a full replacement `CircuitSpec` from the current spec plus normalized violations. The model must not receive or return `.dsn`, `.ses`, or track points. KiCad S-expression text fails parsing and counts as a failed repair until that stage's cap of 3
- [X] T023 [US1] Implement vision inspection in `src/grokboard/validate/vision.py`. Send `render.png` as `data:image/png;base64,...` plus each reference's courtyard box and the outline rectangle. Parse `PlacementInspection`. A defect is blocking when courtyard geometry reports it, or when the model reports it and the geometry check agrees. A model-only finding is stored as a note and does not consume a repair. Drop findings that name an unknown reference
- [X] T024 [US1] Implement the orchestrator and CLI in `src/grokboard/pipeline.py` with `python -m grokboard.pipeline`. Refuse a second start while `runs/ACTIVE` is held. Classify with `RequestDecision` and, on refusal, write no KiCad files and offer no validated archive, finishing within one minute. Normalize, then build and check the schematic. On ERC errors, repair at most 3 times and do not start the board stage after the third failure. After a clean ERC, rebuild the board from the same `CircuitSpec`, route it, run DRC, render, SVG, and inspection. On board failure, replace the spec and rebuild the schematic and the board from scratch, at most 3 times. A run still going at 20 minutes becomes `failed_schematic` or `failed_board` with a timeout finding. Append `classified`, `spec_ready`, `attempt_finished`, `repair_started`, and `terminal` lines to `events.jsonl` as specified in `specs/001-generate-validated-pcb/contracts/run-events.md`. Label `validated` only when ERC errors are 0, DRC errors are 0, `render.png` exists, and blocking placement defects are 0 for that same revision

**Checkpoint**: User Story 1 is demoable from the CLI without Streamlit.

---

## Phase 4: User Story 2 - Watch the repair loop and inspect the board (Priority: P2)

**Goal**: While a run is in progress and after it finishes, the operator sees each attempt, the 3D picture, and read-only pan/zoom previews of the schematic and the board, including showing or hiding each copper layer.

**Independent Test**: Open a finished run directory, validated or not, with `uv run streamlit run src/grokboard/ui/app.py`. The timeline shows stage, attempt number, findings, and pass or fail. The PNG is visible when the file exists. The schematic and board previews pan and zoom, and `F.Cu` and `B.Cu` can be shown separately. No separate design tool is required, and the preview does not write edits back to disk.

### Implementation for User Story 2

- [X] T025 [US2] Vendor the KiCanvas browser bundle that registers `<kicanvas-embed>` into `src/grokboard/ui/static/kicanvas.js`
- [X] T026 [US2] Implement the Streamlit page in `src/grokboard/ui/app.py` per `specs/001-generate-validated-pcb/contracts/ui.md`. Disable submit while a run is active. Show status words Running, Validated, Not validated, and Refused. Show parts, values, nets, and `applied_defaults` from `circuit.json`, or the refusal `reason` when no spec exists. Poll `events.jsonl` with `st.fragment` so each attempt appears before the run ends. Show the latest `render.png` when it exists, including on a failed board run. Embed `<kicanvas-embed controls="full" nodownload>` using blob URLs of the latest `.kicad_sch` and `.kicad_pcb` created in the Streamlit process. If the KiCanvas layer control cannot hide a copper layer, show the per-layer SVGs from the attempt `svg/` directory with a control to switch between `F.Cu` and `B.Cu`. Do not save preview edits and do not show the KiCanvas download control

**Checkpoint**: User Stories 1 and 2 both work. The page can display a fixture run without a new generation.

---

## Phase 5: User Story 3 - Download the project and fabrication files (Priority: P3)

**Goal**: A finished validated run downloads one archive labeled validated. A finished unvalidated run may download only an archive labeled not validated. An in-progress run offers no validated archive.

**Independent Test**: Pack a fixture validated run and a fixture failed run. The validated zip is named `grokboard-validated.zip` and contains the KiCad project plus Gerbers for both copper layers, both masks, both silkscreens, the outline, and the drill file. The failed download is named `grokboard-not-validated.zip`. The two filenames are never both present.

### Tests for User Story 3

> Write this test first and confirm it fails before T028.

- [X] T027 [US3] Add `tests/unit/test_archive_label.py` covering the archive rules: `validated` writes only `grokboard-validated.zip`; `failed_schematic` and `failed_board` write only `grokboard-not-validated.zip` when a KiCad file exists; `refused` with no files writes no zip; an in-progress run does not write the validated filename; the zip contains `.kicad_pro`, `.kicad_sch`, `.kicad_pcb`, the seven Gerber layers, the drill file, and `erc.json`, `drc.json`, and `render.png` when those outputs exist; the zip does not contain `.dsn` or `.ses`

### Implementation for User Story 3

- [X] T028 [US3] Implement packing in `src/grokboard/archive.py` for the contents and filenames in T027, calling the Gerber and drill wrappers in `src/grokboard/validate/kicad.py` only when a board file exists. `archive_label` is `validated` or `not_validated` and is never `validated` unless run status is `validated`
- [X] T029 [US3] Add one download button to `src/grokboard/ui/app.py` whose label matches `archive_label`. Hide it while the run is in progress and hide it on refusal when no archive exists

**Checkpoint**: All three stories work. Downloads carry the validation label.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Confirm the quickstart and the key boundary across the stories

- [X] T030 Confirm `src/grokboard/agent/client.py` and `src/grokboard/ui/app.py` read `XAI_API_KEY` from the environment and never write it into the page, a run file, or a log line
- [X] T031 Execute `specs/001-generate-validated-pcb/quickstart.md` sections 1 through 5 and fix any failure in the files those sections name

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies
- **Foundational (Phase 2)**: Depends on Setup. Blocks every user story
- **User Story 1 (Phase 3)**: Depends on Foundational. No dependency on US2 or US3
- **User Story 2 (Phase 4)**: Depends on Foundational. Uses a run directory produced by US1 or by a fixture with the same layout
- **User Story 3 (Phase 5)**: Depends on Foundational. Packs files produced by US1 or by a fixture. The button lands in the US2 page when that page exists
- **Polish (Phase 6)**: Depends on the stories being present

### User Story Dependencies

- **User Story 1 (P1)**: Starts after Foundational. Independent CLI test
- **User Story 2 (P2)**: Starts after Foundational. Independently testable with a finished `runs/<id>/` fixture. The live demo points it at a US1 run
- **User Story 3 (P3)**: Starts after Foundational. Independently testable with fixture KiCad files. The button is added to `src/grokboard/ui/app.py`, so finish T026 before T029 when both are in progress

### Within Each User Story

- Tests named above are written and fail before the implementation tasks they cover
- T009 after T005 (same catalog module)
- T017–T021 can run together after the US1 tests are written
- T022 after T017 and T018
- T023 after T018 and T020
- T024 after T019, T020, T021, T022, and T023
- T026 after T025
- T028 after T027
- T029 after T028

### Parallel Opportunities

- T002, T003, and T004 can run together after T001
- T005, T006, T007, T008, T010, and T011 can run together; T009 waits for T005
- T012, T013, T014, T015, and T016 can run together
- T017, T018, T019, T020, and T021 can run together
- US2 and US3 can start in parallel with each other once Foundational is done, except T029 edits the same page as T026

---

## Parallel Example: User Story 1

```bash
# Tests together, before implementation:
Task: "Schema tests in tests/unit/test_circuit_schema.py"
Task: "Normalizer tests in tests/unit/test_normalize.py"
Task: "Retry-cap tests in tests/unit/test_repair_cap.py"
Task: "Catalog integration test in tests/integration/test_catalog.py"
Task: "Button-LED builder test in tests/integration/test_button_led_builders.py"

# Builders together, after those tests exist:
Task: "normalize_circuit in src/grokboard/models/circuit.py"
Task: "Grok client in src/grokboard/agent/client.py"
Task: "Schematic builder in src/grokboard/sch/builder.py"
Task: "Board assembly in src/grokboard/pcb/assemble.py"
Task: "Freerouting wrapper in src/grokboard/pcb/route.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1: Setup
2. Complete Phase 2: Foundational
3. Complete Phase 3: User Story 1
4. Stop and run the US1 independent test plus `uv run pytest tests/unit tests/integration/test_catalog.py tests/integration/test_button_led_builders.py`
5. Demo the CLI result before building the page

### Incremental Delivery

1. Setup + Foundational → shared models and tool wrappers
2. User Story 1 → a checked board or a labeled failure from the CLI
3. User Story 2 → timeline, 3D PNG, and KiCanvas on that run
4. User Story 3 → one labeled zip and the download button
5. Polish → quickstart sections 1 through 5

### Parallel Team Strategy

1. Everyone finishes Setup and Foundational
2. Then one person takes the US1 pipeline, another can vendor KiCanvas and build the page against a fixture run, and another can pack archives from fixture files
3. T029 waits until the Streamlit page file from T026 is in place

---

## Notes

- [P] tasks touch different files and do not depend on an unfinished task
- Story labels map to spec.md priorities: US1 is P1, US2 is P2, US3 is P3
- Repair changes replace `CircuitSpec` and the builders regenerate the KiCad files. No task may patch S-expressions or copper in place
- The model never writes `.kicad_sch`, `.kicad_pcb`, `.dsn`, or `.ses`
- Commit after each task or logical group
- Stop at any checkpoint and run that story's independent test

---

## Phase 7: Convergence

- [X] T032 Replace the OpenAI HTTP client in `src/grokboard/agent/client.py` with a logged-in `grok -p` session that parses `structured_output` and unsets `XAI_API_KEY` per plan: model client (contradicts)
- [X] T033 Pass `--max-turns 1` for classify and schematic repair in `src/grokboard/pipeline.py` and `src/grokboard/agent/repair.py` per plan: circuit spec session (missing)
- [X] T034 Run board repair and render inspection as multi-turn `grok` sessions and send the PNG with `--prompt-json` from `src/grokboard/validate/vision.py` and `src/grokboard/agent/repair.py` per plan: PCB session (missing)
- [X] T035 Refuse a live run when `grok` is not logged in, and align `.env.example` with `specs/001-generate-validated-pcb/quickstart.md`, per plan: authentication (contradicts)
