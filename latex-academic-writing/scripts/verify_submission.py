#!/usr/bin/env python3
"""Pre-flight check for the Skill package itself.

Checks the platform's resource limits and the hygiene rules that are easy to
break while developing: forbidden runtime artefacts, non-UTF-8 files, symlinks,
absolute personal paths, credentials, invalid frontmatter and broken JSON/Python.

Usage:
  python3 scripts/verify_submission.py [--root DIR] [--json-out report.json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

BANNED_EXT = {
    ".log", ".xml", ".jsonl", ".pyc", ".pyo", ".aux", ".out", ".toc",
    ".lof", ".lot", ".fls", ".fdb_latexmk", ".synctex.gz", ".blg", ".bbl",
    ".bcf", ".run.xml", ".nav", ".snm", ".vrb", ".idx", ".ind", ".ilg",
    ".glo", ".gls", ".glg", ".acn", ".acr", ".alg", ".dvi", ".xdv",
}
BANNED_DIRS = {"__pycache__", ".git", ".svn", ".hg", ".mypy_cache",
               ".pytest_cache", ".ipynb_checkpoints", "node_modules"}
SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|secret|password|token|authorization)\s*[:=]\s*"
    r"['\"]?[A-Za-z0-9_\-\.]{16,}")
ABS_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/](?:Users|Documents|Desktop)[\\/][^\\/\s]+|"
    r"/home/[A-Za-z0-9_.-]+/|/Users/[A-Za-z0-9_.-]+/)")
FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def read_text(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    return raw.decode("utf-8")


def parse_frontmatter(text):
    m = FRONTMATTER_RE.match(text)
    if not m:
        return None, "no YAML frontmatter delimited by ---"
    block = m.group(1)
    fields = {}
    for line in block.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip().strip("'\"")
    return fields, None


def main():
    parser = argparse.ArgumentParser(description="Check the Skill package before submission.")
    parser.add_argument("--root", default=None,
                        help="Skill root (default: parent of this script's directory).")
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--max-files", type=int, default=50)
    parser.add_argument("--max-file-bytes", type=int, default=500 * 1024)
    parser.add_argument("--max-total-bytes", type=int, default=2 * 1024 * 1024)
    args = parser.parse_args()

    root = os.path.abspath(args.root or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    errors, warnings, files = [], [], []
    total = 0

    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in BANNED_DIRS)
        for name in sorted(names):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace("\\", "/")
            if os.path.islink(path):
                errors.append("symlink is not allowed: %s" % rel)
                continue
            if any(rel.startswith(d + "/") for d in BANNED_DIRS):
                errors.append("forbidden directory: %s" % rel)
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext in BANNED_EXT or name.endswith(".synctex.gz"):
                errors.append("forbidden file type: %s" % rel)
                continue
            size = os.path.getsize(path)
            total += size
            if size > args.max_file_bytes:
                errors.append("file exceeds %d bytes: %s (%d)" %
                              (args.max_file_bytes, rel, size))
            try:
                text = read_text(path)
            except UnicodeDecodeError:
                errors.append("not valid UTF-8 text: %s" % rel)
                continue
            files.append({"path": rel, "bytes": size})
            if SECRET_RE.search(text):
                errors.append("credential-like string in %s" % rel)
            if ABS_PATH_RE.search(text):
                warnings.append("absolute personal path in %s" % rel)
            if ext == ".py":
                try:
                    compile(text, path, "exec")
                except SyntaxError as exc:
                    errors.append("Python syntax error in %s: %s" % (rel, exc))
            if ext == ".json":
                try:
                    json.loads(text)
                except ValueError as exc:
                    errors.append("invalid JSON in %s: %s" % (rel, exc))

    if len(files) > args.max_files:
        errors.append("file count %d exceeds %d" % (len(files), args.max_files))
    if total > args.max_total_bytes:
        errors.append("total size %d exceeds %d bytes" % (total, args.max_total_bytes))

    skill = os.path.join(root, "SKILL.md")
    if not os.path.isfile(skill):
        errors.append("SKILL.md is missing at the package root")
    else:
        try:
            text = read_text(skill)
        except UnicodeDecodeError:
            text = ""
        fields, fm_error = parse_frontmatter(text)
        if fm_error:
            errors.append("SKILL.md frontmatter: %s" % fm_error)
        else:
            name = fields.get("name", "")
            desc = fields.get("description", "")
            if not re.match(r"^[a-z0-9][a-z0-9-]{0,63}$", name):
                errors.append("SKILL.md name must be lowercase letters/digits/hyphens (got %r)" % name)
            if len(desc) < 40:
                errors.append("SKILL.md description is too short to trigger reliably")
            if len(desc) > 1024:
                warnings.append("SKILL.md description is longer than 1024 characters")

    required = ("scripts/pipeline.py", "scripts/stage_input.py",
                "scripts/build_latex.py", "scripts/repair_latex.py",
                "scripts/finalize_result.py", "scripts/verify_outputs.py")
    for rel in required:
        if not os.path.isfile(os.path.join(root, rel)):
            errors.append("required resource missing: %s" % rel)

    github = os.path.join(root, "GITHUB_URL.txt")
    if os.path.isfile(github):
        try:
            first = read_text(github).splitlines()[0].strip()
            if not re.match(r"^https://(www\.)?github\.com/", first):
                errors.append("GITHUB_URL.txt first line is not a GitHub https URL")
        except (UnicodeDecodeError, IndexError):
            errors.append("GITHUB_URL.txt is empty or unreadable")
    else:
        warnings.append("GITHUB_URL.txt is absent; the public-link bonus cannot be awarded")

    report = {
        "schema": "latex-skill-submission-check/v1",
        "root": root,
        "status": "error" if errors else ("warning" if warnings else "ok"),
        "summary": {"files": len(files), "bytes": total,
                    "max_files": args.max_files,
                    "max_file_bytes": args.max_file_bytes,
                    "max_total_bytes": args.max_total_bytes,
                    "errors": len(errors), "warnings": len(warnings)},
        "errors": errors, "warnings": warnings, "files": files,
    }
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("wrote: %s" % args.json_out)
    print("submission check: %s" % report["status"])
    print("files: %d, total: %d bytes" % (len(files), total))
    for item in errors:
        print("  ERROR: %s" % item)
    for item in warnings:
        print("  WARN:  %s" % item)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
