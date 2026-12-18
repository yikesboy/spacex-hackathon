# Data Model: Generate a Validated Two-Layer Board

Files under a run directory are the store. Pydantic v2 models in
`src/grokboard/models/` are the only structures the model and the builders
share. Field names below are the contract; types are the Python types the
schema will use.

## CatalogPart

One row of the checked-in catalog. Count of rows is 15 to 20. The MVP catalog
has 18 rows.

| Field | Required | Rules |
| --- | --- | --- |
| id | yes | Stable slug, unique. The model may name only these ids. |
| role | yes | Short function, for example `resistor` or `power_ground`. |
| symbol_lib_id | yes | KiCad 10 stock id, `Library:Name`. Must resolve on disk. |
| footprint_lib_id | no | Stock `Library:Name` for placeable parts. Empty for the four power symbols. |
| placeable | yes | False only for `GND`, `+5V`, `+3V3`, and `PWR_FLAG`. |
| keywords | yes | Words the classifier and the prompt use to map a request onto this row. |

A generated design that references any other symbol or footprint is invalid
before ERC runs.

## DesignRequest

| Field | Required | Rules |
| --- | --- | --- |
| text | yes | Operator prompt. Empty text never starts a run. |
| submitted_at | yes | UTC timestamp. |
| forbid_extra_parts | yes | True when the text refuses added supporting parts. |

## RequestDecision

First model call. Either branch is fully populated. There is no third state.

| Field | Required | Rules |
| --- | --- | --- |
| accepted | yes | False for unknown parts, non-rectangular outlines, layer counts other than 2, more than one board, or text that is not a circuit. |
| reason | yes | Shown to the operator. On refusal this is the whole result. |
| circuit | when accepted | A `CircuitSpec`. |

Refusal does not create schematic or board files and does not offer a
validated archive. It must complete within one minute.

## CircuitSpec

The only document repairs replace. Builders treat it as authoritative.

| Field | Required | Rules |
| --- | --- | --- |
| title | yes | Short name used in the project filename. |
| layer_count | yes | Literal `2`. |
| outline | yes | `Outline`. |
| parts | yes | List of `PlacedPart`. References are unique. |
| nets | yes | List of `NetSpec`. Every name is unique and is a legal KiCad net label. |
| applied_defaults | yes | List of strings. Empty when the model and the normalizer changed nothing. |
| notes | yes | Operator-visible assumptions. |

Validation:

- Every `PlacedPart.catalog_id` exists and is placeable.
- Every pin connection names a net in `nets`.
- Every net is connected to at least one pin or is a power net with its power symbol.
- `outline.kind` is `rectangle`.
- Width and height are at most 100 mm and 80 mm, and at least large enough for the courtyards plus a 2 mm margin.
- An LED net path includes a series resistor unless `forbid_extra_parts` caused a refusal.
- A placeable IC includes a decoupling capacitor on the same terms.

## Outline

| Field | Required | Rules |
| --- | --- | --- |
| kind | yes | Literal `rectangle`. |
| width_mm | yes | Positive, ≤ 100. |
| height_mm | yes | Positive, ≤ 80. |
| corner_x_mm | yes | Board origin. |
| corner_y_mm | yes | Board origin. KiCad Y grows downward. |

## PlacedPart

| Field | Required | Rules |
| --- | --- | --- |
| ref | yes | KiCad reference, unique, prefix matches the catalog role. |
| catalog_id | yes | Catalog slug. |
| value | yes | Display value, for example `330` or `ATmega328P-AU`. |
| x_mm | yes | Footprint anchor. |
| y_mm | yes | Footprint anchor. |
| rotation_deg | yes | One of 0, 90, 180, 270. |
| pins | yes | Map of pin number or name to a net name. |

The normalizer may fill `x_mm` and `y_mm` on a 0.5 mm grid. A repair may
replace them. Courtyards must lie inside the outline and must not overlap.
That check is geometry, not a model guess.

## NetSpec

| Field | Required | Rules |
| --- | --- | --- |
| name | yes | Label text. Power nets use `GND`, `+5V`, or `+3V3`. |
| kind | yes | `signal` or `power`. |
| is_ground | yes | True only for `GND`. |

## SchematicRevision

Written under `runs/<id>/schematic/attempt-<n>/`.

| Field | Required | Rules |
| --- | --- | --- |
| attempt | yes | 0 for the first build. 1, 2, or 3 for repairs. |
| circuit_path | yes | The `CircuitSpec` this attempt compiled. |
| sch_path | yes | `.kicad_sch` from kiutils, then `kicad-cli sch upgrade`. |
| erc_path | yes | JSON from `kicad-cli sch erc --format json`. |
| error_count | yes | Count of ERC violations whose severity is error. |
| warning_count | yes | Stored and shown. Does not fail the attempt. |
| passed | yes | True only when `error_count` is 0. |

## BoardRevision

Written under `runs/<id>/board/attempt-<n>/`. Created only after a passing
schematic revision.

