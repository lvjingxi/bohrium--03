---
name: weekly-skill
description: Evidence-anchored scientific literature translation workbench for English→Chinese and Chinese→English papers. Use when the task asks to translate a paper, PDF, section, abstract or caption; produce bilingual paragraph alignment; build and enforce a terminology glossary; or verify that numbers, units, citations, formulas, negation and paragraph coverage survived translation. Includes PDF/Office/LaTeX extraction, stable paragraph IDs with page and bounding-box provenance, glossary locking, chunked long-document translation, mechanical QA, honest uncertainty reporting, and an output_contract-driven result.json.
---

# Scientific Literature Translation Workbench

This skill turns a real paper into a **reviewable bilingual deliverable**, not a free-form summary.
Every translated paragraph keeps a stable paragraph ID, a page/anchor, the source quote, the
translation, the terminology used, and an uncertainty note. Mechanical checks catch the failures
that ordinary translation misses: dropped paragraphs, changed numbers, lost citation markers,
mangled formulas, flipped negation, and inconsistent terminology.

## When to use

Trigger this skill when the user or the task asks for any of:

- 翻译 / 中译 / 英译 / literature translation / bilingual translation of a paper or PDF
- 双语对照 / paragraph alignment / 逐段翻译 / 全文翻译 / 长文分段翻译
- 术语表 / terminology consistency / glossary-driven translation
- 译文核验 / translation QA / check numbers, citations, formulas or references
- extracting a paper's paragraphs with page numbers before answering questions about it

Do **not** use it to invent a translation of material that was not supplied. If no source file is
readable, report `status: "failed"` with the reason and the pages that could not be read.

## Hard rules

1. **Read the actual bytes.** Never infer a paper's content from its filename, title, abstract label,
   challenge label, or a previous run. Open `/input/case.json`, `/input/task.md`, and every material
   path they name.
2. **The input contract is authoritative.** `case.json` may contain an `output_contract` (also named
   `outputContract`, `contract`, `outputs`, or `required_outputs`). Every field it names must appear
   in `/app/output/result.json` with the requested shape. The contract can add fields; it never
   authorises dropping the evidence fields below.
3. **One source paragraph → one target paragraph.** Never merge, split, reorder, or silently omit a
   paragraph. Every selected source `pid` appears exactly once in the output.
4. **Preserve tokens verbatim:** Arabic numerals, units, percentages, p-values, citation markers
   (`[12]`, `(Smith et al., 2020)`), equation labels, figure/table numbers, URLs, DOIs, gene/protein
   names, chemical formulas, and inline math. Translate the prose around them.
5. **Glossary first, then translation.** Locked terms must use the locked target string (or one of
   its `|`-separated aliases) in every paragraph where the source term occurs, including title,
   abstract, captions and conclusion. If a locked rendering is genuinely wrong, record a
   `glossary_change_request`; do not silently change it.
6. **Never fabricate.** Do not invent page numbers, quotations, OCR text, references, measurements,
   or a translation for a page you could not read. Unreadable or ambiguous material goes into
   `uncertainty` and lowers `status` to `partial` or `failed`.
7. **Save early.** Write each translated chunk to disk as soon as it is produced. A partial but
   honest result beats a lost perfect one. The runtime budget is finite (see `references/budget.md`).

## Inputs and outputs

| Path | Meaning |
|---|---|
| `/input/case.json` | Case definition, material paths, `output_contract`, and `case_id` |
| `/input/task.md` | The actual task statement; read it before choosing scope |
| material files | PDF, DOCX, PPTX, TeX, Markdown or text referenced by the case |
| `/app/work/` | Scratch space for extraction, chunks and intermediate JSON |
| `/app/output/result.json` | Required final result; contains `case_id` and every contract field |
| `/app/output/bilingual.md` | Human-reviewable bilingual document with page/paragraph anchors |
| `/app/output/glossary.csv` | The executed glossary (source, target, locations, notes) |
| `/app/output/verification_report.json` | Mechanical QA findings and the manual-review list |
| `/app/output/translation.jsonl` | One JSON object per translated paragraph |
| `/app/output/evidence.jsonl` | Page, bbox, quote and character offsets for each paragraph |

