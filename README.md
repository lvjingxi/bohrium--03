# weekly-skill — evidence-anchored scientific literature translation

`weekly-skill` is a reusable Agent Skill for translating scientific papers into
reviewable bilingual deliverables. It is designed for the failure modes that
ordinary translations hide: terminology drift, dropped paragraphs across pages
or columns, changed numbers and units, lost citation markers, mangled formulas,
and flipped negation.

## What it produces

For each case, the skill writes `/app/output/result.json` plus:

| Artifact | Purpose |
|---|---|
| `bilingual.md` | Sectioned bilingual document with paragraph IDs, page anchors and bboxes |
| `translation.jsonl` | One record per source paragraph: pid, source, target, terms, notes, uncertainty |
| `glossary.csv` | The glossary actually enforced, with locked flags |
| `evidence.jsonl` | Page/bbox/quote/character offsets for every translated paragraph |
| `verification_report.json` | Coverage, numeric/citation/formula/negation checks, manual-review list |
| `contract_report.json` | How every `output_contract` field was resolved |
| `run_manifest.json` | Extraction methods, counts, status, skill version |

`result.json` carries `case_id`, `status`, every contract field, the paragraph
alignment, glossary, evidence, verification and uncertainty. A partial run says
what is missing; it never silently claims success.

## Quick start

```bash
export SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output

python3 "$SKILL_DIR/scripts/inspect_case.py" --case /input/case.json --task /input/task.md --work /app/work
python3 "$SKILL_DIR/scripts/extract.py" --input /input/paper.pdf --work /app/work --source-id S1
python3 "$SKILL_DIR/scripts/glossary.py" candidates --paragraphs /app/work/paragraphs.jsonl --out /app/work/glossary_candidates.json
# edit /app/work/glossary.csv
python3 "$SKILL_DIR/scripts/prepare.py" --paragraphs /app/work/paragraphs.jsonl --glossary /app/work/glossary.csv --work /app/work
# translate each /app/work/chunks/chunk-NNN.json -> /app/work/translations/chunk-NNN.jsonl
python3 "$SKILL_DIR/scripts/verify.py" --paragraphs /app/work/paragraphs.jsonl --translations /app/work/translations --glossary /app/work/glossary.csv --work /app/work
python3 "$SKILL_DIR/scripts/finalize.py" --case /input/case.json --brief /app/work/case_brief.json --paragraphs /app/work/paragraphs.jsonl --translations /app/work/translations --glossary /app/work/glossary.csv --verification /app/work/verification.json --out /app/output
```

Full commands and data formats are in `SKILL.md` and `references/workflow.md`.

## Input contract

- `/input/case.json` — case id, material paths, and `output_contract`.
- `/input/task.md` — the actual task. Read it; do not infer the scope from a label.
- Material files — PDF, DOCX, PPTX, TeX, Markdown, HTML or text.

The skill resolves the contract automatically. If a field is task-specific, map
it in `/app/work/contract_map.json`; see `references/output-contract.md`.

## Dependencies

Python 3.8+. PDF extraction uses the first available of PyMuPDF, pdfplumber,
pypdf, or `pdftotext`; OCR uses pytesseract/`tesseract` only for image-only pages.
DOCX/PPTX need `python-docx`/`python-pptx`. The skill never installs packages or
calls a network service at runtime. Details: `references/dependencies.md`.

## Design choices

- **Stable paragraph IDs** (`S1-p003-b004`) tie every target to a page, bbox and
  character range. A translation without a source anchor is not accepted.
- **Glossary locking is executable, not prose.** `glossary.py check` computes
  every source occurrence and reports missing target renderings per paragraph.
- **Chunks carry context.** Each chunk includes the previous and next source
  paragraphs and only the glossary rows that occur in it, so a long paper does
  not lose pronouns or terminology between requests.
- **Mechanical QA is explicit.** Numbers, units, citations, formulas,
  cross-references, negation, hedges, coverage and terminology are checked
  independently of the model's self-report.
- **Honest partials.** Missing pages, OCR, unreadable formulas and unmapped
  contract fields lower the status and appear in `uncertainty`.

## Limitations

- The checks are mechanical. They catch token-level loss, not every semantic
  error. A human should review the items in `verification_report.json`.
- Formula/table images are preserved as page crops; the skill does not invent
  their contents.
- OCR quality depends on the pinned image's OCR engine and the scan quality.
- The bundled `assets/glossary-seed.csv` is general academic vocabulary, not a
  domain ontology. The case's own glossary always wins.
- The skill does not produce a score or claim a benchmark result. Official cases,
  comparisons and scores are supplied by the platform.

## Minimal example

`examples/minimal/` contains a synthetic three-paragraph source, a synthetic
`case.json`, and an illustrative output shape. It is explicitly labelled as an
example and is not a formal case answer. Run `scripts/selftest.py` for the
executable version.

## Maintenance

- Glossary: edit `assets/glossary-seed.csv` or a case-level `glossary.csv`; the
  format is `source,target,aliases,category,locked,notes`.
- Add a domain: add a small seed CSV and a style note; no code change is needed.
- Checks: `scripts/checks.py` is the single place for token patterns. Add a
  pattern and a unit test case in `selftest.py`.
- Version: `SKILL_VERSION` in `scripts/finalize.py` and the frontmatter here.
