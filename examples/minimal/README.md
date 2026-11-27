# Minimal example (synthetic, illustrative only)

This directory is a **made-up interface example**, not a formal case, not a
paper, and not a benchmark result. The names, numbers and translation below were
written to show the input/output shape. They must not be used as an answer to any
official case.

Files:

- `source.txt` — synthetic three-paragraph source.
- `case.json` — synthetic case with a small `output_contract`.
- `example_output.json` — **illustrative** shape of `result.json`; shortened.
- `example_translation.jsonl` — **illustrative** chunk translation.

Run the executable version with:

```bash
python3 ../../scripts/selftest.py --work /app/work/selftest --out /app/work/selftest/out
```

The selftest prints `SYNTHETIC SELFTEST — NOT A FORMAL CASE, NOT A BENCHMARK`.
