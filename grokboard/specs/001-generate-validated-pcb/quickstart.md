# Quickstart: Generate a Validated Two-Layer Board

Validation guide for the demo. Commands assume the repository root. Details of
the spec objects live in [data-model.md](data-model.md). Tool argv lives in
[contracts/tool-commands.md](contracts/tool-commands.md). The page the operator
touches is [contracts/ui.md](contracts/ui.md).

## Prerequisites

- Python 3.12 and uv
- KiCad 10 on `PATH` (`kicad-cli version` prints 10.x)
- A Python interpreter that can `import pcbnew` (`KICAD_PYTHON`)
- Java, and a Freerouting jar (`FREEROUTING_JAR`)
- A logged-in `grok` CLI (`grok` on `PATH`). Live prompts use that login.
  Do not export `XAI_API_KEY` for them.

Install the package and point the tool variables at the local binaries:

```text
uv sync
export KICAD_PYTHON=<interpreter that imports pcbnew>
export FREEROUTING_JAR=<path to freerouting.jar>
```

`grok` must already be logged in. The pipeline removes `XAI_API_KEY` from the
Grok child so the session stays on the subscription login.

## 1. Tools respond

```text
kicad-cli version
java -jar "$FREEROUTING_JAR" --version
"$KICAD_PYTHON" -c "import pcbnew"
```

Expected: KiCad reports 10.x, Freerouting prints a version and exits 0, and
the Python snippet prints nothing and exits 0.

## 2. Catalog resolves

```text
uv run pytest tests/integration/test_catalog.py
```

Expected: the catalog has between 15 and 20 entries, every symbol id and every
placeable footprint id exists in the KiCad 10 stock libraries, and the three
prepared prompts can be named with those entries. The three prompts are a 5 V
pushbutton and LED, a 5 V to 3.3 V regulator with capacitors and a header, and
one catalog microcontroller with a decoupling capacitor, a reset button, and a
status LED.

## 3. Builders without the model

```text
uv run pytest tests/integration/test_button_led_builders.py
```

This test feeds a fixed `CircuitSpec` for the button-and-LED prompt through
kiutils, `kicad-cli sch erc`, pcbnew, Freerouting, and `kicad-cli pcb drc`.
It does not call Grok.

Expected: ERC JSON has zero errors, DRC JSON has zero errors, `render.png`
exists, and courtyard math reports no off-board part and no overlap. The test
skips, with a clear reason, when `kicad-cli` or `FREEROUTING_JAR` is absent.

## 4. Demo page

```text
uv run streamlit run src/grokboard/ui/app.py
```

Open the local URL Streamlit prints.

### In-scope prompt

Submit: `5V supply, pushbutton, and an LED that lights while the button is held.`

Expected within 10 minutes when no repair is required, and within 20 minutes
in every case:

- The circuit panel lists only catalog parts and any applied default, including
  a series resistor if the model omitted one.
- The timeline shows at most three schematic repairs and at most three board
  repairs, and each row appears before the run ends.
- A validated outcome shows the 3D PNG, a KiCanvas preview that pans and zooms,
  a way to show `F.Cu` and `B.Cu` separately, and a download labeled validated.
- The zip contains the KiCad project, Gerbers for both copper layers, both
  masks, both silkscreens, the outline, and the drill file.

Repeat for the regulator prompt and the microcontroller prompt. At least two
of the three prompts end validated (spec SC-002).

### Refusal

Submit: `Four-layer RF board using a part that is not in the catalog.`

Expected within one minute: status Refused, a reason that names the limit,
no validated download.

### Busy lock

Start a prompt, then submit another before it finishes.

Expected: the second submission is refused and the first run continues.

### Failed run label

If a run ends not validated, the timeline still shows the reports, the PNG is
shown when one was produced, and the only download is labeled not validated.
The filename is `grokboard-not-validated.zip`.

## 5. Unit checks that do not need KiCad

```text
uv run pytest tests/unit
```

Expected: unknown catalog ids are rejected, the normalizer records defaults,
repair counters stop at 3, and a failed run cannot be packed as
`grokboard-validated.zip`.
