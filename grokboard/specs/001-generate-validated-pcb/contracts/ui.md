# Contract: Demo UI

One Streamlit page. Desktop width. No login, no second page, no editor.

The page reads `runs/ACTIVE` and that run's `events.jsonl`, `circuit.json`,
and latest attempt files. While `status` is non-terminal it refreshes on a
short poll. The operator can submit a prompt only when no run is active.

## Regions

| Region | Source | Behavior |
| --- | --- | --- |
| Prompt | operator | One text area and a submit button. Disabled while a run is active. |
| Status | `Run.status` | Visible words: Running, Validated, Not validated, Refused. |
| Circuit | `circuit.json` | Parts, values, nets, and `applied_defaults`. Hidden when the run was refused before a spec existed. The refusal `reason` is shown instead. |
| Timeline | `events.jsonl` | Stage, attempt number, findings, pass or fail. A new line appears without waiting for the terminal event. |
| 3D picture | latest `render.png` | Shown when the file exists, including on a failed board run. |
| Preview | KiCanvas | `<kicanvas-embed controls="full" nodownload>` fed by blob URLs of the latest `.kicad_sch` and `.kicad_pcb`. Pan and zoom come from the viewer. Copper layers `F.Cu` and `B.Cu` are toggled from the viewer's layer control. |
| Layer fallback | SVG files | Shown only if the KiCanvas layer control cannot hide a copper layer. One image for `F.Cu` and one for `B.Cu`, with a control to switch which image is visible. |
| Download | archive | One button. Label matches `archive_label`. Absent while the run is in progress and absent on refusal with no files. |

The preview does not save edits back to disk. The page does not embed a
router window or a KiCad editor.

## Copy the operator must be able to read

- Which catalog parts were chosen.
- Any default the normalizer applied.
- How many schematic repairs ran, and that the number is at most 3.
- How many board repairs ran, and that the number is at most 3.
- Whether the download is validated or not validated.

## Out of scope for this page

Accounts, a mobile layout, in-browser editing, a second concurrent run, and
any download control inside KiCanvas.