## Quick start

Set the skill directory once. The evaluator installs the skill at `/skills/weekly-skill`; when you
run from a checkout, point `SKILL_DIR` at this directory instead.

```bash
export SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
mkdir -p /app/work /app/output

# 0. Inspect the case and the real task. Prints the contract and the material files it found.
python3 "$SKILL_DIR/scripts/inspect_case.py" \
  --case /input/case.json --task /input/task.md --work /app/work

# 1. Extract every material file. Repeat --input for multiple sources.
python3 "$SKILL_DIR/scripts/extract.py" \
  --input /input/<material>.pdf --work /app/work --source-id S1 --ocr auto

# 2. Build glossary candidates, then write /app/work/glossary.csv (see below).
python3 "$SKILL_DIR/scripts/glossary.py" candidates \
  --paragraphs /app/work/paragraphs.jsonl --out /app/work/glossary_candidates.json --top 80

# 3. Choose scope (edit /app/work/scope.json if the task names sections/pages) and build chunks.
python3 "$SKILL_DIR/scripts/prepare.py" \
  --paragraphs /app/work/paragraphs.jsonl --glossary /app/work/glossary.csv \
  --work /app/work --max-chars 2400 --max-paragraphs 20

# 4. Translate each chunk into /app/work/translations/chunk-001.jsonl (see protocol below).
#    Then check the chunk:
python3 "$SKILL_DIR/scripts/check_chunk.py" \
  --chunk /app/work/chunks/chunk-001.json --translation /app/work/translations/chunk-001.jsonl \
  --paragraphs /app/work/paragraphs.jsonl --glossary /app/work/glossary.csv

# 5. Full mechanical verification and honest status.
python3 "$SKILL_DIR/scripts/verify.py" \
  --paragraphs /app/work/paragraphs.jsonl --translations /app/work/translations \
  --glossary /app/work/glossary.csv --work /app/work

# 6. Assemble result.json and the human-readable artifacts.
python3 "$SKILL_DIR/scripts/finalize.py" \
  --case /input/case.json --brief /app/work/case_brief.json \
  --paragraphs /app/work/paragraphs.jsonl --translations /app/work/translations \
  --glossary /app/work/glossary.csv --verification /app/work/verification.json \
  --out /app/output
```

The scripts are deliberately dependency-light. They use PyMuPDF → pdfplumber → pypdf →
`pdftotext` in that order, and fall back to OCR only when a PDF page has no usable text layer. See
`references/dependencies.md`.

## Workflow in detail

### 0. Inspect (`inspect_case.py`)

Produces `/app/work/case_brief.json`:

- `case_id`, task text, language direction guess, material list with resolved paths;
- `output_contract`: normalised required fields, types, descriptions and any requested file paths;
- warnings for missing files, malformed JSON, or a contract that is a bare list/string.

If the task names a section range, page range, or specific questions, record it in
`/app/work/scope.json` before step 3. If the contract is non-standard, write
`/app/work/contract_map.json` (see `references/output-contract.md`) and finalize will honour it.

### 1. Extract (`extract.py`)

`extract.py` writes `sources.json` and `paragraphs.jsonl`. Each paragraph record carries:

```json
{"pid":"S1-p003-b004","source_id":"S1","ordinal":7,"page":3,"page_end":3,
 "bbox":[72.0,210.5,523.1,388.9],"kind":"body","section":"3 Method",
 "text":"...","char_count":812,"continued":false,"extraction":"pymupdf","ocr":false}
```

- Two-column pages are ordered column-by-column; full-width blocks act as separators.
- Repeated running headers/footers are removed and reported, not translated.
- A paragraph that continues across a page/column is merged into one record with `spans` and
  `page_end`; `continued: true` marks it.
- Captions, table text, headings and equations are separate `kind` values. They are translated, not
  discarded, unless the task explicitly excludes them.
- Image-only figures receive rendered page crops under `/app/work/figures/` and an
  `uncertainty` note; their captions are still translated.
