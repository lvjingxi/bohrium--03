# Detailed workflow and data formats

This is the long form of `SKILL.md`. Read it when the case is unusual, when a
check fails, or when you need to adapt the output contract.

## Stage 0 — inspect

```bash
python3 scripts/inspect_case.py \
  --case /input/case.json --task /input/task.md --work /app/work
```

`case_brief.json` contains:

```json
{
  "case_id": "...",
  "task_text": "...",
  "materials": [{"path": "...", "kind": "pdf", "bytes": 123, "sha256": "..."}],
  "contract": {"shape": "object", "fields": [{"name": "translation", "type": "array", "required": true}]},
  "direction": {"source": "en", "target": "zh", "confidence": "explicit"},
  "scope_hints": {"pages": [], "sections": ["Abstract", "Introduction"]},
  "warnings": []
}
```

Read `task.md` yourself as well. The brief is a machine summary, not a substitute
for the task statement.

## Stage 1 — extract

```bash
python3 scripts/extract.py --input /input/paper.pdf --work /app/work --source-id S1 --ocr auto
```

`paragraphs.jsonl` record:

```json
{
  "pid": "S1-p003-b004",
  "source_id": "S1",
  "ordinal": 7,
  "page": 3,
  "page_end": 3,
  "bbox": [72.0, 210.5, 523.1, 388.9],
  "kind": "body",
  "section": "3 Method",
  "text": "...",
  "char_count": 812,
  "char_start": 5210,
  "char_end": 6022,
  "font": {"size": 9.5, "bold": false, "italic": false},
  "continued": false,
  "extraction": "pymupdf",
  "ocr": false,
  "spans": [{"page": 3, "bbox": [72.0, 210.5, 523.1, 388.9], "char_count": 812}]
}
```

Kinds: `title`, `heading`, `body`, `caption`, `table`, `equation`, `reference`,
`front_matter`, `meta`, `empty`, `header`, `footer`.

`sources.json` records page count, extraction method, image regions, removed
running text, OCR pages and unreadable pages. Use it when writing
`result.uncertainty`.

## Stage 2 — scope

Default scope: all title/heading/body/caption/table/equation records, excluding
references, headers/footers and empty records. A task that names sections or
pages is respected via `/app/work/scope.json`:

```json
{
  "mode": "sections",
  "sections": ["Abstract", "Introduction", "2 Method"],
  "include_references": false,
  "max_paragraphs": null,
  "notes": "Task asks for the abstract and methods only"
}
```

Modes: `full`, `sections`, `pages`, `pids`. Page ranges are `[start, end]` or
`[[s1,e1],[s2,e2]]`.

If the task says "全文" and explicitly includes references, set
`include_references: true`. Otherwise the reference list is preserved in
`paragraphs.jsonl` but excluded from translation; the scope summary records the
exclusion.

## Stage 3 — glossary

```bash
python3 scripts/glossary.py candidates --paragraphs /app/work/paragraphs.jsonl \
  --out /app/work/glossary_candidates.json --top 80
python3 scripts/glossary.py template --candidates /app/work/glossary_candidates.json \
  --out /app/work/glossary.csv --lock-min-count 3
```

Then edit `glossary.csv`. Required header:

```csv
source,target,aliases,category,locked,notes
```

- `aliases`: `|`-separated acceptable renderings.
- `locked`: `true` means every occurrence is checked.
- `category`: `term`, `acronym`, `metric`, `method`, `unit`, `name`.
- `notes`: short rationale or source of the rendering.

Lock 20–60 terms, not every candidate. A wrong lock is worse than no lock.

Optionally merge the bundled seed list:

```bash
python3 scripts/glossary.py merge-seed --glossary /app/work/glossary.csv \
  --out /app/work/glossary_merged.csv
```

The user glossary wins over the seed for duplicate sources.

## Stage 4 — chunk and translate

```bash
python3 scripts/prepare.py --paragraphs /app/work/paragraphs.jsonl \
  --glossary /app/work/glossary.csv --work /app/work \
  --max-chars 2400 --max-paragraphs 20
```

Each `/app/work/chunks/chunk-NNN.json` has:

- `pids`, `paragraphs` (source text, page, kind, section);
- `context.prev` / `context.next` (source only);
- `glossary` (only terms occurring in the chunk, locked first);
- `output_file` (`translations/chunk-NNN.jsonl`).

Write one JSON object per line:

```json
{"pid":"S1-p003-b004","target":"……","notes":"its = the gate","terms":["门控","误差"],"uncertainty":[]}
```

## Stage 5 — check and repair

```bash
python3 scripts/check_chunk.py --chunk /app/work/chunks/chunk-001.json \
  --translation /app/work/translations/chunk-001.jsonl \
  --paragraphs /app/work/paragraphs.jsonl --glossary /app/work/glossary.csv
```

The exit code is 2 when the chunk needs repair. Fix by pid and re-run. Then:

```bash
python3 scripts/verify.py --paragraphs /app/work/paragraphs.jsonl \
  --translations /app/work/translations --glossary /app/work/glossary.csv \
  --work /app/work
```

`verification.json` contains coverage, per-paragraph flags, terminology
consistency, coverage by kind/section, source problems and `manual_review`.

## Stage 6 — finalize

```bash
python3 scripts/finalize.py --case /input/case.json --brief /app/work/case_brief.json \
  --paragraphs /app/work/paragraphs.jsonl --translations /app/work/translations \
  --glossary /app/work/glossary.csv --verification /app/work/verification.json \
  --out /app/output
```

Outputs:

| File | Content |
|---|---|
| `result.json` | case_id, status, contract fields, canonical details |
| `bilingual.md` | sectioned bilingual document with pid/page/bbox anchors |
| `translation.jsonl` | pid → source/target/terms/notes/uncertainty |
| `glossary.csv` | executed glossary with locked flags |
| `evidence.jsonl` | page/bbox/quote/char offsets |
| `verification_report.json` | full mechanical QA |
| `contract_report.json` | contract field resolution |
| `run_manifest.json` | extraction methods, counts, status, version |

## Data ownership

`/app/work` is scratch; `/app/output` is the deliverable. The skill never writes
to `/input` and never modifies the source PDF.
