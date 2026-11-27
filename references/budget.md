# Runtime budget plan

The evaluator allows **64 model requests, 900 seconds, 16,384 tokens per
response including reasoning**, per case. The scripts are cheap; translation is
the expensive part. This is a practical allocation.

## Request budget

| Phase | Requests | Notes |
|---|---|---|
| inspect + extract | 1–3 tool calls | One call can run several scripts; extraction is local |
| glossary candidates + write glossary | 1 | Translate 20–60 terms in one response |
| translate chunks | 12–24 | One chunk per response; 2,000–2,600 source chars |
| chunk checks | 0 extra if combined | Run `check_chunk.py` in the same tool call as the next write, or skip to final verify |
| full verify + repair | 1–3 | Repair only the flagged pids |
| finalize | 1 | Writes every artifact |

A 15-page two-column paper is roughly 35,000–50,000 source characters. At 2,400
characters per chunk that is 15–21 chunks. This fits comfortably inside 64
requests.

## Wall-clock budget

- Extraction: seconds per PDF page (PyMuPDF); OCR is the slow path, budget
  5–15 seconds per OCR page.
- Translation: dominated by model latency. Keep chunks large enough to amortise
  overhead but below the 16k-token response limit. 2,400 source characters of
  English expands to roughly 1,500–2,000 Chinese characters, well within one
  response.
- Verification/finalize: under a few seconds.

If the clock is short:

1. translate the task-specified section range first;
2. translate abstract, headings, main body, captions and tables before the
   reference list;
3. after every chunk, write the JSONL to disk;
4. at the deadline, run `verify.py` and `finalize.py` immediately, even with
   missing chunks — a `partial` result with a precise missing-pid list scores
   better than an unfinished `success` claim.

## Token discipline

- Do not paste the whole paper into one prompt. `prepare.py` already gives you
  the chunk, the previous context and only the applicable glossary rows.
- Do not ask the model to re-summarise the chunk before translating; the
  translation itself is the output.
- Keep `notes` short. Use `uncertainty` only for real ambiguities.
- Repair by pid, not by re-translating the whole chunk.

## What the platform records

Model, source/case versions, runtime, budgets and native traces are recorded by
the platform. The skill does not invent benchmark scores, token counts or timings.
`run_manifest.json` records only the skill's own counts and the extraction method.
