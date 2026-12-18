# Research: Generate a Validated Two-Layer Board

Decisions for the GrokBoard hackathon MVP. Each item closes a planning
unknown. No item is left as NEEDS CLARIFICATION.

## Language, packaging, and layout

- **Decision**: Python 3.12 managed by uv. One package, `grokboard`, with
  Streamlit as the only UI process. pytest for tests.
- **Rationale**: The constitution requires Python. uv gives a single lockfile
  and a reproducible demo environment. One package matches the one demo path.
- **Alternatives considered**: A split frontend and API adds a second process
  the demo does not need. Poetry was rejected because the planning input names
  uv.

## Model client

- **Decision**: Call the logged-in `grok` CLI, model `grok-4.7`, with
  `grok -p --json-schema <pydantic schema> --output-format json`. Classify
  and schematic repair pass `--max-turns 1` and return a `CircuitSpec` (or a
  refusal) in that single turn. Board repair and render inspection omit
  `--max-turns`, so that PCB session can read the render and the board
  reports across several turns and adapt placement before it returns one
  object. The process environment unsets `XAI_API_KEY`. The session's final
  `structured_output` is parsed as the Pydantic model for that stage. There
  is no HTTP client and no fallback to `api.x.ai`.
- **Rationale**: The subscription covers the Grok CLI. Console API credits do
  not. The electrical spec is one structured answer. PCB design needs to look
  at the picture and the DRC and revise. `--json-schema` still forces each
  session to end as one Pydantic object. The constitution's repair cap of 3
  still limits how many times the builders rebuild.
- **Alternatives considered**: The OpenAI SDK against `https://api.x.ai/v1`
  was the previous plan. It was dropped because that path bills API credits.
  Capping every session at one turn was rejected for PCB design. Leaving the
  circuit spec uncapped was rejected because that answer is one schema.
  Giving either session a shell or a KiCad writer was rejected because
  principle II reserves file output for the builders.

## What the model is allowed to write

- **Decision**: The model returns only Pydantic objects: a refusal, a
  `CircuitSpec`, or a replacement `CircuitSpec` during repair. It also returns
  a `PlacementInspection` when shown a render. It never returns KiCad text,
  Specctra text, or track coordinates.
- **Rationale**: Constitution principle II. Structured outputs make that
  boundary a schema check instead of a prompt hope.
- **Alternatives considered**: Letting the model emit a schematic fragment was
  rejected. Patching the previous JSON in place was rejected in favor of a
  full replacement `CircuitSpec`, which is what the builders already know how
  to compile.

## Catalog

- **Decision**: A checked-in catalog of 18 entries. Fourteen are placeable
  parts and four are schematic-only power symbols (`GND`, `+5V`, `+3V3`,
  `PWR_FLAG`). Every entry names a KiCad 10 stock symbol. Placeable entries
  also name a stock footprint. Exact library ids are verified against the
  installed KiCad 10 libraries during implementation; a test fails if any id
  does not resolve or if the count leaves the range 15 to 20. The placeable
  set must be sufficient for the three prepared prompts: resistor, capacitor,
  polarized capacitor, LED, diode, pushbutton, pin header, barrel jack or a
  second header, linear regulator, ATmega-class microcontroller, crystal,
  ferrite or inductor, N-channel MOSFET, and a mounting hole.
- **Rationale**: The constitution caps the catalog and requires stock KiCad 10
  ids. Power symbols have no footprint but ERC requires them, so they occupy
  catalog rows instead of being an uncounted side path. Verifying ids on the
  installed libraries avoids baking in a wrong nickname.
- **Alternatives considered**: An open library search was rejected. Counting
  only placeable parts and hiding power symbols was rejected because generated
  schematics would then reference symbols outside the catalog.

## Schematic builder

- **Decision**: kiutils writes `.kicad_sch` only. For each placed symbol the
  builder copies the stock symbol definition into `lib_symbols`. Each pin
  gets a short wire and a local net label. Power nets also get the matching
  power symbol and a `PWR_FLAG`. After writing, `kicad-cli sch upgrade` brings
  the file to the installed KiCad 10 format before ERC. The model does not
  choose schematic coordinates; a deterministic packer does.
- **Rationale**: kiutils is the named schematic writer. Embedded `lib_symbols`
  make the file self-contained. Upgrade avoids pinning a file-format date that
  drifts across KiCad 10 patch releases (KiCad 10 stamps differ from the KiCad
  9 stamp `20250114`). Local labels are how the spec requires nets to be named.