| Field | Required | Rules |
| --- | --- | --- |
| attempt | yes | 0 through 3, same meaning as the schematic. |
| circuit_path | yes | Spec compiled for this attempt. |
| pcb_path | yes | Unrouted board from pcbnew, then the same file after SES import. |
| dsn_path | yes | Specctra export. |
| ses_path | no | Present only when Freerouting finishes. |
| drc_path | yes | JSON from `kicad-cli pcb drc --format json`. |
| render_path | no | PNG. Absent only when render itself fails, which fails the attempt. |
| svg_dir | yes | Schematic SVG and per-layer board SVG. |
| inspection_path | yes | `PlacementInspection` JSON. |
| geometry_defects | yes | Off-board or overlap items from courtyard math. |
| error_count | yes | DRC errors plus blocking placement defects. |
| passed | yes | True only when DRC errors are 0, the PNG exists, and blocking placement defects are 0. |

## PlacementInspection

Model output for one render. It is not allowed to contain coordinates for new
tracks.

| Field | Required | Rules |
| --- | --- | --- |
| off_board_refs | yes | References the model believes cross the outline. |
| overlap_pairs | yes | Pairs of references the model believes overlap. |
| notes | yes | Non-blocking comments. |

A blocking defect is any `geometry_defects` entry, plus any model entry that
names the same references. Model-only entries stay in `notes`.

## RepairAttempt

One timeline row. Appended to `events.jsonl` as soon as the attempt finishes.

| Field | Required | Rules |
| --- | --- | --- |
| stage | yes | `schematic` or `board`. |
| attempt | yes | 1, 2, or 3. Attempt 0 is a build event, not a repair. |
| findings | yes | Normalized violations fed back to the model. |
| passed | yes | Result of the rebuild. |
| circuit_changed | yes | True when the replacement spec differs. |

The schematic stage never exceeds three repairs. The board stage never exceeds
three repairs. These counters are independent.

## NormalizedViolation

The shape stored in the timeline and sent back to the model. The raw KiCad
JSON is kept beside it.

| Field | Required | Rules |
| --- | --- | --- |
| source | yes | `erc`, `drc`, `geometry`, or `vision`. |
| severity | yes | `error` or `warning`. |
| code | yes | KiCad type string, or `off_board`, or `overlap`. |
| message | yes | Human-readable. |
| refs | yes | Reference designators involved, when known. |

## Run

| Field | Required | Rules |
| --- | --- | --- |
| id | yes | Directory name. Unique. |
| request | yes | `DesignRequest`. |
| status | yes | See states below. |
| decision | yes | `RequestDecision` once classification returns. |
| schematic_repairs | yes | Integer 0 to 3. |
| board_repairs | yes | Integer 0 to 3. |
| validated_revision | no | Board attempt number when status is `validated`. |
| archive_path | no | Set only when a zip exists. |
| archive_label | no | `validated` or `not_validated`. Never `validated` unless status is `validated`. |

### States

```text
idle
  -> classifying
classifying
  -> refused
  -> building_schematic
building_schematic
  -> repairing_schematic      when ERC errors remain and schematic_repairs < 3
  -> failed_schematic         when ERC errors remain and schematic_repairs = 3
  -> building_board           when ERC has zero errors
repairing_schematic
  -> building_schematic       rebuild starts
building_board
  -> repairing_board          when DRC, render, or blocking placement fails
                              and board_repairs < 3
  -> failed_board             when those failures remain and board_repairs = 3
  -> validated                when DRC errors are 0, PNG exists, and blocking
                              placement defects are 0
repairing_board
  -> building_board           full rebuild, including a new route
```

`refused`, `failed_schematic`, `failed_board`, and `validated` are terminal.
A run still in a non-terminal state at 20 minutes moves to `failed_board` or
`failed_schematic` with a timeout finding. A routing subprocess still in
progress at 180 seconds fails that board attempt only.

`building_board` always recompiles the schematic from the current
`CircuitSpec` before placing parts, so the two files cannot describe different
circuits.

## DesignArchive

| Field | Required | Rules |
| --- | --- | --- |
| label | yes | `validated` or `not_validated`. |
| filename | yes | `grokboard-validated.zip` or `grokboard-not-validated.zip`. |
| contents | yes | `.kicad_pro`, `.kicad_sch`, `.kicad_pcb`, Gerbers for `F.Cu`, `B.Cu`, `F.Mask`, `B.Mask`, `F.SilkS`, `B.SilkS`, `Edge.Cuts`, the drill file, `erc.json`, `drc.json`, and `render.png` when those outputs exist. |

A run that refused before any file was written has no archive. A run that is
still in progress does not offer the validated filename.

## Relationships

- A `Run` has one `DesignRequest`, one `RequestDecision`, and at most one
  current `CircuitSpec`.
- A `CircuitSpec` references many `CatalogPart` rows and owns its `PlacedPart`
  and `NetSpec` lists.
- Each schematic or board attempt stores the `CircuitSpec` it compiled.
- `RepairAttempt` rows point at the attempt they produced.
- `DesignArchive` is built from the latest attempt only.
