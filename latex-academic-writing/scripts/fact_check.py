#!/usr/bin/env python3
"""Check that numbers and citations in the manuscript trace back to sources.

The fact ledger (facts.json) is the contract between the source materials and
the manuscript.  This script flags numeric literals that are not present in any
ledger value/quote, ledger entries without a source, and citation keys with no
bibliography entry.  It is deliberately conservative: layout numbers are masked
before extraction, and matches are reported as warnings because a number can be
legitimately derived in prose.

Usage:
  python3 scripts/fact_check.py --tex main.tex --facts facts.json \
      --json-out fact_check.json [--strict]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from latex_common import (  # noqa: E402
    expand_inputs, extract_cite_keys, find_root_tex, parse_bibitems,
    parse_bib_keys, read_text, strip_comments, write_json,
)

NUM_RE = re.compile(r"(?<![\w.])[+\-−]?\d+(?:[.,]\d+)?(?:[eE][+\-]?\d+)?(?![\w.])")

# Commands whose arguments are layout/plumbing, not factual prose.
MASK_COMMANDS = {
    "label": 1, "ref": 1, "eqref": 1, "autoref": 1, "pageref": 1,
    "nameref": 1, "cref": 1, "Cref": 1, "vref": 1, "hyperref": 1,
    "cite": 1, "citep": 1, "citet": 1, "citealp": 1, "citealt": 1,
    "parencite": 1, "textcite": 1, "autocite": 1, "footcite": 1,
    "input": 1, "include": 1, "subfile": 1, "includeonly": 1,
    "usepackage": 1, "documentclass": 1, "bibliography": 1,
    "addbibresource": 1, "bibliographystyle": 1, "graphicspath": 1,
    "includegraphics": 1, "setlength": 2, "addtolength": 2,
    "vspace": 1, "hspace": 1, "rule": 2, "fontsize": 2,
    "multicolumn": 3, "multirow": 3, "cmidrule": 1, "cline": 1,
    "captionsetup": 1, "tag": 1, "labelcref": 1, "url": 1, "href": 2,
    "begin": 2, "end": 2, "pagestyle": 1, "thispagestyle": 1,
    "setcounter": 2, "addtocounter": 2, "setboolean": 2,
    "newcolumntype": 2, "definecolor": 3, "color": 1, "textcolor": 2,
    "scalebox": 2, "resizebox": 3, "raisebox": 2, "parbox": 2,
    "linewidth": 1, "textwidth": 0, "columnwidth": 0,
}
OPTIONAL_COMMANDS = {"cite", "citep", "citet", "parencite", "textcite",
                     "autocite", "footcite", "includegraphics", "href",
                     "multirow", "captionsetup", "resizebox"}


def norm_number(text):
    text = str(text).strip()
    text = text.replace("−", "-").replace("–", "-").replace("—", "-")
    text = text.replace(",", "").replace(" ", "")
    text = text.replace("$", "")
    try:
        if re.fullmatch(r"[+\-]?\d+(?:\.\d+)?(?:[eE][+\-]?\d+)?", text):
            value = float(text)
            if value == int(value):
                return str(int(value))
            return ("%.12f" % value).rstrip("0").rstrip(".")
    except (ValueError, OverflowError):
        pass
    return text


def numbers_in(text):
    return [m.group(0) for m in NUM_RE.finditer(text or "")]


def mask_command(text, name, nargs, optional=True):
    pattern = re.compile(r"\\" + re.escape(name) + r"\*?(?![A-Za-z@])")
    out = list(text)
    for m in pattern.finditer(text):
        i = m.end()
        # optional star already consumed by the regex when present
        if optional:
            while True:
                while i < len(text) and text[i] in " \t":
                    i += 1
                if i >= len(text) or text[i] != "[":
                    break
                depth = 0
                while i < len(text):
                    if text[i] == "[":
                        depth += 1
                    elif text[i] == "]":
                        depth -= 1
                        if depth == 0:
                            i += 1
                            break
                    i += 1
        for _ in range(nargs):
            while i < len(text) and text[i] in " \t\n":
                i += 1
            if i >= len(text) or text[i] != "{":
                break
            depth = 0
            start = i
            while i < len(text):
                if text[i] == "{" and (i == 0 or text[i - 1] != "\\"):
                    depth += 1
                elif text[i] == "}" and (i == 0 or text[i - 1] != "\\"):
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
            for j in range(m.start(), min(i, len(out))):
                if out[j] != "\n":
                    out[j] = " "
    return "".join(out)


def mask_layout(text):
    for name, nargs in MASK_COMMANDS.items():
        text = mask_command(text, name, nargs, optional=name in OPTIONAL_COMMANDS)
    # Mask inline URLs and email addresses.
    text = re.sub(r"(?:https?://|ftp://)\S+", lambda m: " " * len(m.group(0)), text)
    text = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b",
                  lambda m: " " * len(m.group(0)), text)
    return text


def load_ledger(path):
    with open(path, "r", encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if isinstance(data, list):
        data = {"facts": data}
    return data


def main():
    parser = argparse.ArgumentParser(description="Check number/citation provenance.")
    parser.add_argument("--tex", action="append", default=[],
                        help="TeX file(s); can be repeated.")
    parser.add_argument("--root", default=None,
                        help="Project directory or root .tex (alternative to --tex).")
    parser.add_argument("--facts", default="facts.json")
    parser.add_argument("--bib", action="append", default=[])
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--strict", action="store_true",
                        help="Exit 1 when unsourced numbers are found.")
    args = parser.parse_args()

    tex_files = list(args.tex)
    if not tex_files and args.root:
        root = find_root_tex(args.root)
        if root:
            tex_files = [root]
    if not tex_files:
        print("ERROR: pass --tex main.tex or --root dir", file=sys.stderr)
        return 2

    try:
        ledger = load_ledger(args.facts)
    except FileNotFoundError:
        report = {
            "schema": "latex-fact-check/v1", "status": "error",
            "summary": {"error": "facts ledger not found: %s" % args.facts},
            "facts": [], "invalid_facts": [], "unsourced": [],
            "missing_citations": [],
        }
        print("ERROR: facts ledger not found: %s" % args.facts, file=sys.stderr)
        if args.json_out:
            write_json(args.json_out, report)
        return 2
    except Exception as exc:  # noqa: BLE001
        print("ERROR: cannot parse facts ledger: %s" % exc, file=sys.stderr)
        return 2

    facts = ledger.get("facts") or []
    allowed = set()
    invalid_facts = []
    sourced_quotes = []
    for idx, fact in enumerate(facts):
        if not isinstance(fact, dict):
            invalid_facts.append({"index": idx, "issue": "not an object"})
            continue
        value = fact.get("value", "")
        quote = (fact.get("source") or {}).get("quote", "") if isinstance(fact.get("source"), dict) else ""
        if value not in (None, ""):
            for num in numbers_in(str(value)):
                allowed.add(norm_number(num))
        for num in numbers_in(quote):
            allowed.add(norm_number(num))
        for num in (fact.get("numbers") or []):
            allowed.add(norm_number(num))
        if str(value) not in ("", "None"):
            sourced_quotes.append(str(value))
        if not fact.get("source") or not isinstance(fact.get("source"), dict):
            invalid_facts.append({"index": idx, "id": fact.get("id"),
                                  "issue": "missing source object",
                                  "claim": fact.get("claim")})
        else:
            src = fact["source"]
            for key in ("file", "locator"):
                if not src.get(key):
                    invalid_facts.append({"index": idx, "id": fact.get("id"),
                                          "issue": "source.%s is empty" % key,
                                          "claim": fact.get("claim")})
    for num in (ledger.get("allowed_numbers") or []):
        allowed.add(norm_number(num))

    # Collect manuscript numbers with origin.
    all_issues = []
    total_numbers = 0
    matched = 0
    for tex_path in tex_files:
        if not os.path.isfile(tex_path):
            all_issues.append({"file": os.path.relpath(os.path.abspath(tex_path)), "line": None,
                               "value": None, "context": "file not found"})
            continue
        base_dir = os.path.dirname(os.path.abspath(tex_path))
        lines, _missing = expand_inputs(tex_path)
        combined = "\n".join(item["text"] for item in lines)
        origins = [(os.path.relpath(item["file"], base_dir).replace("\\", "/")
                    if item["file"] else item["file"], item["line"]) for item in lines]
        analysis = mask_layout(strip_comments(combined))
        for m in NUM_RE.finditer(analysis):
            value = m.group(0)
            norm = norm_number(value)
            total_numbers += 1
            if norm in allowed:
                matched += 1
                continue
            line_idx = combined.count("\n", 0, m.start())
            file, line = origins[line_idx] if line_idx < len(origins) else (tex_path, None)
            lo = max(0, m.start() - 50)
            hi = min(len(combined), m.end() + 50)
            all_issues.append({
                "file": file,
                "line": line,
                "value": value,
                "normalized": norm,
                "context": combined[lo:hi].replace("\n", " ").strip(),
            })

    # Citations: every key in the manuscript must exist in a .bib or ledger.
    bib_keys = set()
    bib_paths = list(args.bib)
    search_dirs = [os.path.dirname(os.path.abspath(p)) for p in tex_files]
    for base in set(search_dirs):
        for root_dir, _dirs, files in os.walk(base):
            for name in files:
                if name.lower().endswith(".bib"):
                    bib_paths.append(os.path.join(root_dir, name))
    for path in sorted(set(bib_paths)):
        if os.path.isfile(path):
            try:
                bib_keys.update(parse_bib_keys(read_text(path)))
            except OSError:
                pass
    for item in (ledger.get("citations") or []):
        if isinstance(item, dict) and item.get("key"):
            bib_keys.add(item["key"])

    missing_citations = []
    for tex_path in tex_files:
        if not os.path.isfile(tex_path):
            continue
        base_dir = os.path.dirname(os.path.abspath(tex_path))
        lines, _ = expand_inputs(tex_path)
        combined = "\n".join(item["text"] for item in lines)
        origins = [(os.path.relpath(item["file"], base_dir).replace("\\", "/")
                    if item["file"] else item["file"], item["line"]) for item in lines]
        # a manual thebibliography counts as a bibliography source
        bib_keys.update(item.strip() for item in parse_bibitems(strip_comments(combined)) if item.strip())
        for cite in extract_cite_keys(strip_comments(combined)):
            if cite["key"] not in bib_keys:
                idx = cite.get("line", 1) - 1
                file, line = origins[idx] if 0 <= idx < len(origins) else (tex_path, None)
                missing_citations.append({"key": cite["key"], "file": file, "line": line})

    unsourced = all_issues
    status = "ok"
    if invalid_facts or missing_citations:
        status = "error"
    elif unsourced:
        status = "warning"
    report = {
        "schema": "latex-fact-check/v1",
        "status": status,
        "ledger": os.path.relpath(os.path.abspath(args.facts)),
        "summary": {
            "facts": len(facts),
            "numbers_in_manuscript": total_numbers,
            "numbers_matched": matched,
            "numbers_unsourced": len(unsourced),
            "invalid_facts": len(invalid_facts),
            "missing_citations": len(missing_citations),
            "bib_keys": len(bib_keys),
        },
        "invalid_facts": invalid_facts,
        "unsourced": unsourced[:200],
        "unsourced_truncated": len(unsourced) > 200,
        "missing_citations": missing_citations,
        "note": ("Unsourced numbers are warnings: layout/section numbers can be "
                 "masked imperfectly. Resolve each one or record it as uncertainty."),
    }

    print("Fact check: %s" % status)
    print("numbers: %d total, %d matched, %d unsourced" %
          (total_numbers, matched, len(unsourced)))
    print("facts: %d, invalid: %d, missing citations: %d" %
          (len(facts), len(invalid_facts), len(missing_citations)))
    for issue in invalid_facts[:20]:
        print("  INVALID FACT #%s %s: %s" %
              (issue.get("index"), issue.get("id") or "", issue.get("issue")))
    for issue in unsourced[:20]:
        print("  UNSOURCED %s:%s  %s  ...%s..." %
              (issue.get("file"), issue.get("line"), issue.get("value"),
               (issue.get("context") or "")[:120]))
    for issue in missing_citations[:20]:
        print("  MISSING CITATION %s at %s:%s" %
              (issue.get("key"), issue.get("file"), issue.get("line")))
    if args.json_out:
        write_json(args.json_out, report)
        print("wrote: %s" % args.json_out)
    if status == "error":
        return 1
    if args.strict and unsourced:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
