# Local validation record (development evidence, not an official score)

This file records what was actually run while developing the skill. It is
**not** a formal case result, benchmark score, or claim about the platform
evaluation. No official cases were available in the authoring environment.

## Environment

| Item | Value |
|---|---|
| Date | 2026-11-27 |
| OS | Windows 11 (Git Bash) |
| Python | 3.9.13 (standard library only) |
| Node | v26.13.1 |
| TeX engine | **none installed** (`latexmk`, `pdflatex`, `xelatex`, `lualatex`, `tectonic` all absent) |
| Network | not required by the skill |

Because no TeX distribution was present, the real-compile success path could
not be exercised locally. The `no_engine` path, static analysis, provenance
checks, result building and output gate were exercised instead. `build_latex.py`
was additionally unit-tested with simulated engine output (see below); that
simulation is not a substitute for a real TeX build.

## Commands and actual outcomes

```bash
cd submission
python -m py_compile scripts/*.py
# -> PY_COMPILE_OK

python scripts/init_workspace.py \
  --case examples/minimal/case.json --task examples/minimal/commands.md \
  --input examples/minimal --work _test/work
# -> case_id EXAMPLE-minimal-001; task_types revision; 4 contract fields; 6 input files

python scripts/tex_audit.py --root _test/work/tex/main.tex --json-out _test/work/audit.json
# -> LaTeX audit: ok (errors=0 warnings=0 info=0)

python scripts/build_latex.py --root _test/work/tex/main.tex \
  --outdir _test/work/build --json-out _test/work/build_report.json
# -> LaTeX build: no_engine; exit code 2
#    root cause: no TeX engine found (latexmk/xelatex/lualatex/pdflatex/tectonic)
#    No PDF was produced and none was claimed.

python scripts/fact_check.py --tex _test/work/tex/main.tex \
  --facts _test/work/facts.json --json-out _test/work/fact_check.json
# -> Fact check: ok; 9 numbers total, 9 matched, 0 unsourced;
#    5 facts, 0 invalid, 0 missing citations

python scripts/make_result.py --case examples/minimal/case.json \
  --draft _test/work/result_draft.json --out _test/output/result.json
# -> contract fields 4, missing 0

python scripts/verify_outputs.py --case examples/minimal/case.json \
  --output _test/output --result _test/output/result.json
# -> Output verification: warning (errors=0, warnings=1)
#    warning: no successful compile record; deliverable is source-only
#    This is the honest result when no TeX engine exists.
```

## Negative-path tests

| Test | Expected | Actual |
|---|---|---|
| Broken document with undefined `\ref`, missing citation, table column mismatch, `\left` without `\right`, `TODO` | audit errors/warnings | 3 errors + 2 warnings reported |
| Unclosed `itemize` before `\end{document}` | one env_unclosed error, not a false `document` error | one `itemize` error |
| Unbalanced `{` | brace_unbalanced error | reported |
| `\cite[see][p.3]{key}` with no bib entry | missing citation, no spurious `2020` number | missing citation only |
| Manual `\bibitem` | citation resolved | resolved |
| Missing contract field set to `null` | verify error on success | error reported |
| Success + real `%PDF-` header + log | verify ok | ok (simulated PDF for gate test only) |
| `\multicolumn{2}`, `\includegraphics[width=0.8]`, `2cm`, `12pt` | layout numbers masked | only factual numbers checked |

The simulated build test monkeypatched the subprocess layer to feed a clean log
and a minimal `%PDF-` file; it validates parsing/control flow only. It does not
claim that a TeX engine ran.

## Not validated locally

- A real `latexmk`/`xelatex`/`lualatex` invocation and a real PDF.
- Template-specific `.cls`/`.sty` resolution across TeX Live/MiKTeX versions.
- CJK font availability and `ctex`/`fontspec` behavior.
- The platform's official DeepSeek Harness and the three fixed cases.

These are intentionally left to the evaluation environment; the skill handles
their absence honestly (`no_engine`, `partial`, explicit limitations) rather
than fabricating output.
