# Contract: CircuitSpec and model turns

The logged-in `grok` CLI runs one session per stage. The command is
`grok -p --model grok-4.7 --json-schema <schema> --output-format json`, with
`--prompt-json` when the stage includes a PNG. Classify and schematic repair
pass `--max-turns 1`. Board repair and render inspection omit `--max-turns`
so the PCB session can verify the picture and adapt placement. The process
unsets `XAI_API_KEY`. The wrapper reads `structured_output` and discards the
session when that object is missing or is not the Pydantic type for the
stage. The argv is in [tool-commands.md](tool-commands.md).

Catalog ids are a closed enum generated from the checked-in catalog. The
schema's `additionalProperties` behavior is the Pydantic default for the
models below: unknown fields fail validation.

## Turn 1: classify and specify

One turn (`--max-turns 1`).

Input: the operator text plus the catalog table (id, role, symbol, footprint,
keywords) and the default rules from the spec.

Final object: `RequestDecision`

```json
{
  "accepted": true,
  "reason": "Button, LED, and 5 V supply are in the catalog.",
  "circuit": {
    "title": "button-led",
    "layer_count": 2,
    "outline": {
      "kind": "rectangle",
      "width_mm": 40,
      "height_mm": 30,
      "corner_x_mm": 0,
      "corner_y_mm": 0
    },
    "parts": [],
    "nets": [],
    "applied_defaults": [],
    "notes": []
  }
}
```

On `accepted: false`, `circuit` is null, the run status becomes `refused`, and
no KiCad file is written.

The deterministic normalizer then runs. It may append to `applied_defaults`,
add the series resistor or decoupling capacitor, and fill missing placement.
The operator sees the normalized spec, not the raw model object.

## Turn 2: schematic repair

One turn (`--max-turns 1`). Used only when ERC reports one or more errors and
`schematic_repairs < 3`.

Input: the current `CircuitSpec`, the normalized ERC violations, and the
catalog enum. The prompt states that the reply replaces the spec and must not
contain KiCad text.

Final object: `CircuitSpec`

The builder compiles the replacement from scratch. The previous `.kicad_sch`
is left on disk as history and is not patched.

## Turn 3: board repair

Several turns. Used only when the board attempt fails and `board_repairs < 3`.

Input: the current `CircuitSpec`, normalized DRC violations, geometry defects,
vision notes, and the catalog enum.

Final object: `CircuitSpec`

The pipeline then rebuilds the schematic, the board, the Specctra route, DRC,
and the render. The model does not receive or return `.dsn`, `.ses`, or track
points.

## Turn 4: vision inspection

Several turns. `--prompt-json` carries two content blocks:

1. An image block for `render.png`: `{"type":"image","mimeType":"image/png","data":"<base64>"}`.
2. A text block listing each reference and its courtyard box in millimeters,
   plus the outline rectangle.

Final object: `PlacementInspection`

```json
{
  "off_board_refs": [],
  "overlap_pairs": [],
  "notes": []
}
```

`overlap_pairs` entries are two catalog references. Findings that name an
unknown reference are dropped. This object never contains a replacement
circuit or copper geometry.

## Rejection rules

- A part id outside the catalog fails validation locally and is not written
  to a KiCad file.
- `layer_count` other than 2 fails validation.
- `outline.kind` other than `rectangle` fails validation.
- A session that ends without a valid `structured_output`, or whose text is
  KiCad S-expression, counts as a failed repair of the stage that asked for
  it, until that stage's cap.