- If no text layer exists, OCR is attempted. If OCR is unavailable, the page is listed in
  `sources.json.unreadable_pages` and the run must be `partial`/`failed`; do not guess.

### 2. Glossary (`glossary.py` + `glossary.csv`)

`glossary.py candidates` ranks acronyms, repeated multiword terms, domain-looking words, units and
emphasised terms. It does not translate them. Read the candidates and write
`/app/work/glossary.csv` with this header:

```csv
source,target,aliases,category,locked,notes
attention,注意力,,method,true,core mechanism
self-attention,自注意力,自注意力机制,method,true,hyphenated form uses the same target
```

- `aliases` is `|`-separated; any alias counts as an acceptable rendering.
- `locked=true` means every occurrence must use the target/alias. Lock the 20–60 terms that matter
  for the task; leave rare one-off terms unlocked rather than forcing a bad rendering.
- Merge `assets/glossary-seed.csv` for general academic vocabulary if it helps; the case's own
  terms take precedence.
- After translation, `glossary.py check` reports missing locked renderings and writes the
  per-paragraph occurrence map used by `finalize.py`.

### 3. Translate each chunk

`prepare.py` writes `/app/work/chunks/chunk-NNN.json`, each containing `pids`, source paragraphs,
neighbouring context, the applicable glossary rows, and the exact output filename. Produce
`/app/work/translations/chunk-NNN.jsonl` with **one JSON object per source pid**:

```json
{"pid":"S1-p003-b004","target":"……译文……","notes":"把 its 明确为 attention mechanism；keep [12]","terms":["注意力"],"uncertainty":[]}
```

Translation protocol (also in `references/quality-rules.md`):

1. Read the whole chunk before translating; use `context.prev` to resolve pronouns and `context.next`
   to keep connectives coherent.
2. Translate sentence by sentence inside each paragraph. Do not add headings, summaries, or
   explanations to the target text.
3. Keep every numeral, unit, citation marker, equation token, figure/table number and Latin name
   exactly as it appears. If the source itself is garbled, keep the garbled token and flag it.
4. Use the locked target for every glossary term. Record the term actually used in `terms`.
5. If a sentence is ambiguous, translate the most literal defensible reading and put the alternative
   in `uncertainty` — never silently smooth it away.
6. Write the JSONL immediately after each chunk. Re-read it before moving on.

### 4. Verify and repair (`verify.py`, `check_chunk.py`)

`verify.py` checks, per paragraph and document-wide:

- **Coverage:** every selected pid present exactly once; no extra or empty targets.
- **Numbers/units:** the numeric multiset and unit tokens survive (formatting variants are tolerated
  but reported).
- **Citations:** `[n]`, author-year, `\cite{...}`, superscript markers and reference numbers survive.
- **Formulas/equations:** inline math, `\ref`, equation numbers and chemical formulas survive.
- **Figure/table references:** `Fig. 3`, `Table 2`, `Scheme 1`, `Eq. (4)` survive and stay matched.
- **Negation/limitation:** source negation and hedge cues have a target counterpart; a flipped or
  dropped negation is `critical`.
- **Terminology:** every locked source term in a paragraph has its target/alias in that paragraph;
  title/abstract/caption coverage is reported separately.
- **Untranslated text:** target identical to source, target too short, or target mostly Latin text
  when the target language is Chinese.
- **Structure:** pids in source order, captions/tables present, no duplicated paragraph.

Critical findings block `status: "success"`. Repair the affected paragraphs and re-run. Warnings are
listed in `verification_report.json` for the human reviewer; do not hide them.

### 5. Finalize (`finalize.py`)

`finalize.py` writes `result.json`, `bilingual.md`, `translation.jsonl`, `glossary.csv`,
`evidence.jsonl`, `verification_report.json` and `run_manifest.json`. It sets:

- `status`: `success` only when coverage is 100%, no critical findings, and no global uncertainty;
  `partial` when anything is missing or flagged; `failed` when no usable translation exists.
- `case_id`: copied from the case (never invented).
- every contract field, resolved by name/alias; unresolved fields are listed in
  `contract_report.json` and force `partial` rather than being filled with invented content.

