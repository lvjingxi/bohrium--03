#!/usr/bin/env python3
"""Run the synthetic compile-repair benchmark: baseline vs the skill pipeline.

The benchmark is deliberately small and honest.  It measures one thing the
skill can be held to without the platform's hidden cases: given a project that
does not compile, does the closed loop reach a real PDF with a minimal,
recorded edit?  It is not an official score and never claims to be one.

Usage:
  python3 benchmark/run_benchmark.py [--cases benchmark/cases.json] \
      [--json-out benchmark/RESULTS.json] [--md-out benchmark/RESULTS.md]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time

BENCH_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(BENCH_DIR)
sys.path.insert(0, os.path.join(SKILL_DIR, "scripts"))

from build_latex import compile_project  # noqa: E402
from latex_common import write_json  # noqa: E402
from repair_latex import repair  # noqa: E402


def copy_case(src_dir, dst_dir):
    os.makedirs(dst_dir, exist_ok=True)
    for name in os.listdir(src_dir):
        s = os.path.join(src_dir, name)
        d = os.path.join(dst_dir, name)
        if os.path.isfile(s):
            shutil.copy2(s, d)
        elif os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)


def run_one(case, temp_root):
    case_dir = os.path.join(BENCH_DIR, case["root"]).replace("/", os.sep)
    case_dir = os.path.dirname(case_dir)
    base_dir = os.path.join(temp_root, case["id"], "baseline")
    skill_dir = os.path.join(temp_root, case["id"], "skill")
    copy_case(case_dir, base_dir)
    copy_case(case_dir, skill_dir)
    base_root = os.path.join(base_dir, os.path.basename(case["root"]))
    skill_root = os.path.join(skill_dir, os.path.basename(case["root"]))
    started = time.time()
    baseline = compile_project(base_root, os.path.join(base_dir, "build"),
                               "auto", 3, 120, False)
    skill_build_before = compile_project(skill_root, os.path.join(skill_dir, "build0"),
                                         "auto", 3, 120, False)
    repair_report = repair(skill_root, os.path.join(skill_dir, "build"),
                           "auto", 3, 120, True, skill_dir)
    after = compile_project(skill_root, os.path.join(skill_dir, "build"),
                            "auto", 3, 120, False)
    return {
        "id": case["id"],
        "stress": case.get("stress"),
        "expected_category": case.get("expected_category"),
        "expected_fix": case.get("expected_fix"),
        "baseline": {
            "status": baseline.get("status"),
            "errors": len(baseline.get("errors") or []),
            "first_category": ((baseline.get("errors") or [{}])[0] or {}).get("category"),
            "pdf": bool(baseline.get("pdf_path")),
        },
        "skill_before": {
            "status": skill_build_before.get("status"),
            "errors": len(skill_build_before.get("errors") or []),
        },
        "skill_after": {
            "status": after.get("status"),
            "errors": len(after.get("errors") or []),
            "pdf": bool(after.get("pdf_path")),
            "pdf_bytes": after.get("pdf_bytes"),
        },
        "repair": {
            "fixed": repair_report.get("fixed"),
            "rounds": len(repair_report.get("rounds") or []),
            "changes": repair_report.get("changes") or [],
            "notes": repair_report.get("notes") or [],
        },
        "duration_s": round(time.time() - started, 2),
    }


def main():
    parser = argparse.ArgumentParser(description="Run the compile-repair benchmark.")
    parser.add_argument("--cases", default=os.path.join(BENCH_DIR, "cases.json"))
    parser.add_argument("--json-out", default=os.path.join(BENCH_DIR, "RESULTS.json"))
    parser.add_argument("--md-out", default=os.path.join(BENCH_DIR, "RESULTS.md"))
    args = parser.parse_args()

    with open(args.cases, "r", encoding="utf-8") as fh:
        spec = json.load(fh)
    cases = spec.get("cases") or []
    temp_root = tempfile.mkdtemp(prefix="latex-bench-")
    results = []
    try:
        for case in cases:
            print("case %s ..." % case["id"])
            try:
                results.append(run_one(case, temp_root))
            except Exception as exc:  # noqa: BLE001 - a broken case is a result
                results.append({
                    "id": case.get("id"), "stress": case.get("stress"),
                    "expected_category": case.get("expected_category"),
                    "error": "%s: %s" % (type(exc).__name__, exc),
                    "baseline": {"status": "error", "errors": 0, "pdf": False},
                    "skill_before": {"status": "error", "errors": 0},
                    "skill_after": {"status": "error", "errors": 0, "pdf": False},
                    "repair": {"fixed": False, "rounds": 0, "changes": [], "notes": []},
                    "duration_s": 0,
                })
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)

    engine_available = any(
        r["baseline"]["status"] != "no_engine" or r["skill_after"]["status"] != "no_engine"
        for r in results
    )
    base_ok = sum(1 for r in results if r["baseline"]["status"] == "success")
    skill_ok = sum(1 for r in results if r["skill_after"]["status"] == "success")
    fixed = sum(1 for r in results
                if r["baseline"]["status"] != "success" and r["skill_after"]["status"] == "success")
    auto_changes = sum(len(r["repair"]["changes"]) for r in results)
    report = {
        "schema": "latex-compile-benchmark/v1",
        "note": "Synthetic self-authored cases; not the platform's hidden evaluation and not an official score.",
        "engine_available": engine_available,
        "summary": {
            "cases": len(results), "baseline_success": base_ok,
            "skill_success": skill_ok, "fixed_by_skill": fixed,
            "auto_changes": auto_changes,
        },
        "cases": results,
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    write_json(args.json_out, report)

    lines = [
        "# Compile-repair benchmark (local, synthetic)",
        "",
        "This file is generated by `benchmark/run_benchmark.py`. The cases are",
        "self-authored stress cases, **not** the platform's fixed cases, and the",
        "numbers below are **not** an official score.",
        "",
        "| Case | Baseline | Skill after repair | Rounds | Auto changes |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        lines.append("| %s | %s (%d errors) | %s (%d errors) | %d | %d |" % (
            r["id"], r["baseline"]["status"], r["baseline"]["errors"],
            r["skill_after"]["status"], r["skill_after"]["errors"],
            r["repair"]["rounds"], len(r["repair"]["changes"])))
    lines += [
        "",
        "- Engine available: `%s`" % str(engine_available).lower(),
        "- Baseline compiled: **%d/%d**" % (base_ok, len(results)),
        "- Skill compiled: **%d/%d**" % (skill_ok, len(results)),
        "- Cases fixed by the closed loop: **%d**" % fixed,
        "- Recorded automatic edits: **%d**" % auto_changes,
        "",
        "Every automatic edit is stored with its before/after text and the",
        "log-derived reason in `RESULTS.json`. A case that still fails is listed",
        "as a failure; the benchmark never reports a simulated success.",
        "",
    ]
    with open(args.md_out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines))
    print("baseline %d/%d, skill %d/%d, fixed %d, changes %d" %
          (base_ok, len(results), skill_ok, len(results), fixed, auto_changes))
    print("wrote: %s" % args.json_out)
    print("wrote: %s" % args.md_out)
    if engine_available and skill_ok < len(results):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
