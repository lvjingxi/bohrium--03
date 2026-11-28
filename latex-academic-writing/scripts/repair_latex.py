#!/usr/bin/env python3
"""Compile, classify, apply a minimal safe fix, and compile again.

This is the closed loop the skill is built around.  It never "makes the error
go away" by deleting the user's content.  Every automatic edit is recorded with
before/after text, the log line that motivated it, and the round in which it was
applied.  Fixes that cannot be applied safely are reported for the agent or a
human to finish.

Usage:
  python3 scripts/repair_latex.py --root /app/work/tex/main.tex \
      --outdir /app/work/build --json-out /app/work/repair_report.json --apply

  # dry run: show the fixes that would be applied
  python3 scripts/repair_latex.py --root main.tex --outdir build

Exit codes: 0 = compiled after at most --max-rounds; 1 = still failing;
2 = no engine / no root; 3 = timeout.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_latex import compile_project  # noqa: E402
from latex_common import (  # noqa: E402
    command_args, find_root_tex, parse_log_errors, read_text, strip_comments,
    write_json,
)

# command -> package that defines it.  Only unambiguous mappings are listed.
COMMAND_PACKAGES = {
    "toprule": "booktabs", "midrule": "booktabs", "bottomrule": "booktabs",
    "cmidrule": "booktabs", "addlinespace": "booktabs",
    "multirow": "multirow", "makecell": "makecell", "thead": "makecell",
    "rowcolor": "colortbl", "cellcolor": "colortbl", "columncolor": "colortbl",
    "diagbox": "diagbox",
    "SI": "siunitx", "si": "siunitx", "qty": "siunitx", "num": "siunitx",
    "unit": "siunitx", "sisetup": "siunitx",
    "textcolor": "xcolor", "color": "xcolor", "definecolor": "xcolor",
    "includegraphics": "graphicx", "graphicspath": "graphicx",
    "href": "hyperref", "url": "hyperref", "hypersetup": "hyperref",
    "cref": "cleveref", "Cref": "cleveref", "crefname": "cleveref",
    "bm": "bm", "mathbb": "amssymb", "mathcal": "amssymb",
    "FloatBarrier": "placeins", "text": "amsmath", "eqref": "amsmath",
    "begin": None, "item": None,
    "tikz": "tikz", "draw": "tikz", "node": "tikz",
    "lstlisting": "listings", "lstinputlisting": "listings",
    "algorithm": "algorithm", "algpseudocode": "algorithmicx",
    "printbibliography": "biblatex", "addbibresource": "biblatex",
}
PACKAGE_OPTIONS = {
    "xcolor": "[table]",
    "hyperref": "[hidelinks]",
}

TABULAR_ENVS = ("tabular", "tabularx", "tabulary", "longtable", "array")
RULE_COMMANDS = ("toprule", "midrule", "bottomrule", "hline", "cline",
                 "addlinespace", "cmidrule")


def _unescaped_split(text, sep):
    """Split on sep when it is not escaped by a backslash."""
    out, buf = [], []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            buf.append(text[i:i + 2])
            i += 2
            continue
        if ch == sep:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    out.append("".join(buf))
    return out


def _skip_group(spec, start):
    """Return the index just past the balanced {...} starting at start."""
    if start >= len(spec) or spec[start] != "{":
        return start
    depth, j = 0, start
    while j < len(spec):
        if spec[j] == "{":
            depth += 1
        elif spec[j] == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return len(spec)


def _count_colspec(spec):
    """Count columns in a tabular column specification."""
    count = 0
    i = 0
    while i < len(spec):
        ch = spec[i]
        if ch.isspace():
            i += 1
        elif ch in "lcrXCRL":
            count += 1
            i += 1
        elif ch in "pmb" and i + 1 < len(spec) and spec[i + 1] == "{":
            count += 1
            i = _skip_group(spec, i + 1)
        elif ch in ">@!" and i + 1 < len(spec) and spec[i + 1] == "{":
            # >{...} / @{...} / !{...} modify the next column, not a column.
            i = _skip_group(spec, i + 1)
        elif ch == "*" and i + 1 < len(spec) and spec[i + 1] == "{":
            inner_start = _skip_group(spec, i + 1)
            repeat_m = re.match(r"\s*(\d+)\s*$", spec[i + 2:inner_start - 1])
            repeat = int(repeat_m.group(1)) if repeat_m else 1
            if inner_start < len(spec) and spec[inner_start] == "{":
                inner_end = _skip_group(spec, inner_start)
                count += _count_colspec(spec[inner_start + 1:inner_end - 1]) * repeat
                i = inner_end
            else:
                count += repeat
                i = inner_start
        else:
            i += 1
    return count


def _find_env_body(text, env):
    """Yield (start, end, body_start, body_end) for each env occurrence."""
    pattern = re.compile(r"\\begin\s*\{" + re.escape(env) + r"\}(?:\s*\{[^{}]*\})?")
    for m in pattern.finditer(text):
        end_m = re.search(r"\\end\s*\{" + re.escape(env) + r"\}", text[m.end():])
        if not end_m:
            continue
        end = m.end() + end_m.start()
        yield m.start(), m.end() + end_m.end(), m.end(), end


def fix_table_alignment(text, path):
    """Extend a tabular column spec when a row has more cells than columns."""
    changes = []
    for env in TABULAR_ENVS:
        for start, end, body_start, body_end in list(_find_env_body(text, env)):
            header = text[start:body_start]
            spec_m = re.search(r"\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}\s*$", header)
            if not spec_m:
                continue
            spec = spec_m.group(1)
            declared = _count_colspec(spec)
            if declared <= 0:
                continue
            body = text[body_start:body_end]
            max_cells = 0
            for raw in body.splitlines():
                row = raw.strip()
                if not row or row.startswith("%"):
                    continue
                if any(re.match(r"\\" + cmd + r"\b", row) for cmd in RULE_COMMANDS):
                    continue
                row = re.sub(r"\\\\.*$", "", row)  # drop the row terminator
                if "&" not in row:
                    continue
                cells = len(_unescaped_split(row, "&"))
                # \multicolumn{n} spans n columns, so it contributes less.
                span = 0
                for mc in re.finditer(r"\\multicolumn\s*\{(\d+)\}", row):
                    span += max(0, int(mc.group(1)) - 1)
                max_cells = max(max_cells, cells - span)
            if max_cells > declared:
                extra = max_cells - declared
                new_spec = spec + " c" * extra
                abs_start = start + spec_m.start(1)
                abs_end = start + spec_m.end(1)
                old = text[abs_start:abs_end]
                text = text[:abs_start] + new_spec + text[abs_end:]
                changes.append({
                    "file": path, "locator": "%s column spec" % env,
                    "before": old, "after": new_spec,
                    "reason": ("a row has %d cells but the spec declares %d; "
                               "extend the spec instead of dropping content"
                               % (max_cells, declared)),
                    "source_id": None, "auto": True,
                })
    return text, changes


def fix_missing_package(log_text, path, workdir):
    """Copy a .cls/.sty found in the materials next to the root, if present."""
    changes = []
    missing = set(re.findall(r"File [`'\"]([^'\"]+?\.(?:cls|sty))' not found", log_text))
    for name in missing:
        basename = os.path.basename(name)
        found = None
        for base, dirs, files in os.walk(workdir):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            if basename in files:
                found = os.path.join(base, basename)
                break
        if not found:
            continue
        target = os.path.join(os.path.dirname(path), basename)
        if os.path.abspath(found) == os.path.abspath(target):
            continue
        try:
            shutil.copy2(found, target)
        except OSError:
            continue
        changes.append({
            "file": os.path.basename(target), "locator": "project root",
            "before": "File %r not found" % basename,
            "after": "copied %s next to the root" % basename,
            "reason": "the class/style file was present in the materials but "
                      "not on the TeX search path",
            "source_id": None, "auto": True,
        })
    return changes


def _loaded_packages(text):
    loaded = set()
    for m in re.finditer(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}", text):
        for name in m.group(1).split(","):
            loaded.add(name.strip())
    for m in re.finditer(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}", text):
        loaded.add(m.group(1).strip())
    return loaded


def _insert_package(text, package):
    line = "\\usepackage%s{%s}" % (PACKAGE_OPTIONS.get(package, ""), package)
    doc = re.search(r"\\begin\s*\{document\}", text)
    limit = doc.start() if doc else len(text)
    uses = list(re.finditer(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{[^}]+\}", text[:limit]))
    if uses:
        pos = uses[-1].end()
        return text[:pos] + "\n" + line + text[pos:]
    dc = re.search(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{[^}]+\}", text)
    if dc:
        return text[:dc.end()] + "\n" + line + text[dc.end():]
    return line + "\n" + text


def fix_undefined_command(text, path, log_text):
    """Add the package that defines the first undefined command, when known."""
    changes = []
    m = re.search(r"Undefined control sequence", log_text)
    if not m:
        return text, changes
    # The log prints the offending command on the following line, prefixed by l.N.
    window = log_text[m.end():m.end() + 400]
    cmd_m = re.search(r"\\([A-Za-z@]+)", window)
    if not cmd_m:
        return text, changes
    cmd = cmd_m.group(1)
    package = COMMAND_PACKAGES.get(cmd)
    if not package:
        return text, changes
    loaded = _loaded_packages(text)
    if package in loaded:
        return text, changes
    new_text = _insert_package(text, package)
    changes.append({
        "file": path, "locator": "preamble",
        "before": "\\%s used without \\usepackage{%s}" % (cmd, package),
        "after": "added \\usepackage%s{%s}" % (PACKAGE_OPTIONS.get(package, ""), package),
        "reason": "the log reports 'Undefined control sequence' at \\%s, which "
                  "package %s defines" % (cmd, package),
        "source_id": None, "auto": True,
    })
    return new_text, changes


def fix_duplicate_packages(text, path):
    """Comment out a repeated \\usepackage of the same package."""
    changes = []
    seen = set()
    out = []
    for line in text.splitlines(keepends=True):
        m = re.match(r"^(\s*)\\usepackage\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}", line)
        if m:
            names = [n.strip() for n in m.group(2).split(",")]
            duplicate = [n for n in names if n in seen]
            if duplicate and len(duplicate) == len(names):
                out.append("% " + line)
                changes.append({
                    "file": path, "locator": "preamble",
                    "before": line.rstrip("\n"),
                    "after": "% " + line.rstrip("\n"),
                    "reason": "package %s is already loaded; a second load can "
                              "cause an option clash" % ", ".join(duplicate),
                    "source_id": None, "auto": True,
                })
                continue
            seen.update(names)
        out.append(line)
    return "".join(out), changes


def fix_missing_graphics(text, path, workdir):
    """Rewrite an includegraphics path when the basename exists elsewhere."""
    changes = []
    for args, start, end in list(command_args(text, "includegraphics", max_args=1)):
        target = args[0].strip()
        if not target or target.startswith("http"):
            continue
        if os.path.isfile(os.path.join(os.path.dirname(path), target)):
            continue
        basename = os.path.basename(target)
        found = None
        for base, dirs, files in os.walk(workdir):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            if basename in files:
                found = os.path.join(base, basename)
                break
        if not found:
            continue
        rel = os.path.relpath(found, os.path.dirname(path)).replace("\\", "/")
        old = text[start:end]
        new = old.replace(target, rel, 1)
        text = text[:start] + new + text[end:]
        changes.append({
            "file": path, "locator": "\\includegraphics{%s}" % target,
            "before": old, "after": new,
            "reason": "the image exists in the materials at a different "
                      "relative path; point to the real file",
            "source_id": None, "auto": True,
        })
    return text, changes


def _slim_build(build):
    """Keep the diagnosis, drop full command stdout from the saved report."""
    if not isinstance(build, dict):
        return build
    slim = dict(build)
    slim.pop("commands", None)
    slim.pop("available", None)
    slim.pop("versions", None)
    return slim


def _choose_fix(report, log_text, workdir):
    """Return (category, callable) for the first error that has a safe fix."""
    if not report.get("errors"):
        return None, None
    cats = [e.get("category") for e in report["errors"]]
    if "table_alignment" in cats:
        return "table_alignment", None
    if "undefined_command" in cats:
        return "undefined_command", None
    if "package_conflict" in cats:
        return "package_conflict", None
    if "missing_package_or_class" in cats:
        return "missing_package_or_class", None
    if "missing_file" in cats:
        return "missing_file", None
    return None, None


def repair(root, outdir, engine, max_rounds, timeout, apply, workdir):
    root = os.path.abspath(root)
    outdir = os.path.abspath(outdir)
    workdir = os.path.abspath(workdir)
    report = {
        "schema": "latex-repair/v1",
        "root": root,
        "outdir": outdir,
        "apply": bool(apply),
        "engine": engine,
        "rounds": [],
        "changes": [],
        "fixed": False,
        "remaining_category": None,
        "notes": [],
    }
    engine_now = engine
    for round_no in range(1, max_rounds + 1):
        build = compile_project(root, outdir, engine_now, 3, timeout, False)
        entry = {
            "round": round_no,
            "engine": engine_now,
            "status": build.get("status"),
            "errors": len(build.get("errors") or []),
            "first_error": build.get("root_cause"),
            "category": ((build.get("errors") or [{}])[0] or {}).get("category"),
            "applied": [],
        }
        report["rounds"].append(entry)
        if build.get("status") == "success":
            report["fixed"] = True
            report["final_build"] = _slim_build(build)
            break
        if build.get("status") in ("no_engine", "timeout"):
            report["remaining_category"] = build.get("status")
            report["final_build"] = _slim_build(build)
            break
        category = entry["category"]
        log_text = ""
        # Prefer the real .log body; build_report only carries classified rows.
        log_path = build.get("log_path")
        if log_path and os.path.isfile(log_path):
            try:
                log_text = read_text(log_path)
            except OSError:
                log_text = ""
        changes = []
        if category == "table_alignment":
            text = read_text(root)
            new_text, changes = fix_table_alignment(text, root)
        elif category == "undefined_command":
            text = read_text(root)
            new_text, changes = fix_undefined_command(text, root, log_text)
        elif category == "package_conflict":
            text = read_text(root)
            new_text, changes = fix_duplicate_packages(text, root)
        elif category == "missing_package_or_class":
            text = read_text(root)
            changes = fix_missing_package(log_text, root, workdir)
            new_text = text
        elif category == "missing_file":
            text = read_text(root)
            new_text, changes = fix_missing_graphics(text, root, workdir)
        elif category == "font_or_encoding":
            # Engine selection is the safe fix; build_latex already prefers
            # XeLaTeX for non-ASCII sources, so only switch when forced.
            if engine_now != "xelatex" and shutil.which("xelatex"):
                engine_now = "xelatex"
                changes = [{
                    "file": root, "locator": "engine",
                    "before": str(engine), "after": "xelatex",
                    "reason": "the log reports a font/encoding failure; "
                              "XeLaTeX handles the character set",
                    "source_id": None, "auto": True,
                }]
                new_text = read_text(root)
            else:
                new_text, changes = read_text(root), []
        else:
            report["notes"].append(
                "No safe automatic fix for category %r; the agent must inspect "
                "the log and fix it manually." % category)
            report["remaining_category"] = category
            report["final_build"] = _slim_build(build)
            break
        if not changes:
            report["notes"].append(
                "Category %r was diagnosed but no automatic edit was safe; "
                "inspect the reported file:line." % category)
            report["remaining_category"] = category
            report["final_build"] = _slim_build(build)
            break
        for change in changes:
            change["round"] = round_no
        entry["applied"] = changes
        report["changes"].extend(changes)
        if not apply:
            report["notes"].append("dry run: %d fix(es) proposed, not written." % len(changes))
            report["final_build"] = _slim_build(build)
            break
        if new_text != text:
            with open(root, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(new_text)
    else:
        report["notes"].append("stopped after %d rounds" % max_rounds)
    return report


def main():
    parser = argparse.ArgumentParser(description="Compile-fix-recompile loop.")
    parser.add_argument("--root", default=".", help="Root .tex file or project directory.")
    parser.add_argument("--outdir", default="build")
    parser.add_argument("--workdir", default=None,
                        help="Search root for missing .cls/.sty/images (default: root's parent).")
    parser.add_argument("--engine", default="auto",
                        choices=["auto", "latexmk", "xelatex", "lualatex",
                                 "pdflatex", "tectonic"])
    parser.add_argument("--max-rounds", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--apply", action="store_true",
                        help="Write the fixes. Without it the loop only diagnoses.")
    args = parser.parse_args()

    root = find_root_tex(args.root)
    if not root:
        print("repair: no root .tex with \\documentclass", file=sys.stderr)
        return 2
    workdir = args.workdir or os.path.dirname(os.path.abspath(root))
    report = repair(root, args.outdir, args.engine, args.max_rounds,
                    args.timeout, args.apply, workdir)
    if args.json_out:
        write_json(args.json_out, report)
        print("wrote: %s" % args.json_out)
    print("repair: %s" % ("fixed" if report["fixed"] else "not fixed"))
    for r in report["rounds"]:
        print("  round %d: status=%s errors=%s category=%s applied=%d" %
              (r["round"], r["status"], r["errors"], r["category"], len(r["applied"])))
    for note in report["notes"]:
        print("  note: %s" % note)
    if not report["fixed"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
