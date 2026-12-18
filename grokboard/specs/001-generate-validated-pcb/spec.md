# Feature Specification: Generate a Validated Two-Layer Board

**Feature Branch**: `001-generate-validated-pcb`

**Created**: 2026-12-18

**Status**: Draft

**Input**: User description: "Build an AI agent ("GrokBoard") that takes natural-language hardware requirements and generates a validated 2-layer KiCad 10 PCB project. The pipeline must: (1) translate requirements into a structured CircuitSpec using verified stock KiCad components, (2) generate a valid .kicad_sch using net labels and validate it with `kicad-cli sch erc --format json` (auto-fixing errors up to 3x), (3) place footprints and board outline into a .kicad_pcb and autoroute traces headlessly, (4) validate the board with `kicad-cli pcb drc --format json` plus vision inspection of `kicad-cli pcb render` PNGs (auto-fixing placement/rule issues up to 3x), and (5) present a web UI showing the repair loop, 3D renders, interactive schematic/PCB preview, and downloadable KiCad/Gerber zip."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Describe hardware and receive a checked board (Priority: P1)

An operator types a short hardware request in everyday language. GrokBoard turns
that request into a structured circuit made only from the approved part list,
draws a wiring diagram whose connections are named, and checks that diagram.
When the diagram is electrically clean, GrokBoard places the parts on a
rectangular two-layer board, draws the board outline, routes the copper
without asking the operator to draw traces, checks the board for rule
violations, and inspects a picture of the board for placement defects. Each
stage may repair itself at most three times. The operator sees either a
validated board or a clearly labeled failure.

**Why this priority**: This is the demo. A spectator can watch one request
become a checked board without anyone editing the design by hand.

**Independent Test**: Submit the prepared "button and LED" prompt on a fresh
session and confirm the outcome is either a validated two-layer board or a
labeled failure that includes the electrical report. No manual edit is allowed
during the test.

**Acceptance Scenarios**:

1. **Given** the approved part list is available and no generation is running,
   **When** the operator submits a request for a 5 V supply, a pushbutton, and
   an LED that lights while the button is held,
   **Then** GrokBoard shows a structured circuit that uses only approved parts
   and lists any default it applied.
2. **Given** that request, **When** the wiring-diagram stage finishes,
   **Then** every net has a net label, an electrical-rules report exists, and
   the diagram reached a clean report with at most three repairs.
3. **Given** a clean wiring diagram, **When** the board stage finishes
   successfully, **Then** the board has exactly two copper layers, one closed
   rectangular outline, a placed footprint for every part, routed copper, a
   design-rules report with no errors, and a board picture with no blocking
   placement defects, and the run is labeled validated.
4. **Given** a request that names a part outside the approved list or asks for
   a layer count other than two, **When** the operator submits it, **Then**
   GrokBoard explains what it cannot build and does not label a board as
   validated.
5. **Given** a wiring diagram that still has electrical errors after three
   repairs, **When** the third repair fails, **Then** GrokBoard stops, shows
   the electrical report, and does not start board placement or routing.

---

### User Story 2 - Watch the repair loop and inspect the board (Priority: P2)

While a generation runs, and after it finishes, the operator can see each
repair attempt. For a finished board revision the operator can look at the
three-dimensional picture and can pan and zoom read-only previews of the
wiring diagram and the board, including showing or hiding each copper layer.

**Why this priority**: The hackathon audience needs to see the loop work and
needs to judge the board without installing an editor.

**Independent Test**: Open a completed run, successful or failed, and confirm
the attempt history, the board picture, and both previews are usable without a
separate design tool.

**Acceptance Scenarios**:

1. **Given** a generation is in progress, **When** a repair attempt finishes,
   **Then** the history shows the stage, the attempt number, the problems
   found, and the pass or fail result before the run ends.
2. **Given** a board revision with a picture, **When** the operator opens the
   previews, **Then** they can pan and zoom the wiring diagram, pan and zoom
   the board, show or hide each of the two copper layers, and view the
   three-dimensional picture.
3. **Given** a run that stopped unvalidated, **When** the operator views it,
   **Then** the latest reports and the latest picture, if one was produced,
   are visible, and the run is labeled not validated.

---

### User Story 3 - Download the project and fabrication files (Priority: P3)

The operator downloads one archive for a finished run. A validated run's
archive is labeled validated and contains the board project plus the
fabrication files a board house needs for a two-layer board. An unvalidated
run may still be downloaded, and that download is labeled not validated.

**Why this priority**: A judge or teammate must be able to take the files away
and open them after the live demo.

**Independent Test**: Download the archive from a validated run and from a
failed run. Confirm the validated archive contains the project and fabrication
files, and the failed download is labeled not validated.

**Acceptance Scenarios**:

