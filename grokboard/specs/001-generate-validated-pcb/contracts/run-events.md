# Contract: Run directory and events

One active run. The lock file is `runs/ACTIVE`. A second start is refused
while the lock is held. Each run lives in `runs/<id>/`.

```text
runs/<id>/
  request.json
  decision.json
  circuit.json
  events.jsonl
  schematic/attempt-<n>/
    circuit.json
    board.kicad_sch
    erc.json
  board/attempt-<n>/
    circuit.json
    board.kicad_pro
    board.kicad_pcb
    board.dsn
    board.ses
    drc.json
    render.png
    inspection.json
    svg/
  archive/
    grokboard-validated.zip
    grokboard-not-validated.zip
```

`board.ses` is absent when the router does not finish. The validated zip and
the not-validated zip are never both present. `circuit.json` at the run root
is the latest normalized spec.

## events.jsonl

Append-only. One JSON object per line. The UI reads this file while the run
is in progress. Writers flush after each line.

Common fields: `ts` (UTC ISO-8601), `status` (the run state after this event),
`stage` (`classify`, `schematic`, `board`, or `archive`).

| event | When | Extra fields |
| --- | --- | --- |
| `classified` | Decision is stored | `accepted`, `reason` |
| `spec_ready` | Normalizer finishes | `applied_defaults` |
| `attempt_finished` | ERC or the board checks finish | `attempt` (0–3), `passed`, `error_count`, `warning_count`, `findings` |
| `repair_started` | A replacement spec was requested | `attempt` (1–3) |
| `terminal` | Run reaches a terminal state | `archive_label` or null |

`findings` is a list of `NormalizedViolation` objects from the data model.
`attempt_finished` for the board stage is written only after DRC, render, and
inspection have all been attempted, so the timeline does not show a pass
before the picture exists.

A reader that sees `status` of `refused`, `failed_schematic`, `failed_board`,
or `validated` treats the run as finished. Any other status means the UI keeps
polling.

## Archive label

| Terminal status | Zip | Button label |
| --- | --- | --- |
| `validated` | `grokboard-validated.zip` | Validated |
| `failed_schematic` or `failed_board` | `grokboard-not-validated.zip` if any KiCad file exists | Not validated |
| `refused` | none | No download |

The zip always includes the latest `.kicad_pro`, `.kicad_sch`, and
`.kicad_pcb` that exist, the Gerber and drill files when the board stage
produced them, and `erc.json`, `drc.json`, and `render.png` when they exist.
It does not include `.dsn` or `.ses`.