## output_contract adaptation

The contract is read from `case.json`; `inspect_case.py` prints its normalised shape. Support is
built in for:

- a list of field names (`["case_id","translation","glossary","evidence"]`);
- an object of field → type/description (`{"translation":"array", ...}`);
- JSON-Schema-like `{"properties":{...},"required":[...]}`;
- a nested contract with `fields`, `required`, `artifacts` or `outputs`.

If a field is not recognised, write `/app/work/contract_map.json`:

```json
{"required_field": "translation.paragraphs",
 "another_field": "@artifact:bilingual.md",
 "literal_field": {"fixed": "value"}}
```

Dotted paths read the canonical result; `@artifact:<relative path>` points at a produced file.
Unmapped required fields are reported honestly; they are never fabricated. See
`references/output-contract.md` for worked examples.

## Exception handling

| Situation | Action |
|---|---|
| `case.json` missing/malformed | Read `task.md`; scan `/input` for materials; record the defect; continue with default contract |
| PDF has no text layer | OCR at 300 dpi; mark `ocr: true` and list low-confidence pages; if OCR unavailable, `partial`/`failed` with page list |
| Scanned/blurred page | Keep the crop, flag `ocr_low_confidence`, do not invent missing words |
| Encrypted PDF | Try empty password; if still locked, report exact error and stop that source |
| Formula/table is an image | Render the region to PNG, translate the caption, flag the body as image-only |
| Mixed languages | Translate only source-language spans; preserve already-target-language text and mark it `kept_as_is` |
| Reference list unparseable | Translate/report what is readable; list unparsed entries in `uncertainty`; never invent references |
| Duplicate header/footer | Removed by extraction; listed in `sources.json.removed_running_text` |
| Contract field unknown | `contract_map.json` or `contract_report.json`; status `partial` |
| Time/budget nearly exhausted | Finalize the chunks already written; report `partial` with the remaining pid list |

## Budget plan

The runtime allows 64 model requests and 900 seconds. A practical plan:

1. inspect + extract + candidates: 1–3 tool calls;
2. write glossary: 1 request;
3. translate 12–20 chunks: one request each, largest-first if the paper is long;
4. verify/repair: 1–3 requests;
5. finalize: 1 request.

Keep chunks at 2000–2600 source characters. If the task names a section range, translate that range
first; if the full paper is required, translate in document order and finalize immediately after the
last chunk. Never discard already-written chunks to retry a whole paper.

## Minimal example (synthetic, not a formal case)

`examples/minimal/` contains a three-paragraph synthetic source, a synthetic `case.json` and the
expected result shape. Run:

```bash
python3 "$SKILL_DIR/scripts/selftest.py" --work /app/work/selftest --out /app/work/selftest/out
```

The printed output is a **示例 / illustration**, not a benchmark result, and does not represent any
official case. It proves the plumbing: contract parsing, paragraph IDs, glossary enforcement,
mechanical checks and result assembly.

## Files

| File | Purpose |
|---|---|
| `scripts/inspect_case.py` | Resolve inputs, normalise the output contract |
| `scripts/extract.py` | PDF/Office/TeX/text extraction with page and bbox anchors |
| `scripts/glossary.py` | Candidate ranking, glossary validation and locking checks |
| `scripts/prepare.py` | Scope selection, chunking, context and glossary injection |
| `scripts/check_chunk.py` | Fast per-chunk validation before moving on |
| `scripts/verify.py` | Full mechanical QA and manual-review list |
| `scripts/finalize.py` | Contract-aware `result.json` and bilingual artifacts |
| `scripts/selftest.py` | Synthetic end-to-end smoke test |
| `references/workflow.md` | Detailed operating procedure and data formats |
| `references/quality-rules.md` | Translation and verification rules |
| `references/output-contract.md` | Contract adaptation with examples |
| `references/dependencies.md` | Runtime dependencies and fallbacks |
| `references/errors.md` | Failure modes and recovery |
| `assets/glossary-seed.csv` | General academic English→Chinese seed terms |
| `assets/style-guide.md` | Chinese academic prose and notation style |