- **Alternatives considered**: Writing the board with kiutils was rejected
  because the planning input assigns board assembly to pcbnew. Hand-written
  S-expressions were rejected by the constitution.

## Board builder and Specctra round trip

- **Decision**: A pcbnew script, run with the KiCad 10 Python interpreter
  (`KICAD_PYTHON`, defaulting to the interpreter that can `import pcbnew`),
  creates the `.kicad_pcb`. It sets two copper layers, draws one rectangular
  `Edge.Cuts` outline, loads stock footprints, places them from `CircuitSpec`,
  and assigns pad nets from that same spec. It exports Specctra with
  `pcbnew.ExportSpecctraDSN(board, dsn_path)` and, after routing, imports with
  the board-taking `ImportSpecctraSES` overload, then `SaveBoard`. A checked-in
  two-layer `.kicad_pro` template supplies net-class widths and clearances.
  The uv environment does not import pcbnew.
- **Rationale**: The planning input assigns assembly and Specctra I/O to
  pcbnew. The KiCad 6-era BOARD overload of DSN export does not need a GUI
  frame; the Debian pcbnew headers document that overload for standalone
  scripts. Nets are copied from `CircuitSpec` so both files are compiled from
  the schema rather than from an interactive "update PCB from schematic".
- **Alternatives considered**: If the installed KiCad 10 binding only exposes
  the frame-bound import, rerun that one step under `xvfb-run -a`. That
  fallback is still headless to the operator and still does not let the model
  draw copper. Using kiutils to write tracks was rejected.

## Autorouter

- **Decision**: `java -jar "$FREEROUTING_JAR" --gui.enabled=false
  --feature_flags.offline_mode=true --router.optimizer.enabled=false
  --router.autorouter.max_passes=20 -de <board.dsn>+<board.kicad_pro>+<board.kicad_pcb>
  -do <board.ses>`. The subprocess is killed at 180 seconds. A timeout or a
  missing `.ses` fails that board attempt and consumes one of the three board
  repairs. No router GUI is shown.
- **Rationale**: Current Freerouting CLI docs (freerouting master,
  `docs/command_line_arguments.md`) define `-de`, `-do`, `--gui.enabled=false`,
  and loading the adjacent KiCad project and board so minimum track width,
  copper-to-edge clearance, and zone rules survive the DSN export. Optimizer
  passes are disabled so a demo board can finish inside the spec's three-minute
  routing budget. Offline mode keeps the demo from sending telemetry.
- **Alternatives considered**: Leaving the optimizer on was rejected because it
  threatens the 180 second cap. Routing GND by hand was rejected. A second
  router was rejected.

## Validation commands

- **Decision**: Wrappers call the installed `kicad-cli` and keep the JSON and
  PNG next to the revision.
  - ERC: `kicad-cli sch erc --format json --output erc.json --severity-error
    --severity-warning --units mm --exit-code-violations <sch>`
  - DRC: `kicad-cli pcb drc --format json --output drc.json --severity-error
    --severity-warning --units mm --schematic-parity --exit-code-violations
    <pcb>`
  - Render: `kicad-cli pcb render --output render.png --side top --quality basic
    --width 1280 --height 720 --rotate -45,0,45 <pcb>`
  - Schematic SVG: `kicad-cli sch export svg --output svg/ <sch>`
  - Board SVG: `kicad-cli pcb export svg --output svg/ --layers F.Cu,B.Cu,Edge.Cuts
    --mode-multi <pcb>` plus one file per copper layer
  - Gerber: `kicad-cli pcb export gerbers --output gerber/ --layers
    F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,Edge.Cuts <pcb>`
  - Drill: `kicad-cli pcb export drill --output gerber/ <pcb>`
- **Rationale**: These match the KiCad 10.0.8 CLI manual. Errors fail the
  revision. Warnings are stored and displayed. `--schematic-parity` checks
  that the pcbnew board still matches the schematic. `--exit-code-violations`
  returns 5 when violations exist. Render `--output` is required and the
  `.png` suffix selects PNG. SVG exists because the planning input asks for it
  and because it is the preview fallback below.
- **Alternatives considered**: Treating warnings as failures was rejected; the
  spec says warnings do not fail a run. Skipping schematic parity was rejected
  because the two files are built separately and can drift.

## Vision versus geometry

- **Decision**: Every board revision that renders is sent to a `grok -p`
  session with the PNG (`--prompt-json`) and a short list of courtyard boxes.
  That PCB session may take several turns. It returns `PlacementInspection` and
  nothing else. Independently, pcbnew computes
  whether any courtyard crosses the outline or overlaps another courtyard. A
  defect is blocking when the geometry check reports it, or when the model
  reports it and the geometry check agrees. A model-only finding is shown in
  the timeline as a note and does not consume a repair.