1. **Given** a validated run, **When** the operator downloads the archive,
   **Then** it contains the wiring-diagram file, the board file, the project
   file that opens them, fabrication artwork for both copper layers, both
   solder masks, both silkscreens, and the board outline, plus a drill file,
   and the archive is labeled validated.
2. **Given** a run that stopped unvalidated, **When** the operator downloads
   the latest files, **Then** the download is labeled not validated.
3. **Given** a run that is still in progress, **When** the operator looks for
   a download, **Then** a validated archive is not offered.

---

### Edge Cases

- An empty prompt, or text that does not describe a circuit, produces an
  explanation and does not start file generation.
- A request written so it cannot be interpreted produces the same refusal.
  The product does not guess a board from unrelated text.
- A request for one layer, four or more layers, a non-rectangular outline, a
  second board, or a part outside the approved list is refused with a reason.
- A request that omits a supply voltage still proceeds when a documented
  default applies, and that default is visible on the structured circuit.
- A request that would be electrically unsafe without a supporting part (for
  example an LED with no current limit) gains that supporting part from the
  approved list, and the addition is listed. If the operator forbids the
  supporting part, the run is refused.
- Electrical-rule or design-rule warnings are shown. Warnings alone do not
  fail a run. Errors do.
- If routing does not finish within its time limit, that board attempt fails
  and consumes one of the three board repairs.
- If a board picture cannot be produced, that board attempt fails. A missing
  picture cannot be treated as a pass.
- If the picture shows a part outside the outline, or two parts overlapping,
  that finding is blocking and consumes one board repair.
- After three failed board repairs, the run stops, shows the latest reports
  and picture, and is labeled not validated.
- Starting a second generation while one is active is refused until the
  current run finishes.
- A catalog entry that does not resolve to a stock symbol and footprint stops
  the run with an error. GrokBoard does not invent a replacement part.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST accept one natural-language hardware request at
  a time and MUST run at most one generation at a time.
- **FR-002**: The system MUST translate an accepted request into a structured
  circuit specification that names parts, net names, connections, placement,
  and the board outline.
- **FR-003**: Every part in a generated circuit MUST come from the approved
  catalog of verified stock library parts. The catalog MUST contain at least
  15 and at most 20 parts.
- **FR-004**: The system MUST show the structured circuit to the operator,
  including any default voltage, added supporting part, or other assumption
  it applied.
- **FR-005**: When a request cannot be expressed with the catalog, requires a
  layer count other than two, or requires a non-rectangular outline, the
  system MUST explain the refusal and MUST NOT label any result as validated.
- **FR-006**: The system MUST produce a KiCad 10 wiring-diagram file in which
  every net has a net label. Distant pins MUST be joined by those labels
  rather than by unlabeled wires.
- **FR-007**: The system MUST check every wiring-diagram revision with an
  electrical-rules check and MUST keep the machine-readable report.
- **FR-008**: When that report contains errors, the system MUST change the
  structured circuit and rebuild the wiring diagram from it, then check again.
  The system MUST NOT do this more than 3 times. The system MUST NOT patch the
  wiring-diagram file by hand or from raw model text.
- **FR-009**: If electrical errors remain after 3 repairs, the system MUST
  stop before placement and routing, MUST show the report, and MUST label the
  run not validated.
- **FR-010**: After a clean electrical check, the system MUST place each
  footprint and MUST add one closed rectangular outline on a two-layer board
  file.
- **FR-011**: The system MUST route copper with a headless autorouter. The
  operator MUST NOT be asked to draw traces. The language model MUST NOT
  supply trace geometry.
- **FR-012**: The system MUST check every board revision with a design-rules
  check and MUST keep the machine-readable report.
- **FR-013**: The system MUST produce a picture of every board revision that
  reaches rendering, and MUST inspect that picture. A part outside the
  outline and an overlap between two parts are blocking findings.
- **FR-014**: When the design-rules report contains errors, or the picture
  inspection reports a blocking finding, or the picture is missing, the
  system MUST change placement or other structured board decisions, rebuild
  the board, route it again, and recheck. The system MUST NOT do this more
  than 3 times.
- **FR-015**: A run MUST be labeled validated only when, for the same
  revision, the electrical report has no errors, the design-rules report has
  no errors, the board picture exists, and picture inspection reports no
  blocking placement defects.
- **FR-016**: The operator MUST be able to see each repair attempt during the
  run, including stage, attempt number, findings, and pass or fail.
- **FR-017**: The operator MUST be able to view the three-dimensional picture
  of the latest board revision that produced one.
- **FR-018**: The operator MUST be able to pan and zoom a read-only wiring
  diagram preview and a read-only board preview, and MUST be able to show or
  hide each copper layer. The previews MUST NOT edit the design.
- **FR-019**: For a validated run, the operator MUST be able to download one
  archive labeled validated that contains the KiCad 10 project and Gerber
  fabrication files for both copper layers, both masks, both silkscreens, the
  board outline, and the drill file.
