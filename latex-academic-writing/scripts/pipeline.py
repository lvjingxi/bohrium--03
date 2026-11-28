#!/usr/bin/env python3
"""One-command runner for the LaTeX skill.

`pre` stages the input, audits the project, compiles it, applies safe repairs,
compiles again and runs the fact check.  `post` copies the editable project and
the real build products into /app/output, builds result.json from the evidence,
and runs the delivery gate.  `all` does both.

The agent still writes the content.  This script only makes the mechanical
steps reproducible, so a run does not depend on remembering eight commands.

Usage:
  python3 scripts/pipeline.py pre  --input /input --work /app/work \
      --case /input/case.json --task /input/task.md
  python3 scripts/pipeline.py post --case /input/case.json --work /app/work \
      --output /app/output
  python3 scripts/pipeline.py all  --input /input --work /app/work \
      --case /input/case.json --task /input/task.md --output /app/output
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(SKILL_DIR, "scripts")
BUILD_JUNK = {".aux", ".log", ".out", ".toc", ".lof", ".lot", ".fls",
              ".fdb_latexmk", ".synctex.gz", ".blg", ".bbl", ".bcf",
              ".run.xml", ".nav", ".snm", ".vrb", ".idx", ".ind", ".ilg",
              ".glo", ".gls", ".glg", ".acn", ".acr", ".alg"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".mypy_cache"}


def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (FileNotFoundError, ValueError, OSError):
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def run(name, args, timeout=600):
    script = os.path.join(SCRIPTS, name)
    if not os.path.isfile(script):
        return {"script": name, "status": "missing", "returncode": None,
                "stdout": "", "stderr": "script not found: %s" % script}
    started = time.time()
    try:
        proc = subprocess.run([sys.executable, script] + [str(a) for a in args],
                              capture_output=True, text=True, timeout=timeout,
                              errors="replace", cwd=os.path.dirname(script))
        out, err, code = proc.stdout or "", proc.stderr or "", proc.returncode
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        err = "timeout after %ss" % timeout
        code = 124
    result = {"script": name, "status": "ok" if code == 0 else "error",
              "returncode": code, "stdout": out[-8000:], "stderr": err[-4000:],
              "duration_s": round(time.time() - started, 3)}
    print("[%s] exit=%s (%.1fs)" % (name, code, result["duration_s"]))
    for line in out.strip().splitlines()[-12:]:
        print("  " + line)
    if code != 0 and err.strip():
        for line in err.strip().splitlines()[-8:]:
            print("  ! " + line)
    return result


def root_tex(work):
    stage = load_json(os.path.join(work, "stage_report.json"), {}) or {}
    rel = stage.get("root_tex")
    if rel:
        path = os.path.join(work, rel)
        if os.path.isfile(path):
            return os.path.abspath(path)
    try:
        sys.path.insert(0, SCRIPTS)
        from latex_common import find_root_tex
        return find_root_tex(os.path.join(work, "tex"))
    except Exception:  # noqa: BLE001
        return None


def stage_pre(args):
    steps = []
    steps.append(run("stage_input.py", [
        "--input", args.input, "--work", args.work,
        "--json-out", os.path.join(args.work, "stage_report.json"),
    ] + (["--force"] if args.force else [])))
    steps.append(run("init_workspace.py", [
        "--case", args.case, "--task", args.task, "--work", args.work,
        "--input", args.input,
    ]))
    root = root_tex(args.work)
    report = {"root_tex": root, "steps": steps, "audit": None,
              "build": None, "repair": None, "fact_check": None}
    if root:
        audit_path = os.path.join(args.work, "audit.json")
        steps.append(run("tex_audit.py", ["--root", root, "--json-out", audit_path]))
        report["audit"] = audit_path
        repair_path = os.path.join(args.work, "repair_report.json")
        steps.append(run("repair_latex.py", [
            "--root", root, "--outdir", os.path.join(args.work, "build"),
            "--workdir", os.path.join(args.work, "tex"),
            "--json-out", repair_path, "--apply",
            "--max-rounds", str(args.max_rounds), "--timeout", str(args.compile_timeout),
        ] + (["--engine", args.engine] if args.engine and args.engine != "auto" else [])))
        report["repair"] = repair_path
        build_path = os.path.join(args.work, "build_report.json")
        steps.append(run("build_latex.py", [
            "--root", root, "--outdir", os.path.join(args.work, "build"),
            "--json-out", build_path, "--timeout", str(args.compile_timeout),
        ] + (["--engine", args.engine] if args.engine and args.engine != "auto" else [])))
        report["build"] = build_path
        fact_path = os.path.join(args.work, "fact_check.json")
        steps.append(run("fact_check.py", [
            "--tex", root, "--facts", os.path.join(args.work, "facts.json"),
            "--json-out", fact_path,
        ]))
        report["fact_check"] = fact_path
    else:
        print("WARNING: no root .tex was staged; compile/audit/fact-check skipped.")
    return report


def _copy_project(src, dst):
    copied = 0
    for base, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and d != "build")
        rel_base = os.path.relpath(base, src)
        target_base = dst if rel_base == "." else os.path.join(dst, rel_base)
        os.makedirs(target_base, exist_ok=True)
        for name in sorted(files):
            ext = os.path.splitext(name)[1].lower()
            if ext in BUILD_JUNK or name.endswith(".synctex.gz"):
                continue
            if name in ("case.json", "task.md") or name.endswith(".example.json"):
                continue
            path = os.path.join(base, name)
            if os.path.islink(path):
                continue
            try:
                shutil.copy2(path, os.path.join(target_base, name))
                copied += 1
            except OSError:
                pass
    return copied


def _copy_if(src, dst):
    if not src or not os.path.isfile(src):
        return False
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    try:
        shutil.copy2(src, dst)
        return True
    except OSError:
        return False


def stage_post(args):
    work = os.path.abspath(args.work)
    output = os.path.abspath(args.output)
    os.makedirs(output, exist_ok=True)
    evidence = os.path.join(output, "evidence")
    os.makedirs(evidence, exist_ok=True)
    tex_dir = os.path.join(work, "tex")
    copied = _copy_project(tex_dir, output) if os.path.isdir(tex_dir) else 0

    build = load_json(os.path.join(work, "build_report.json"), {}) or {}
    root = root_tex(work)
    pdf_rel = None
    if root:
        base = os.path.splitext(os.path.basename(root))[0]
        built_pdf = os.path.join(work, "build", base + ".pdf")
        if os.path.isfile(built_pdf):
            pdf_rel = base + ".pdf"
            _copy_if(built_pdf, os.path.join(output, pdf_rel))
    _copy_if(os.path.join(work, "build", "build.log"), os.path.join(evidence, "build.log"))
    for name, target in (
        ("audit.json", "audit.json"),
        ("build_report.json", "build_report.json"),
        ("repair_report.json", "repair_report.json"),
        ("fact_check.json", "fact_check.json"),
        ("stage_report.json", "stage_report.json"),
        ("facts.json", "facts.json"),
        ("changes.json", "changes.json"),
    ):
        _copy_if(os.path.join(work, name), os.path.join(evidence, target))

    steps = []
    steps.append(run("finalize_result.py", [
        "--case", args.case, "--work", work, "--output", output,
    ] + (["--draft", args.draft] if args.draft else [])))
    steps.append(run("verify_outputs.py", [
        "--case", args.case, "--output", output,
        "--result", os.path.join(output, "result.json"),
        "--json-out", os.path.join(evidence, "verification.json"),
    ] + (["--strict"] if args.strict else [])))

    manifest = {
        "schema": "latex-run-manifest/v1",
        "skill": "latex-academic-writing",
        "skill_dir": SKILL_DIR,
        "case": os.path.abspath(args.case),
        "input": os.path.abspath(args.input),
        "work": work,
        "output": output,
        "root_tex": os.path.relpath(root, work).replace("\\", "/") if root else None,
        "compile_status": build.get("status"),
        "engine": build.get("engine"),
        "pdf": pdf_rel,
        "files_copied": copied,
        "steps": steps,
        "finished_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    write_json(os.path.join(output, "run_manifest.json"), manifest)
    print("post: copied %d source files; pdf=%s; compile=%s" %
          (copied, pdf_rel, build.get("status")))
    return manifest


def main():
    parser = argparse.ArgumentParser(description="Run the LaTeX skill pipeline.")
    parser.add_argument("stage", choices=["pre", "post", "all"])
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--task", default="/input/task.md")
    parser.add_argument("--draft", default=None)
    parser.add_argument("--engine", default="auto")
    parser.add_argument("--max-rounds", type=int, default=3)
    parser.add_argument("--compile-timeout", type=int, default=180)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.output, exist_ok=True)
    started = time.time()
    failures = []
    if args.stage in ("pre", "all"):
        pre = stage_pre(args)
        failures += [s["script"] for s in pre["steps"] if s.get("returncode") not in (0, None)]
    if args.stage in ("post", "all"):
        post = stage_post(args)
        failures += [s["script"] for s in post["steps"] if s.get("returncode") not in (0, None)]
    print("pipeline %s finished in %.1fs" % (args.stage, time.time() - started))
    if failures:
        print("failing steps: %s" % ", ".join(sorted(set(failures))), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
