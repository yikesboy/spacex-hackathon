# Contract: External tool commands

Wrappers in the Python package are the only callers. Paths below are the
attempt directory. Commands run with the operator's environment so KiCad can
see its stock libraries. A non-zero exit other than the documented violation
code fails that attempt.

`kicad-cli` must report a 10.x version. The pcbnew steps run with
`KICAD_PYTHON`. Freerouting runs with `java` and `FREEROUTING_JAR`. Grok runs
as the logged-in `grok` CLI. The child process unsets `XAI_API_KEY`.

## Grok session

One session per classify, schematic repair, board repair, or render
inspection. Classify and schematic repair pass `--max-turns 1`. Board repair
and render inspection omit `--max-turns`. Every session must finish as JSON
matching the stage schema. Working directory is the attempt directory. Shell,
file-write, and subagent tools are disallowed. A non-zero exit, a missing
`structured_output`, or a timeout fails that stage's attempt.

Circuit spec (classify and schematic repair):

```text
grok -p --model grok-4.7 \
  --json-schema <stage-schema.json> \
  --output-format json \
  --max-turns 1 \
  --system-prompt-override "Reply in this turn with only the structured object for the schema. Do not call tools, read files, or write KiCad text." \
  --no-subagents --no-plan --disable-web-search \
  --disallowed-tools "run_terminal_cmd,task,Agent,search_replace,write,read_file,grep,list_dir" \
  <prompt text>
```

`Bash` and `Edit` are not tool ids on this CLI. They warn and remove nothing.
The denylist uses the ids that remove the shell, the editor, the writer, the
reader, and subagents, so the one circuit-spec turn is the structured answer.

PCB design (board repair and render inspection):

```text
grok --model grok-4.7 \
  --json-schema <stage-schema.json> \
  --output-format json \
  --system-prompt-override "Reply in this turn with only the structured object for the schema. Do not call tools, read files, or write KiCad text." \
  --no-subagents --no-plan --disable-web-search \
  --disallowed-tools "run_terminal_cmd,task,Agent,search_replace,write,read_file,grep,list_dir" \
  --prompt-json <content-blocks-including-the-png>
```

`--prompt-json` starts the headless session. Do not also pass `-p`.
Do not pass `--yolo` or `--always-approve`. Classify times out at 180
seconds. Repair and inspection time out at 120 seconds. The process group is
killed at the timeout.

## Schematic

Write the file with kiutils, then:

```text
kicad-cli sch upgrade <attempt>/board.kicad_sch
kicad-cli sch erc --format json --output <attempt>/erc.json \
  --severity-error --severity-warning --units mm --exit-code-violations \
  <attempt>/board.kicad_sch
```

Exit code 5 means the JSON contains violations. The wrapper still reads the
JSON. Error-severity items fail the attempt. Warning-severity items do not.

```text
kicad-cli sch export svg --output <attempt>/svg/ <attempt>/board.kicad_sch
```

## Board assembly and Specctra

Invoked as `KICAD_PYTHON` running the assembly module. The module must call:

- `pcbnew.LoadBoard` or a new board saved with `pcbnew.SaveBoard`
- `pcbnew.ExportSpecctraDSN(board, dsn_path)` using the overload that takes a
  board
- after a successful route, `pcbnew.ImportSpecctraSES(board, ses_path)` using
  the overload that takes a board, then `SaveBoard`

If that import overload is missing on the installed KiCad 10, the same module
runs once under `xvfb-run -a`. There is no further fallback.

Footprints come from the catalog's stock footprint ids. Nets come from
`CircuitSpec`. The script does not read model-authored S-expressions.

## Autorouter

One hundred eighty second timeout. On timeout the process group is killed and
the attempt fails.

```text
java -jar "$FREEROUTING_JAR" \
  --gui.enabled=false \
  --feature_flags.offline_mode=true \
  --router.optimizer.enabled=false \
  --router.autorouter.max_passes=20 \
  -de <attempt>/board.dsn+<attempt>/board.kicad_pro+<attempt>/board.kicad_pcb \
  -do <attempt>/board.ses
```

A missing `board.ses` fails the attempt. The wrapper does not edit the SES
file.

## Design rules, render, SVG, fabrication

```text
kicad-cli pcb drc --format json --output <attempt>/drc.json \
  --severity-error --severity-warning --units mm \
  --schematic-parity --exit-code-violations \
  <attempt>/board.kicad_pcb

kicad-cli pcb render --output <attempt>/render.png \
  --side top --quality basic --width 1280 --height 720 \
  --rotate -45,0,45 \
  <attempt>/board.kicad_pcb

kicad-cli pcb export svg --output <attempt>/svg/ \
  --layers F.Cu,B.Cu,Edge.Cuts --mode-multi \
  <attempt>/board.kicad_pcb

kicad-cli pcb export gerbers --output <archive-staging>/ \
  --layers F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,Edge.Cuts \
  <attempt>/board.kicad_pcb

kicad-cli pcb export drill --output <archive-staging>/ \
  <attempt>/board.kicad_pcb
```

Gerber and drill run only when a board attempt is being packed into a zip.
DRC, render, and SVG run for every board attempt. Render failure fails the
attempt even when DRC is clean.

The project template copied to `board.kicad_pro` is a two-layer KiCad 10
project. The wrapper does not ask `kicad-cli` for inner copper layers.
