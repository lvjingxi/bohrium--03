#!/usr/bin/env python3
"""Compile a LaTeX project with a real engine and classify the log.

The script never edits the source.  It writes a JSON report plus the raw log so
the agent can make a minimal fix and rerun.

Usage:
  python3 scripts/build_latex.py --root main.tex --outdir build \
      --json-out build_report.json [--engine auto|xelatex|lualatex|pdflatex|latexmk|tectonic]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from latex_common import (  # noqa: E402
    find_root_tex, first_error_summary, parse_log_errors, read_text, write_json,
)

ENGINE_BINARIES = ("latexmk", "xelatex", "lualatex", "pdflatex", "tectonic",
                   "bibtex", "biber", "kpsewhich")


def which_all():
    found = {}
    for name in ENGINE_BINARIES:
        found[name] = shutil.which(name)
    return found


def engine_version(path, timeout=10):
    if not path:
        return None
    try:
        proc = subprocess.run([path, "--version"], capture_output=True, text=True,
                              timeout=timeout)
        text = (proc.stdout or proc.stderr or "").strip().splitlines()
        return text[0][:160] if text else None
    except Exception:  # noqa: BLE001
        return None


def detect_engine_hint(root):
    try:
        text = read_text(root)
    except OSError:
        return "pdflatex"
    low = text.lower()
    if any(key in low for key in ("fontspec", "xecyk", "xecjk", "ctex", "unicode-math")):
        return "xelatex"
    if any(ord(ch) > 127 for ch in text):
        return "xelatex"
    return "pdflatex"


def choose_engine(requested, available, hint):
    if requested and requested != "auto":
        if not available.get(requested):
            return None, "requested engine '%s' is not installed" % requested
        return requested, None
    if available.get("latexmk"):
        return "latexmk", None
    for name in (hint, "xelatex", "lualatex", "pdflatex"):
        if available.get(name):
            return name, None
    if available.get("tectonic"):
        return "tectonic", None
    return None, "no TeX engine found (latexmk/xelatex/lualatex/pdflatex/tectonic)"


def make_env(root_dir):
    env = os.environ.copy()
    for key in ("TEXINPUTS", "BIBINPUTS", "BSTINPUTS"):
        current = env.get(key, "")
        prefix = root_dir + os.pathsep
        if current:
            env[key] = prefix + current
        else:
            env[key] = prefix
    env.setdefault("max_print_line", "1000")
    env.setdefault("error_line", "254")
    env.setdefault("half_error_line", "238")
    return env


def run_cmd(cmd, cwd, env, timeout):
    started = time.time()
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=timeout, errors="replace")
        return {
            "cmd": cmd,
            "returncode": proc.returncode,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "duration_s": round(time.time() - started, 3),
            "timeout": False,
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "cmd": cmd,
            "returncode": None,
            "stdout": (exc.stdout or "") if isinstance(exc.stdout, str) else "",
            "stderr": (exc.stderr or "") if isinstance(exc.stderr, str) else "",
            "duration_s": round(time.time() - started, 3),
            "timeout": True,
        }
    except FileNotFoundError:
        return {
            "cmd": cmd,
            "returncode": 127,
            "stdout": "",
            "stderr": "executable not found: %s" % cmd[0],
            "duration_s": 0,
            "timeout": False,
        }


def needs_bib(aux_path):
    if not os.path.isfile(aux_path):
        return None
    try:
        aux = read_text(aux_path)
    except OSError:
        return None
    bcf = os.path.splitext(aux_path)[0] + ".bcf"
    if os.path.isfile(bcf) or "\\abx@aux@" in aux:
        return "biber"
    if "\\citation" in aux or "\\bibdata" in aux:
        return "bibtex"
    return None


def read_log(outdir, root):
    base = os.path.splitext(os.path.basename(root))[0]
    candidates = [
        os.path.join(outdir, base + ".log"),
        os.path.join(os.path.dirname(root), base + ".log"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                return path, read_text(path)
            except OSError:
                continue
    return None, ""


def compile_project(root, outdir, requested_engine, max_passes, timeout,
                    shell_escape=False):
    root = os.path.abspath(root)
    root_dir = os.path.dirname(root)
    outdir = os.path.abspath(outdir)
    os.makedirs(outdir, exist_ok=True)
    available = which_all()
    hint = detect_engine_hint(root)
    engine, error = choose_engine(requested_engine, available, hint)
    started = time.time()

    report = {
        "schema": "latex-build/v1",
        "root": root,
        "outdir": outdir,
        "engine_requested": requested_engine,
        "engine_hint": hint,
        "engine": engine,
        "available": {k: v for k, v in available.items() if v},
        "versions": {k: engine_version(v) for k, v in available.items() if v},
        "status": "failed",
        "passes": 0,
        "commands": [],
        "errors": [],
        "warnings": [],
        "first_error": None,
        "root_cause": None,
        "suggested_fix": None,
        "pdf_path": None,
        "log_path": None,
        "console_path": os.path.join(outdir, "console.log"),
        "duration_s": 0,
        "bib_runner": None,
        "shell_escape": bool(shell_escape),
    }

    if engine is None:
        report["status"] = "no_engine"
        report["root_cause"] = error
        report["suggested_fix"] = (
            "Install a TeX distribution (TeX Live/MiKTeX) and ensure latexmk or "
            "xelatex/lualatex/pdflatex is on PATH. The skill can still audit and "
            "deliver editable sources, but it must not claim a compiled PDF."
        )
        report["duration_s"] = round(time.time() - started, 3)
        return report

    env = make_env(root_dir)
    base = os.path.splitext(os.path.basename(root))[0]
    console = []
    pdf_path = os.path.join(outdir, base + ".pdf")

    try:
        if engine == "latexmk":
            mode = {"xelatex": "-xelatex", "lualatex": "-lualatex",
                    "pdflatex": "-pdf"}.get(hint, "-pdf")
            cmd = [available["latexmk"], mode, "-interaction=nonstopmode",
                   "-file-line-error", "-outdir=" + outdir]
            if shell_escape:
                cmd.append("-shell-escape")
            cmd.append(root)
            result = run_cmd(cmd, root_dir, env, timeout)
            report["commands"].append(result)
            report["passes"] = 1
            console.append(render_console(result))
            if result["timeout"]:
                report["status"] = "timeout"
                report["root_cause"] = "latexmk exceeded %ss" % timeout
                report["suggested_fix"] = ("Reduce the document or the slow package, "
                                           "then retry with a larger --timeout.")
                return finish(report, outdir, root, console, started)
            # latexmk can succeed even when the first invocation's return code
            # reflects a recovered rerun; trust the PDF plus the log.
            log_path, log_text = read_log(outdir, root)
            errors, warnings = parse_log_errors(log_text)
            report["errors"] = errors
            report["warnings"] = warnings
            report["log_path"] = log_path
            pdf_ok = os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 0
            if pdf_ok and not errors:
                report["status"] = "success"
                report["pdf_path"] = pdf_path
            else:
                report["status"] = "failed"
                report["pdf_path"] = pdf_path if pdf_ok else None
                set_first(report)
            return finish(report, outdir, root, console, started)

        if engine == "tectonic":
            cmd = [available["tectonic"], "--keep-logs", "-o", outdir, root]
            result = run_cmd(cmd, root_dir, env, timeout)
            report["commands"].append(result)
            report["passes"] = 1
            console.append(render_console(result))
            if result["timeout"]:
                report["status"] = "timeout"
                report["root_cause"] = "tectonic exceeded %ss" % timeout
                return finish(report, outdir, root, console, started)
            log_path, log_text = read_log(outdir, root)
            errors, warnings = parse_log_errors(log_text)
            report["errors"] = errors
            report["warnings"] = warnings
            report["log_path"] = log_path
            pdf_ok = os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 0
            if pdf_ok and result["returncode"] == 0 and not errors:
                report["status"] = "success"
                report["pdf_path"] = pdf_path
            else:
                report["status"] = "failed"
                report["pdf_path"] = pdf_path if pdf_ok else None
                set_first(report)
            return finish(report, outdir, root, console, started)

        # Manual multi-pass with xelatex/lualatex/pdflatex.
        engine_path = available[engine]
        cmd_base = [engine_path, "-interaction=nonstopmode", "-file-line-error",
                    "-output-directory=" + outdir]
        if shell_escape:
            cmd_base.append("-shell-escape")
        cmd_base.append(root)
        ran_bib = False
        current_errors = []
        for pass_no in range(1, max_passes + 1):
            result = run_cmd(cmd_base, root_dir, env, timeout)
            report["commands"].append(result)
            report["passes"] = pass_no
            console.append(render_console(result, prefix="pass %d" % pass_no))
            if result["timeout"]:
                report["status"] = "timeout"
                report["root_cause"] = "%s pass %d exceeded %ss" % (engine, pass_no, timeout)
                report["suggested_fix"] = "Reduce the document or retry with a larger --timeout."
                return finish(report, outdir, root, console, started)
            log_path, log_text = read_log(outdir, root)
            current_errors, warnings = parse_log_errors(log_text)
            report["errors"] = current_errors
            report["warnings"] = warnings
            report["log_path"] = log_path
            if current_errors:
                break
            bib_kind = needs_bib(os.path.join(outdir, base + ".aux"))
            if bib_kind and not ran_bib:
                report["bib_runner"] = bib_kind
                bib_bin = available.get(bib_kind)
                if not bib_bin:
                    report["warnings"].append({
                        "message": "%s is required for the bibliography but is not installed." % bib_kind,
                        "line_no": None,
                    })
                else:
                    bib_cmd = [bib_bin, base]
                    bib_result = run_cmd(bib_cmd, outdir, env, timeout)
                    report["commands"].append(bib_result)
                    console.append(render_console(bib_result, prefix=bib_kind))
                ran_bib = True
                continue
            if pass_no >= 2 and not has_pending_refs(report["warnings"]):
                break

        pdf_ok = os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 0
        if pdf_ok and not current_errors:
            report["status"] = "success"
            report["pdf_path"] = pdf_path
        else:
            report["status"] = "failed"
            report["pdf_path"] = pdf_path if pdf_ok else None
            set_first(report)
        return finish(report, outdir, root, console, started)

    except Exception as exc:  # noqa: BLE001 - a report is better than a crash
        report["status"] = "failed"
        report["root_cause"] = "%s: %s" % (type(exc).__name__, exc)
        report["suggested_fix"] = "Inspect the captured console output and the log path."
        return finish(report, outdir, root, console, started)


def has_pending_refs(warnings):
    for item in warnings:
        msg = (item.get("message") or "").lower()
        if "undefined" in msg or "rerun" in msg:
            return True
    return False


def set_first(report):
    first = first_error_summary(report["errors"])
    report["first_error"] = first
    if first:
        report["root_cause"] = first.get("root_cause")
        report["suggested_fix"] = first.get("suggested_fix")
    else:
        report["root_cause"] = "No PDF was produced, but the log has no classified error."
        report["suggested_fix"] = ("Check the console output for driver/permission errors, "
                                   "then rerun with the same command and a clean --outdir.")


def render_console(result, prefix=""):
    head = "$ %s" % " ".join(result["cmd"])
    if prefix:
        head = "=== %s ===\n%s" % (prefix, head)
    body = (result.get("stdout") or "") + (result.get("stderr") or "")
    if len(body) > 20000:
        body = body[:20000] + "\n... [console truncated] ...\n"
    return "%s\nreturncode=%s timeout=%s duration=%ss\n%s\n" % (
        head, result.get("returncode"), result.get("timeout"),
        result.get("duration_s"), body)


def finish(report, outdir, root, console, started):
    base = os.path.splitext(os.path.basename(root))[0]
    log_path, log_text = read_log(outdir, root)
    if log_text:
        try:
            with open(os.path.join(outdir, "build.log"), "w", encoding="utf-8") as fh:
                fh.write(log_text)
            report["log_path"] = os.path.join(outdir, "build.log")
        except OSError:
            pass
    try:
        with open(os.path.join(outdir, "console.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(console))
    except OSError:
        pass
    report["duration_s"] = round(time.time() - started, 3)
    report["pdf_exists"] = bool(report.get("pdf_path") and os.path.isfile(report["pdf_path"]))
    if report["pdf_path"] and os.path.isfile(report["pdf_path"]):
        report["pdf_bytes"] = os.path.getsize(report["pdf_path"])
    else:
        report["pdf_bytes"] = 0
    report["paths_relative"] = {
        "root": _safe_rel(root),
        "outdir": _safe_rel(outdir),
        "pdf": _safe_rel(report.get("pdf_path")),
        "log": _safe_rel(report.get("log_path")),
    }
    return report


def _safe_rel(path):
    if not path:
        return path
    try:
        return os.path.relpath(path).replace("\\", "/")
    except ValueError:
        return path


def print_human(report):
    print("LaTeX build: %s" % report["status"])
    print("engine: %s (hint: %s)  passes: %s  duration: %ss" %
          (report.get("engine"), report.get("engine_hint"), report.get("passes"),
           report.get("duration_s")))
    if report.get("pdf_path"):
        print("pdf: %s (%s bytes)" % (report["pdf_path"], report.get("pdf_bytes")))
    if report.get("log_path"):
        print("log: %s" % report["log_path"])
    if report.get("root_cause"):
        print("root cause: %s" % report["root_cause"])
    if report.get("suggested_fix"):
        print("fix: %s" % report["suggested_fix"])
    if report.get("first_error"):
        fe = report["first_error"]
        print("first error: [%s] %s:%s  %s" %
              (fe.get("category"), fe.get("file"), fe.get("line"), fe.get("message")))
    for err in report.get("errors", [])[:10]:
        print("  ERROR [%s] %s:%s %s" %
              (err.get("category"), err.get("file"), err.get("line"), err.get("message")))
    if len(report.get("errors", [])) > 10:
        print("  ... %d more errors" % (len(report["errors"]) - 10))
    warnings = report.get("warnings", [])
    if warnings:
        print("warnings: %d (first: %s)" % (len(warnings), warnings[0].get("message", "")[:160]))


def main():
    parser = argparse.ArgumentParser(description="Compile LaTeX and classify errors.")
    parser.add_argument("--root", default=".", help="Root .tex file or project directory.")
    parser.add_argument("--outdir", default="build")
    parser.add_argument("--engine", default="auto",
                        choices=["auto", "latexmk", "xelatex", "lualatex",
                                 "pdflatex", "tectonic"])
    parser.add_argument("--max-passes", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=180, help="Seconds per command.")
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--shell-escape", action="store_true",
                        help="Enable shell escape (only if the case permits it).")
    args = parser.parse_args()

    root = find_root_tex(args.root)
    if not root:
        report = {
            "schema": "latex-build/v1",
            "root": os.path.abspath(args.root),
            "status": "no_engine",
            "root_cause": "No root .tex with \\documentclass found.",
            "suggested_fix": "Pass --root path/to/main.tex.",
            "errors": [], "warnings": [], "commands": [], "passes": 0,
            "pdf_path": None, "log_path": None,
        }
    else:
        report = compile_project(root, args.outdir, args.engine, args.max_passes,
                                 args.timeout, args.shell_escape)

    print_human(report)
    if args.json_out:
        write_json(args.json_out, report)
        print("wrote: %s" % args.json_out)
    if report["status"] == "success":
        return 0
    if report["status"] in ("no_engine", "failed") and not report.get("engine"):
        return 2
    if report["status"] == "timeout":
        return 3
    return 1


if __name__ == "__main__":
    sys.exit(main())
