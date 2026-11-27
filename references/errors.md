# Failure modes and recovery

The skill distinguishes **material missing**, **material unreadable**, **task
ambiguous**, and **translation partial**. Each gets a different status and a
different human hand-off.

| Situation | Detection | Action | Final status |
|---|---|---|---|
| `case.json` missing | `inspect_case.py` warning | Read `task.md`; scan `/input` for materials; use default contract | `partial` if work proceeds |
| `case.json` malformed | JSON parse error captured | Same as above; keep the error in `uncertainty` | `partial` |
| No material found | `case_brief.materials` empty | Stop extraction; ask for the file; do not invent a paper | `failed` |
| Material path declared but missing | `missing_materials` list | Report the exact path; try conventional locations | `failed` for that source |
| PDF encrypted | PyMuPDF error | Try an empty password; if still closed, report the error and stop that source | `failed` for that source |
| No text layer | page text < 40 chars | Render at 300 dpi and OCR; mark OCR page | `partial` if OCR used |
| OCR unavailable | no `pytesseract`/`tesseract` | List `unreadable_pages`; keep rendered crops | `partial`/`failed` |
| Scanned/blurred page | OCR text but low confidence or many replacement characters | Keep crop, flag `ocr_low_confidence`, do not smooth over missing words | `partial` |
| Formula/table is an image | image block with no text | Translate caption; flag image-only region with page/bbox | `partial` |
| Two-column order uncertain | block bboxes straddle the midpoint | Column ordering is recorded; verify page anchors; flag `layout_uncertain` if a paragraph looks interleaved | `partial` if unresolved |
| Mixed languages | source paragraph language differs | Translate only source-language spans; preserve target-language text as `kept_as_is` | `success`/`partial` |
| Reference list unparseable | no consistent numbering or OCR noise | Translate readable entries; list unparsed ones; never invent | `partial` |
| Contract absent | `contract.shape == none` | Use the default superset result shape | `success` if translation complete |
| Contract field unknown | `contract_report.unmapped_required` nonempty | Add `work/contract_map.json`; otherwise report honestly | `partial` |
| Budget exhausted | remaining chunks > time | Stop translating, finalize written chunks with `status: partial` and the remaining pid list | `partial` |
| Target empty for a pid | `verify.py` missing/empty | Re-translate that paragraph or mark it untranslatable with a reason | `partial` |
| Number/citation/formula flag | `verify.py` critical | Re-read the source sentence; restore the token; re-run the check | `success` only after repair |
| Negation flag | `verify.py` critical | Compare the source cue with the target; restore or correct the negation | `success` only after repair |

## What not to do

- Do not translate a page you could not read from the title or from general
  knowledge.
- Do not replace a missing formula with a plausible-looking one.
- Do not renumber references, figures or tables to hide a gap.
- Do not mark a partial run as `success`.
- Do not put a guess in `target` and a contradictory note in `notes`; put the
  literal best reading in `target` and the alternative in `uncertainty`.

## Human hand-off

`verification_report.json.manual_review` lists:

- missing/empty/duplicate pids;
- critical pids;
- unreadable pages;
- locked terms with missing renderings.

`result.json.uncertainty` repeats the actionable items with paragraph IDs, so a
reviewer can jump straight to the page and bbox.
