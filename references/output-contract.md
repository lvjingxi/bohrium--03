# Output contract adaptation

The evaluator's `case.json` is authoritative. It may describe the required
`result.json` in several ways. `inspect_case.py` normalises all of them into
`/app/work/case_brief.json.contract`, and `finalize.py` resolves each field by
name or alias.

## What the normaliser understands

1. A list of field names:

```json
{"output_contract": ["case_id", "status", "translation", "glossary", "evidence"]}
```

2. A field → type/description object:

```json
{"output_contract": {
  "case_id": "string",
  "status": "string",
  "translation": "array",
  "glossary": "array",
  "evidence": "array",
  "uncertainty": "array",
  "bilingual_markdown": {"type": "file", "path": "bilingual.md"}
}}
```

3. JSON-Schema-like:

```json
{"output_contract": {
  "type": "object",
  "required": ["case_id", "status", "translation"],
  "properties": {
    "case_id": {"type": "string"},
    "status": {"type": "string", "enum": ["success", "partial", "failed"]},
    "translation": {"type": "array", "items": {"type": "object"}}
  }
}}
```

4. A nested contract:

```json
{"output_contract": {
  "fields": {"case_id": "string", "translation": "array"},
  "artifacts": ["bilingual.md", "glossary.csv"]
}}
```

5. A file-oriented contract:

```json
{"output_contract": {
  "result.json": {"case_id": "string", "translation": "array"},
  "bilingual.md": "file"
}}
```

## How fields are resolved

The canonical result contains rich fields:

```text
case_id, status, status_reason, language, task, source,
translation (source_language, target_language, paragraphs, full_text, coverage, files),
glossary, evidence, verification, uncertainty, summary, method, artifacts, run
```

Field names are normalised (case, punctuation and separators ignored) and matched
against aliases. Examples:

| Contract field | Resolves to |
|---|---|
| `case_id`, `caseId`, `案例编号` | `case_id` |
| `status`, `state`, `状态` | `status` |
| `translation`, `bilingual`, `paragraphs`, `译文` | `translation.paragraphs` |
| `full_text`, `translation_text` | `translation.full_text` |
| `glossary`, `terms`, `terminology`, `术语表` | `glossary` |
| `evidence`, `sources`, `locations`, `证据` | `evidence` |
| `uncertainty`, `limitations`, `不确定性` | `uncertainty` |
| `verification`, `checks`, `quality_report`, `核验` | `verification` |
| `summary`, `abstract`, `摘要` | `summary` / `summary.abstract` |
| `method`, `approach` | `method` |
| `language`, `direction` | `language` |
| `artifacts`, `files`, `outputs` | `artifacts` |
| `coverage` | `translation.coverage` |

If the contract declares a type, `finalize.py` coerces:

- `string`: paragraphs become the full target text; objects become JSON or their
  `full_text`/`paragraphs` field.
- `array`: a single object becomes a one-element array; a dict with
  `paragraphs`/`items`/`terms` returns that list.
- `object`: a list becomes `{"value": [...]}`.
- `file`: the field is materialised as a file and the path is returned.
- A field name ending in `.md`, `.json`, `.csv`, `.jsonl` or `.txt` is also
  treated as a file path.

## Manual mapping

If a field name is task-specific, write `/app/work/contract_map.json`:

```json
{
  "required_field": "translation.paragraphs",
  "another_field": "glossary",
  "evidence_table": "evidence",
  "report_path": "@artifact:bilingual.md",
  "fixed_label": {"paper_id": "P-001", "language": "zh"}
}
```

- A dotted string is a canonical path.
- `@artifact:<relative path>` points at a file already produced under
  `/app/output` (for example `@artifact:bilingual.md`).
- Any other value is used literally.

## Unmapped fields

`finalize.py` writes `/app/output/contract_report.json` with every contract
field, whether it was resolved, and where it came from. If a required field
cannot be resolved:

- it is **not** filled with invented content;
- `status` is downgraded to `partial` (or stays `failed`);
- the field is added to `result.uncertainty` as `contract_unmapped`;
- the field name is listed in `contract_report.unmapped_required`.

This is deliberate. A missing contract field is a visible partial result, not a
fabricated success.

## Minimum shape when the contract is absent

When no contract is present, `finalize.py` still writes:

```json
{
  "case_id": "...",
  "status": "success|partial|failed",
  "status_reason": "...",
  "language": {"source": "en", "target": "zh"},
  "translation": {"paragraphs": [...], "coverage": {...}},
  "glossary": [...],
  "evidence": [...],
  "verification": {...},
  "uncertainty": [...],
  "artifacts": [...],
  "run": {...}
}
```

This is a superset of the usual requirements and is safe to submit.
