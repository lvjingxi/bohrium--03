# Translation and verification rules

These rules are the operational core of the skill. They are written for a
scientific paper, where a fluent sentence with a changed number is a wrong
sentence.

## 1. Paragraph integrity

- One source record (`pid`) → exactly one target paragraph. Never merge two
  paragraphs to make a smoother target, and never split one source paragraph
  into several target records.
- Translate in source order. A chunk's `context.prev` exists to resolve pronouns
  and connectives, not to be re-translated.
- Headings, captions, table text and stand-alone equations are separate records.
  Translate the prose in them; keep their numbering.
- A paragraph continued across a page or column (`continued: true`, `page_end`
  greater than `page`) is one record. Do not duplicate the page-break fragment.
- If a paragraph is unreadable, keep the record with an empty target and an
  explicit uncertainty item. Do not drop it; coverage checks will show it.

## 2. Terminology

- The glossary is a constraint, not a suggestion. For every `locked=true` row,
  use the `target` string or one of its `|`-separated aliases in every paragraph
  containing the source term.
- Do not change a locked rendering silently. If it is wrong, add a
  `glossary_change_request` to the paragraph's uncertainty and use the closest
  defensible rendering; report it for human review.
- Titles, abstract, figure/table captions and conclusions are checked separately
  because terminology drift often starts there.
- Latin names of organisms, genes, proteins, software, instruments and standard
  abbreviations stay in Latin unless the field has an established Chinese name.
  If both are needed, use the Chinese term and put the Latin form in parentheses
  on first occurrence: `注意力机制（attention mechanism）`.

## 3. Numbers, units and statistics

- Keep Arabic numerals: `12`, `0.5`, `2%`, `p = 0.03`, `n = 48`.
- Keep the unit token and its case: `25 °C`, `10 mM`, `5 μg/mL`, `1.5 T`,
  `100 kPa`, `3 h`, `20 min`.
- Keep ranges and signs: `10–20`, `−0.5` (use the minus sign only if the source
  does), `± 2`, `< 0.05`, `≥ 95%`.
- Do not round, normalise or convert units during translation. If the source says
  `approximately 10%`, the target must retain the approximation.
- A number that refers to a figure/table/equation is also a cross-reference; keep
  its label (`Fig. 3`, `Table 2`, `Eq. (4)`).

## 4. Citations and references

- Keep citation markers verbatim: `[12]`, `[3,5–7]`, `(Smith et al., 2020)`,
  `\cite{smith2020}`, superscript markers.
- Keep reference-list numbering. Do not renumber references.
- If the reference list is unparseable, translate what is readable and list the
  unparsed entries in `uncertainty`; never invent a reference.
- Author names and journal titles stay in their original Latin form.

## 5. Formulas and equations

- Inline math (`$...$`, `\(...\)`), display math and equation numbers are
  preserved byte-for-byte. Translate only the surrounding prose.
- Do not "fix" a formula. If extraction produced a garbled formula, keep the
  garbled token, mark `formula_garbled`, and (when possible) cite the page crop.
- Chemical formulas, gene names, units and variable names are not prose.
- If a formula is an image, translate the caption and record the image-only
  region in `uncertainty` with its page and bbox.

## 6. Negation, limitation and modality

These are meaning-bearing and are checked mechanically:

| Source cue | Typical Chinese |
|---|---|
| not, no, never, none, neither, nor | 不、没有、从未、均无、既不…也不 |
| without, free of, absence of | 不含、无、缺乏 |
| cannot, unable to | 不能、无法 |
| except, excluding | 除…外、排除 |
| only, solely, merely | 仅、只、仅仅 |
| fail, failure | 失败、未能 |
| may, might, could | 可能、或许 |
| suggest, indicate | 提示、表明 |
| approximately, about, around | 约、大约、左右 |
| at least, at most, up to | 至少、至多、不超过 |
| respectively | 分别 |
| under, within | 在…条件下、在…范围内 |

- A dropped negation is a critical error. A dropped hedge changes the strength of
  a claim and is a warning that must be reviewed.
- Be careful with `not only ... but also` (不仅…而且), `no significant difference`
  (无显著差异), `did not differ` (无差异), and `failed to reach significance`
  (未达到显著性). These still contain a negation/limit in Chinese.

## 7. Tables and figures

- Translate captions and table headers; keep row/column labels aligned.
- Preserve table cell order. If table extraction flattened a multi-row header,
  mark `table_structure_uncertain` and give the page/bbox.
- Figure text embedded in an image: translate the caption, record the image-only
  region, and do not invent labels that are not visible in the extracted text.
- Do not renumber figures, tables, schemes or supplementary items.

## 8. Chinese academic style

- Use concise written Chinese, not conversational Chinese. Prefer `本文` / `本研究`
  over `我们` when the source uses impersonal phrasing, but preserve first-person
  plural when the source is explicitly personal.
- Split long English sentences at clear logical boundaries; keep causal,
  concessive and contrastive relations explicit (`因此`, `然而`, `尽管`, `从而`).
- Avoid adding interpretive adjectives (`显著地`, `极大地`) unless the source has a
  corresponding modifier.
- Use Chinese punctuation in Chinese prose. Keep Latin punctuation inside
  formulas, citations, URLs, DOIs and code.
- Do not add translator notes inside the target text. Use the `notes` and
  `uncertainty` fields instead, so the bilingual alignment stays clean.
- For terms with no settled Chinese rendering, keep the Latin term and add a
  short Chinese gloss in `notes`; mark the paragraph for review.

## 9. Uncertainty language

Use specific, actionable uncertainty, not a blanket disclaimer:

- `"ambiguous referent: 'its' could be the gate or the error term"`
- `"OCR low confidence on page 4, line beginning 'the resulting...'"`
- `"formula image on p.5; caption translated, body not transcribed"`
- `"locked term 'gate' rendered as 门控 in source context; glossary says 门"`

Blanket statements such as "translation may be inaccurate" are not useful. Say
which paragraph, which token, and what a human should check.

## 10. Self-check before finalizing

1. `check_chunk.py` reports 0 critical for every chunk.
2. `verify.py` coverage is 100% of the selected scope.
3. Every locked term has consistency 1.0, or the exception is in `uncertainty`.
4. No `untranslated_identical`, `number_missing`, `citation_missing`,
   `formula_changed`, `negation_missing` or `crossref_missing` remains.
5. `result.json` contains `case_id`, `status`, and every `output_contract` field.
6. The status is `partial` if anything above is unresolved; never call a partial
   result `success`.
