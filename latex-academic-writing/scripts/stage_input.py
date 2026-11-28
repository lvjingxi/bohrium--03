#!/usr/bin/env python3
"""Stage the case input into a writable LaTeX workspace.

The evaluator mounts the real materials under ``/input`` and the agent must not
edit them in place.  This script copies the input tree into ``WORK/tex`` (the
editable project), extracts any archives into ``WORK/sources``, records hashes
and finds the root ``.tex`` that contains ``\\documentclass``.

Usage:
  python3 scripts/stage_input.py --input /input --work /app/work \
      [--json-out /app/work/stage_report.json] [--force]

Design rules:
  * never modify or delete anything under --input;
  * skip obvious caches and VCS metadata;
  * preserve relative paths, so \\includegraphics and \\input keep working;
  * if there is no .tex at all, say so instead of inventing a document.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tarfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from latex_common import find_root_tex, read_text, sha256_file, write_json  # noqa: E402

SKIP_DIRS = {".git", ".svn", ".hg", "node_modules", "__pycache__", ".mypy_cache",
             ".pytest_cache", ".ipynb_checkpoints"}
TEXT_EXTS = {".tex", ".bib", ".cls", ".sty", ".bst", ".cfg", ".def", ".clo",
             ".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".tsv", ".r",
             ".py", ".m", ".jl", ".sh", ".bst"}
ARCHIVE_EXTS = {".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2"}


def _archive_ext(name):
    low = name.lower()
    for ext in sorted(ARCHIVE_EXTS, key=len, reverse=True):
        if low.endswith(ext):
            return ext
    return None


def _copy_tree(src, dst):
    copied, skipped = [], []
    for base, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        rel_base = os.path.relpath(base, src)
        target_base = dst if rel_base == "." else os.path.join(dst, rel_base)
        os.makedirs(target_base, exist_ok=True)
        for name in sorted(files):
            if name in (".DS_Store", "Thumbs.db"):
                skipped.append(os.path.join(rel_base, name))
                continue
            s = os.path.join(base, name)
            d = os.path.join(target_base, name)
            try:
                shutil.copy2(s, d)
                copied.append(os.path.relpath(d, dst).replace("\\", "/"))
            except OSError as exc:
                skipped.append("%s (%s)" % (os.path.relpath(s, src), exc))
    return copied, skipped


def _extract_archives(root):
    """Extract archives that arrived as materials, never overwriting files."""
    extracted = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in list(files):
            ext = _archive_ext(name)
            if not ext:
                continue
            path = os.path.join(base, name)
            outdir = path + ".extracted"
            if os.path.isdir(outdir):
                continue
            try:
                os.makedirs(outdir, exist_ok=True)
                if ext == ".zip":
                    with zipfile.ZipFile(path) as zf:
                        for member in zf.infolist():
                            target = os.path.abspath(os.path.join(outdir, member.filename))
                            if not os.path.commonpath([target, os.path.abspath(outdir)]) == os.path.abspath(outdir):
                                continue
                            zf.extract(member, outdir)
                else:
                    with tarfile.open(path, "r:*") as tf:
                        members = []
                        for member in tf.getmembers():
                            target = os.path.abspath(os.path.join(outdir, member.name))
                            if os.path.commonpath([target, os.path.abspath(outdir)]) != os.path.abspath(outdir):
                                continue
                            if member.issym() or member.islnk():
                                continue
                            members.append(member)
                        tf.extractall(outdir, members=members)
                extracted.append({"archive": os.path.relpath(path, root).replace("\\", "/"),
                                  "out": os.path.relpath(outdir, root).replace("\\", "/")})
            except (OSError, zipfile.BadZipFile, tarfile.TarError) as exc:
                extracted.append({"archive": os.path.relpath(path, root).replace("\\", "/"),
                                  "error": "%s: %s" % (type(exc).__name__, exc)})
    return extracted


def main():
    parser = argparse.ArgumentParser(description="Copy /input into a writable LaTeX workspace.")
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    src = os.path.abspath(args.input)
    work = os.path.abspath(args.work)
    tex_dir = os.path.join(work, "tex")
    sources_dir = os.path.join(work, "sources")
    os.makedirs(tex_dir, exist_ok=True)
    os.makedirs(sources_dir, exist_ok=True)

    report = {
        "schema": "latex-stage/v1",
        "input": src,
        "work": work,
        "tex_dir": tex_dir,
        "status": "ok",
        "copied": [],
        "skipped": [],
        "archives": [],
        "root_tex": None,
        "input_inventory": [],
        "warnings": [],
    }

    if not os.path.isdir(src):
        report["status"] = "missing_input"
        report["warnings"].append("input directory does not exist: %s" % src)
    else:
        if args.force and os.path.isdir(tex_dir):
            for name in os.listdir(tex_dir):
                path = os.path.join(tex_dir, name)
                if os.path.isdir(path):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
        copied, skipped = _copy_tree(src, tex_dir)
        report["copied"] = copied
        report["skipped"] = skipped
        # Copy archives separately so the editable tree stays source-only.
        for name in sorted(os.listdir(src)):
            path = os.path.join(src, name)
            if os.path.isfile(path) and _archive_ext(name):
                try:
                    shutil.copy2(path, os.path.join(sources_dir, name))
                except OSError:
                    pass
        report["archives"] = _extract_archives(sources_dir)
        # If an archive carries a complete project, expose it in the editable
        # tree as well.  Copying (not moving) keeps the original bytes intact.
        for idx, item in enumerate(report["archives"]):
            rel_out = item.get("out")
            if not rel_out:
                continue
            extracted = os.path.join(sources_dir, rel_out)
            if not os.path.isdir(extracted):
                continue
            target = os.path.join(tex_dir, "archive_%02d" % (idx + 1))
            copied_archive, _ = _copy_tree(extracted, target)
            item["staged_to"] = os.path.relpath(target, work).replace("\\", "/")
            item["staged_files"] = len(copied_archive)
        # Inventory the staged sources (not the copied working tree).
        for base, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in sorted(files):
                path = os.path.join(base, name)
                rel = os.path.relpath(path, src).replace("\\", "/")
                try:
                    size = os.path.getsize(path)
                    digest = sha256_file(path) if size <= 16 * 1024 * 1024 else None
                except OSError:
                    size, digest = None, None
                report["input_inventory"].append({
                    "path": rel, "bytes": size, "sha256": digest,
                    "text": os.path.splitext(name)[1].lower() in TEXT_EXTS,
                })
        root = find_root_tex(tex_dir)
        if root:
            report["root_tex"] = os.path.relpath(root, work).replace("\\", "/")
        else:
            report["status"] = "no_root_tex"
            report["warnings"].append(
                "No .tex with \\documentclass found under the input. "
                "Write a new root document in work/tex/ or report the missing material.")

    out = args.json_out or os.path.join(work, "stage_report.json")
    write_json(out, report)
    print("stage: %s" % report["status"])
    print("input: %s" % src)
    print("editable project: %s" % tex_dir)
    print("root .tex: %s" % (report["root_tex"] or "none"))
    print("files staged: %d, skipped: %d, archives: %d" %
          (len(report["copied"]), len(report["skipped"]), len(report["archives"])))
    for warning in report["warnings"]:
        print("WARNING: %s" % warning, file=sys.stderr)
    print("wrote: %s" % out)
    return 0 if report["status"] in ("ok", "no_root_tex") else 2


if __name__ == "__main__":
    sys.exit(main())