- **FR-020**: For a run labeled not validated, any download MUST be labeled
  not validated, and a validated archive MUST NOT be offered.
- **FR-021**: Repair changes MUST be applied to the structured circuit, and
  the wiring diagram and board MUST be regenerated from that circuit. A
  repair MUST NOT consist of editing copper or file text in place.

### Key Entities

- **Design Request**: The operator's text, the time it was submitted, and the
  run status (running, validated, or not validated).
- **Structured Circuit**: Parts from the catalog, named nets, connections,
  applied defaults, footprint placement, and the rectangular outline. This is
  the only document repairs are allowed to change.
- **Catalog Part**: A human-readable function plus the verified stock symbol
  and stock footprint it is allowed to use.
- **Wiring-Diagram Revision**: Attempt number from 0 to 3 repairs, the diagram
  file, and its electrical-rules report.
- **Board Revision**: Attempt number from 0 to 3 repairs, the board file,
  design-rules report, board picture, and picture-inspection findings.
- **Repair Attempt**: Stage (wiring diagram or board), findings that caused
  it, and the structured-circuit change that followed.
- **Design Archive**: The downloadable package and its validated or not
  validated label.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On three prepared prompts that the catalog supports, an operator
  who never edits the design receives either a validated two-layer board or a
  run labeled not validated, with the matching reports visible.
- **SC-002**: At least two of those three prepared prompts finish validated.
- **SC-003**: Every validated board has zero electrical-rule errors, zero
  design-rule errors, and a picture in which every part lies inside the
  outline and no two parts overlap.
- **SC-004**: Every part on every generated board belongs to the approved
  catalog, and that catalog contains between 15 and 20 parts inclusive.
- **SC-005**: For every run, the visible history shows at most three wiring
  diagram repairs and at most three board repairs.
- **SC-006**: A supported prompt that needs no repairs produces a validated
  archive within 10 minutes of submission.
- **SC-007**: Every run ends within 20 minutes as either a validated archive
  or a labeled failure with its latest reports.
- **SC-008**: A request outside the catalog, outside two layers, or outside a
  rectangular outline is answered with a reason within 1 minute, and no
  validated archive is offered.
- **SC-009**: On a validated run, the operator can read the chosen parts, open
  both previews, view the board picture, and download the archive without
  leaving the session or using a separate editor.

## Assumptions

- The operator is a single demo user on a desktop browser. Accounts, sharing,
  phones, and more than one concurrent generation are out of scope.
- Requests are in English. One request produces at most one board.
- The three prepared prompts are: a 5 V pushbutton and LED; a 5 V to 3.3 V
  linear regulator with capacitors, a power indicator, and a pin header; and
  one catalog microcontroller with a decoupling capacitor, a reset button, and
  a status LED. The catalog MUST be able to build all three.
- If a supported prompt omits the supply, the default is 5 V. If it asks for a
  regulator and omits voltages, the default is 5 V in and 3.3 V out. Defaults
  are written onto the structured circuit.
- An LED request includes a series resistor from the catalog unless the
  operator forbids extra parts, in which case the request is refused. A
  catalog IC includes its required decoupling capacitor on the same terms.
- The board is a single rectangle on two copper layers with through-hole vias.
  Inner layers, blind vias, buried vias, flex, panels, controlled impedance,
  and differential-pair routing are out of scope.
- Routing attempts are limited to 3 minutes. An unfinished attempt counts as a
  failed board repair.
- Electrical and design-rule warnings are displayed and do not, by themselves,
  fail validation. Errors fail validation.
- Picture inspection is a blocking check only for parts outside the outline
  and for overlapping parts. Connectivity is judged by the design-rules
  report, not by the picture.
- Previews are read-only. Pan, zoom, and copper-layer visibility are the
  interactions in scope. In-browser editing is out of scope.
- The fabrication archive is a two-layer Gerber set plus drill and the KiCad
  project. A factory order, a centroid file, and a bill-of-materials purchase
  flow are out of scope.
- Simulation, custom symbols, custom footprints, and hand-drawn copper are out
  of scope.
- Inherited from the project constitution, which this specification does not
  weaken: design intent stays in a structured schema; deterministic builders
  are the only writers of the KiCad files; the model does not write raw KiCad
  files or copper geometry; copper is routed only by headless Freerouting;
  every accepted schematic and board is checked with `kicad-cli`, producing
  ERC JSON from `kicad-cli sch erc --format json`, DRC JSON from
  `kicad-cli pcb drc --format json`, and a PNG from `kicad-cli pcb render`;
  each of those check stages repairs at most 3 times; the catalog is 15 to 20
  verified KiCad 10 stock symbols and footprints. Application code is Python,
  and the structured circuit is a Pydantic model. Those names are obligations
  already ratified in the constitution. They are not a second design path.
