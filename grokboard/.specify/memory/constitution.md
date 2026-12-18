<!--
Sync Impact Report
- Version change: unratified template → 1.0.0
- Modified principles:
  - Template principle slots filled as
    I. Minimal Demo-Ready Scope;
    II. Structured Generation, Never Raw KiCad;
    III. Deterministic Routing;
    IV. Automatic Validation and Bounded Repair;
    V. Curated KiCad 10 Catalog
- Added sections:
  - Technology Constraints
  - Quality Gates
  - Governance (amendment procedure, versioning, compliance review)
- Removed sections: none
- Follow-up TODOs: none
-->

# Grokboard Constitution

## Core Principles

### I. Minimal Demo-Ready Scope

Grokboard MUST remain a minimal hackathon MVP with one demo path: a design
request in, a validated schematic and PCB out. Work that does not serve that
path MUST stay out of the project. The MVP MUST run as a demonstration without
a manual EDA editing step.

Rationale: The hackathon succeeds when a spectator can watch a board appear
and pass checks. Extra product surface competes with that path.

### II. Structured Generation, Never Raw KiCad

The language model MUST express design intent only as Pydantic models.
Deterministic builders MUST be the only code that serializes those models into
KiCad files. The model MUST NOT write raw KiCad S-expressions, `.kicad_sch`
files, `.kicad_pcb` files, or netlists. A step that copies model text into a
KiCad file MUST be rejected.

Rationale: Model-written S-expressions fail in ways a repair loop cannot
attribute. Schemas make every edit typed and diffable.

### III. Deterministic Routing

Builders MUST emit an unrouted board. Copper routing MUST then be performed
only by headless Freerouting. The language model, the builders, and any
hand-authored geometry MUST NOT place or edit copper traces, and
model-proposed track coordinates MUST NOT enter the generated PCB.

Rationale: Trace geometry is a solver problem. One headless router keeps DRC
failures attributable.

### IV. Automatic Validation and Bounded Repair

Every generated schematic and every generated PCB MUST be validated with
`kicad-cli` before it is accepted. A complete validation MUST produce all of
the following for that same revision:

- An electrical rules check (ERC) report in JSON.
- A design rules check (DRC) report in JSON.
- A 3D render of the board as a PNG.

A failed check MUST start a self-repair loop. The loop MUST NOT exceed 3
retries. Each retry MUST change only schema-valid design intent, then rebuild
and revalidate from scratch. After the third failed retry the run MUST stop
and return the latest ERC JSON, DRC JSON, and PNG when one was produced. An
unvalidated board MUST NOT be presented as success.

Rationale: Visual plausibility is not evidence. The retry cap stops a model
from looping on the same KiCad error.

### V. Curated KiCad 10 Catalog

The component catalog MUST contain only symbols and footprints from the
KiCad 10 stock libraries, and each entry MUST resolve in those libraries. The
catalog MUST hold at least 15 and at most 20 parts. A generated design MUST
reference only catalog parts. Adding or replacing a part MUST record the stock
library ids and a passing ERC and DRC on a reference use of that part.

Rationale: Symbol and footprint mismatches dominate failed generations. A
small verified set is the catalog the demo can trust.

## Technology Constraints

- Application code MUST be Python.
- Design documents exchanged with the model MUST be Pydantic models.
- Schematic and PCB output MUST target KiCad 10.
- Validation MUST invoke `kicad-cli` and MUST request JSON for ERC and DRC
  and PNG for the 3D render.
- Copper routing MUST invoke Freerouting in a headless mode.
- A second generation path, including another EDA suite, generated custom
  symbols, or model-authored geometry, MUST NOT be added.

## Quality Gates

- A run is successful only when ERC JSON reports no errors, DRC JSON reports
  no errors, and the 3D PNG file exists for that same revision.
- Repair input MUST be the validator JSON, plus the PNG path when one exists.
  Repair output MUST be an updated Pydantic design.
- Catalog edits MUST keep the part count inside 15 to 20 and MUST cite KiCad 10
  stock library ids.
- Specs, plans, and implementations MUST show the path schema, builder,
  Freerouting, `kicad-cli` checks, and at most 3 retries.
- A change that skips ERC, DRC, the PNG render, or the retry cap MUST fail
  review.

## Governance

This constitution supersedes conflicting practices, demo shortcuts, and model
suggestions. Amendments MUST be made in this file and MUST include a semantic
version bump:

- MAJOR: a principle is removed or redefined so existing specs no longer comply.
- MINOR: a principle or governing section is added or its obligations expand.
- PATCH: wording changes that do not change obligations.

An amendment MUST note which active specs and plans need a compliance recheck.
Reviews of a spec, plan, task list, and implementation MUST confirm Principles
II through V before the work is accepted. Complexity that leaves the single
demo path MUST be justified in the spec or removed. Feature specs under
`specs/` carry runtime detail and MUST NOT weaken these rules.

**Version**: 1.0.0 | **Ratified**: 2026-12-18 | **Last Amended**: 2026-12-18