- **Rationale**: The spec requires a picture inspection for off-board parts and
  overlaps. Courtyard math is exact for those two cases. The constitution says
  a picture that merely looks plausible is not evidence, so a vision
  hallucination must not burn one of the three repairs. Geometry still fails
  the revision when the model misses a real overlap.
- **Alternatives considered**: Vision as the only judge was rejected. Skipping
  the vision call was rejected because the spec requires it.

## Repair loop

- **Decision**: Two independent counters, each at most 3. A schematic repair
  replaces `CircuitSpec` and rebuilds the schematic from scratch. A board
  repair replaces `CircuitSpec`, then rebuilds the schematic, the board, the
  route, the DRC, and the render. Copper files are never edited. The first
  build is attempt 0 and does not count as a repair. A routing timeout counts
  as a failed board attempt. After the third failed repair the run stops and
  is labeled not validated. The whole run is killed at 20 minutes. A clean
  no-repair path is expected within 10 minutes.
- **Rationale**: Matches the spec's two stages and the constitution's cap.
  Rebuilding from the schema is principle II and III.
- **Alternatives considered**: A shared budget of three repairs across both
  stages was rejected because the spec gives each stage its own cap. Editing
  the SES file was rejected.

## Safety defaults

- **Decision**: After the model returns a `CircuitSpec`, a deterministic
  normalizer adds a series resistor for an LED and a decoupling capacitor for
  a catalog IC when those parts are missing, and records the addition in
  `applied_defaults`. Missing supply voltage becomes 5 V. A regulator with no
  voltages becomes 5 V in and 3.3 V out. If the request text forbids extra
  parts, the normalizer refuses instead of adding them. Missing placement is
  filled by a 0.5 mm grid packer inside a rectangle no larger than 100 mm by
  80 mm, with a 2 mm courtyard-to-edge margin.
- **Rationale**: The spec requires these defaults to be visible and requires
  the LED and IC cases. Doing it in code makes the first demo pass less
  dependent on the model remembering a resistor. The packer keeps placement
  inside the schema, which repairs are allowed to change later.
- **Alternatives considered**: Asking the operator a follow-up question was
  rejected; the spec is one-shot. Letting an unsafe LED circuit through was
  rejected.

## Demo UI

- **Decision**: Streamlit renders one page: prompt, status, structured
  circuit, repair timeline, 3D PNG, KiCanvas preview, and one download button.
  KiCanvas is vendored as `kicanvas.js` and embedded as `<kicanvas-embed>`
  with `controls="full"` and `nodownload`. The component receives the
  schematic and board text from the Streamlit process and turns them into
  blob URLs, so the browser does not need a second file server. The KiCanvas
  download control stays off so only the app's labeled zip can be saved.
  `st.fragment` polls `events.jsonl` while a run is active. A second prompt
  is refused while `runs/ACTIVE` is locked.
- **Rationale**: The planning input names Streamlit and `<kicanvas-embed>`.
  KiCanvas docs describe that element, full controls (pan, zoom, layer
  panels), and `nodownload`. Vendoring the script keeps the demo usable
  without a CDN. KiCanvas is alpha, so the copper-layer SVGs remain the
  fallback if the layer panel does not toggle `F.Cu` and `B.Cu`.
- **Alternatives considered**: A custom React app was rejected as a second
  project. Letting KiCanvas offer its own download was rejected because that
  file would not carry the validated or not-validated label.

## Storage

- **Decision**: One directory per run under `runs/`. No database. The
  directory is the record of the repair loop and the source of the zip.
- **Rationale**: A single operator and a single active run do not need a
  server database. The files are also what the operator downloads.
- **Alternatives considered**: SQLite was rejected as unused machinery.

## Tests that do not need the network

- **Decision**: Default pytest does not call Grok. It covers the schema, the
  normalizer, the retry cap, the zip label, catalog resolution, a kiutils
  schematic ERC of the button-and-LED fixture, and a pcbnew plus Freerouting
  DRC of that fixture when the external tools are installed. The three live
  prompts belong to the quickstart, not to the default test run.
- **Rationale**: The demo machine may lack a key during development, and the
  constitution's gates are about the builders and the checkers.
- **Alternatives considered**: Recording live model responses as fixtures was
  left as a later option. It is not required for the MVP.
