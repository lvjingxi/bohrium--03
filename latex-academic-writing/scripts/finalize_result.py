#!/usr/bin/env python3
"""Build a complete, evidence-backed result.json from the work directory.

The agent supplies content (the .tex, facts.json, changes.json and an optional
draft); this script supplies the mechanical truth: real file hashes, the actual
compile status, the audit and fact-check summaries, the contract fields, and an
honest status.  It never upgrades a failed compile to success.

Usage:
  python3 scripts/finalize_result.py --case /input/case.json \
      --work /app/work --output /app/output [--draft ...] [--status auto]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from latex_common import (  # noqa: E402
    contract_expected_paths, extract_cite_keys, find_root_tex, is_file_contract,
    parse_bib_keys, parse_bibitems, read_text, sha256_file, write_json,
)

STATUS_ENUM = ("success", "partial", "failed", "stuck")
STATUS_RANK = {"failed": 0, "stuck": 0, "partial": 1, "success": 2}
SOURCE_EXTS = (".tex", ".bib", ".md", ".txt", ".csv", ".tsv", ".json", ".yaml",
               ".yml", ".py", ".sty", ".cls", ".bst", ".cfg", ".def", ".clo")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".svg", ".eps", ".webp")
TYPE_BY_EXT = {
    ".tex": "latex_source", ".bib": "bib", ".bst": "bib", ".cls": "template",
    ".sty": "template", ".pdf": "pdf", ".csv": "data", ".json": "structured",
    ".md": "notes", ".txt": "notes", ".png": "figure", ".jpg": "figure",
    ".jpeg": "figure", ".svg": "figure", ".eps": "figure", ".py": "script",
}


def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (FileNotFoundError, ValueError, OSError):
        return default


def flatten_contract(value, prefix=""):
    fields = []
    if isinstance(value, dict):
        for key, val in value.items():
            path = "%s.%s" % (prefix, key) if prefix else str(key)
            if isinstance(val, (dict, list)) and val:
                sub = flatten_contract(val, path)
                fields.extend(sub if sub else [path])
            else:
                fields.append(path)
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            path = "%s[%d]" % (prefix, idx) if prefix else "[%d]" % idx
            if isinstance(item, (dict, list)):
                fields.extend(flatten_contract(item, path))
            elif isinstance(item, str):
                fields.append(item)
    elif isinstance(value, str):
        fields.append(value)
    return fields


def find_contract(case):
    for key in ("output_contract", "outputs", "output", "deliverables",
                "expected_outputs", "result_contract", "submission_contract"):
        if isinstance(case, dict) and key in case and case[key] not in (None, "", [], {}):
            return key, case[key]
    for parent in ("task", "requirements", "spec", "evaluation"):
        sub = case.get(parent) if isinstance(case, dict) else None
        if isinstance(sub, dict):
            for key in ("output_contract", "outputs", "deliverables"):
                if key in sub and sub[key] not in (None, "", [], {}):
                    return "%s.%s" % (parent, key), sub[key]
    return None, None


def leaf_name(field):
    return re.split(r"\.|\[", field)[-1].strip("[]") or field


def contract_value_for(field, desc, ctx):
    """Infer a value for a contract field from actual artifacts."""
    leaf = leaf_name(field).lower()
    desc_low = (desc or "").lower() if isinstance(desc, str) else ""
    if leaf in ("case_id", "caseid", "id"):
        return ctx["case_id"]
    if "citation_keys" in leaf or leaf in ("citations_used", "cited_keys", "keys"):
        return [c["key"] for c in ctx["citations"]]
    if "citation" in leaf or "reference" in leaf or "bibliograph" in leaf:
        return ctx["citations"]
    if "change" in leaf or "diff" in leaf or "revision_log" in leaf:
        return ctx["changes"]
    if "fact" in leaf or "evidence" in leaf or "provenance" in leaf or "source_map" in leaf:
        return ctx["facts"]
    if "uncertain" in leaf or "ambigu" in leaf:
        return ctx["uncertainties"]
    if "limitation" in leaf:
        return ctx["limitations"]
    if leaf in ("status", "outcome"):
        return ctx["status"]
    if leaf in ("summary", "overview", "short_summary", "notes", "note", "remarks"):
        return ctx["summary"]
    if "pdf" in leaf:
        return ctx["pdf"]
    if "bib" in leaf:
        return ctx["bib"]
    if "tex" in leaf or "manuscript" in leaf or "source" in leaf or "document" in leaf:
        return ctx["tex"]
    if "deliverable" in leaf or "artifact" in leaf or "files" in leaf or "output" in leaf:
        return ctx["deliverables"]
    if desc_low.startswith("list of") or desc_low.startswith("array of"):
        if "path" in desc_low:
            return ctx["paths"]
        return []
    if desc_low.startswith("path to") or desc_low.startswith("the path"):
        if "pdf" in desc_low:
            return ctx["pdf"]
        if "bib" in desc_low:
            return ctx["bib"]
        return ctx["tex"]
    return None


def set_path(obj, field, value):
    """Set a dotted/bracketed field, creating intermediate dicts."""
    parts = re.split(r"\.(?![^\[]*\])", field)
    cur = obj
    for idx, part in enumerate(parts):
        m = re.match(r"^([^\[\]]+)(?:\[(\d+)\])?$", part.strip())
        if not m:
            return False
        key, pos = m.group(1), m.group(2)
        last = idx == len(parts) - 1
        if last and pos is None:
            cur[key] = value
            return True
        if pos is not None:
            n = int(pos)
            if not isinstance(cur.get(key), list):
                cur[key] = []
            while len(cur[key]) <= n:
                cur[key].append(None)
            if last:
                cur[key][n] = value
                return True
            if not isinstance(cur[key][n], dict):
                cur[key][n] = {}
            cur = cur[key][n]
        else:
            if not isinstance(cur.get(key), dict):
                cur[key] = {}
            cur = cur[key]
    return False


def scan_output(output, work):
    """Return deliverable records and convenient relative paths."""
    files = []
    if os.path.isdir(output):
        for base, dirs, names in os.walk(output):
            dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__"))
            for name in sorted(names):
                path = os.path.join(base, name)
                if os.path.islink(path):
                    continue
                rel = os.path.relpath(path, output).replace("\\", "/")
                if rel == "result.json" or rel.startswith("evidence/"):
                    continue
                ext = os.path.splitext(name)[1].lower()
                try:
                    size = os.path.getsize(path)
                except OSError:
                    size = 0
                item = {
                    "path": rel, "type": TYPE_BY_EXT.get(ext, "other"),
                    "editable": ext in SOURCE_EXTS,
                    "description": {
                        "latex_source": "Editable LaTeX source",
                        "bib": "Bibliography source",
                        "pdf": "Compiled PDF" if ext == ".pdf" else "Bibliography style",
                        "template": "Template class/style file",
                        "figure": "Figure asset",
                        "data": "Data table",
                        "structured": "Structured evidence or report",
                        "script": "Helper script",
                        "notes": "Notes or documentation",
                    }.get(TYPE_BY_EXT.get(ext, "other"), "Deliverable"),
                    "bytes": size,
                }
                if size and size <= 32 * 1024 * 1024:
                    try:
                        item["sha256"] = sha256_file(path)
                    except OSError:
                        pass
                if ext == ".pdf":
                    item["compiled"] = True
                files.append(item)
    # Prefer a root document with \documentclass, then main.tex, then shortest.
    tex_files = [f for f in files if f["path"].lower().endswith(".tex")]
    root = None
    for item in tex_files:
        try:
            if re.search(r"\\documentclass\b", read_text(os.path.join(output, item["path"]))):
                root = item["path"]
                if os.path.basename(root).lower() in ("main.tex", "paper.tex", "ms.tex", "thesis.tex"):
                    break
        except OSError:
            continue
    if not root and tex_files:
        root = tex_files[0]["path"]
    pdfs = [f for f in files if f["path"].lower().endswith(".pdf")]
    pdf = pdfs[0]["path"] if pdfs else None
    bibs = [f for f in files if f["path"].lower().endswith(".bib")]
    bib = bibs[0]["path"] if bibs else None
    return files, root, pdf, bib


def normalize_changes(items):
    out = []
    seen = set()
    for item in items or []:
        if not isinstance(item, dict):
            continue
        before = item.get("before")
        after = item.get("after")
        reason = item.get("reason") or item.get("why")
        loc = item.get("location") or item.get("locator") or item.get("line")
        if not reason:
            continue
        sig = (before, after, reason, loc)
        if sig in seen:
            continue
        seen.add(sig)
        out.append({
            "file": item.get("file") or item.get("path"),
            "location": loc, "locator": loc,
            "before": before, "after": after, "reason": reason,
            "source_id": item.get("source_id"),
        })
    return out


def main():
    parser = argparse.ArgumentParser(description="Build an evidence-backed result.json.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--draft", default=None)
    parser.add_argument("--status", default="auto", choices=("auto",) + STATUS_ENUM)
    parser.add_argument("--summary", default=None)
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args()

    case = load_json(args.case, {}) or {}
    work = os.path.abspath(args.work)
    output = os.path.abspath(args.output)
    draft_path = args.draft or os.path.join(work, "result_draft.json")
    draft = load_json(draft_path, {}) or {}
    facts_doc = load_json(os.path.join(work, "facts.json"), {}) or {}
    changes_doc = load_json(os.path.join(work, "changes.json"), {}) or {}
    audit = load_json(os.path.join(output, "evidence", "audit.json")) or \
        load_json(os.path.join(work, "audit.json"), {}) or {}
    build = load_json(os.path.join(output, "evidence", "build_report.json")) or \
        load_json(os.path.join(work, "build_report.json"), {}) or {}
    repair = load_json(os.path.join(output, "evidence", "repair_report.json")) or \
        load_json(os.path.join(work, "repair_report.json"), {}) or {}
    fact_check = load_json(os.path.join(output, "evidence", "fact_check.json")) or \
        load_json(os.path.join(work, "fact_check.json"), {}) or {}

    case_id = case.get("case_id") or case.get("caseId") or case.get("id") or \
        draft.get("case_id") or "unknown"
    files, root_tex, pdf, bib = scan_output(output, work)
    if not root_tex:
        staged = find_root_tex(os.path.join(work, "tex"))
        if staged:
            root_tex = os.path.relpath(staged, output).replace("\\", "/")

    # Facts and citations come from the ledger; verify against the actual bib.
    facts = [f for f in (facts_doc.get("facts") or []) if isinstance(f, dict)]
    citations = [c for c in (facts_doc.get("citations") or []) if isinstance(c, dict)]
    tex_text = ""
    for item in files:
        if item["path"] == root_tex:
            try:
                tex_text = read_text(os.path.join(output, item["path"]))
            except OSError:
                tex_text = ""
            break
    bib_keys = set()
    if bib:
        try:
            bib_keys |= set(parse_bib_keys(read_text(os.path.join(output, bib))))
        except OSError:
            pass
    if tex_text:
        bib_keys |= set(parse_bibitems(tex_text))
    cited = extract_cite_keys(tex_text) if tex_text else []
    citation_index = {c.get("key"): c for c in citations if c.get("key")}
    for item in cited:
        key = item["key"]
        entry = citation_index.get(key)
        if not entry:
            entry = {"key": key, "used_in": "%s:%d" % (root_tex or "main.tex", item["line"]),
                     "source": bib, "status": "resolved" if key in bib_keys else "missing"}
            citations.append(entry)
            citation_index[key] = entry
        elif key in bib_keys:
            entry["status"] = "resolved"
    if bib_keys:
        for entry in citations:
            if entry.get("key") in bib_keys:
                entry["status"] = "resolved"
            elif entry.get("status") not in ("missing", "unresolved"):
                entry.setdefault("status", "missing")

    # Changes: the agent's ledger plus every automatic repair edit.
    changes = normalize_changes(changes_doc.get("changes"))
    changes += normalize_changes(repair.get("changes"))
    changes = normalize_changes(changes)

    uncertainties = list(draft.get("uncertainties") or [])
    limitations = list(draft.get("limitations") or [])

    compile_status = (build.get("status") if isinstance(build, dict) else None) or "no_engine"
    compile_ok = compile_status == "success" and bool(pdf)
    audit_errors = len(audit.get("errors") or []) if isinstance(audit, dict) else None
    audit_warnings = len(audit.get("warnings") or []) if isinstance(audit, dict) else None
    fc_summary = fact_check.get("summary") if isinstance(fact_check, dict) else {}
    fc_bad = None
    if isinstance(fc_summary, dict):
        fc_bad = (fc_summary.get("unsourced") or 0) + \
                 (fc_summary.get("invalid_facts") or 0) + \
                 (fc_summary.get("missing_citations") or 0)

    contract_key, contract_value = find_contract(case)
    file_contract = bool(contract_value is not None and is_file_contract(contract_value))
    contract_fields = flatten_contract(contract_value) if contract_value is not None and not file_contract else []
    expected_paths = contract_expected_paths(contract_value) if contract_value is not None else []

    auto_status = "success"
    if not files:
        auto_status = "failed"
    elif not compile_ok:
        auto_status = "partial"
    elif audit_errors:
        auto_status = "partial"
    elif fc_bad:
        auto_status = "partial"
    if args.status != "auto":
        status = args.status
    else:
        draft_status = draft.get("status")
        status = auto_status
        if draft_status in STATUS_ENUM:
            # Never let a draft claim more than the evidence supports.
            if STATUS_RANK[draft_status] < STATUS_RANK[status]:
                status = draft_status if draft_status != "stuck" else "partial"

    if not compile_ok and compile_status not in ("success",):
        limitations.append("Compilation did not succeed (%s); no PDF is claimed." % compile_status)
    if compile_status == "success" and not audit_errors:
        pass
    if audit_errors:
        limitations.append("Static audit reports %d error(s); fix them before claiming success." % audit_errors)
    if fc_bad:
        limitations.append("Fact/citation check reports %d unresolved item(s)." % fc_bad)
    if status == "success" and not facts and cited:
        status = "partial"
        limitations.append("The manuscript cites sources but no fact ledger entries were supplied.")
    if status == "success" and not root_tex:
        status = "partial"
        limitations.append("No editable .tex root was found in the output.")
    # dedupe limitations while preserving the agent's wording first
    seen_lim = set()
    limitations = [x for x in limitations if not (str(x) in seen_lim or seen_lim.add(str(x)))]

    if not root_tex and pdf:
        status = min(status, "partial", key=lambda s: STATUS_RANK[s]) if status != "stuck" else status
    summary = args.summary or draft.get("summary") or ""
    if not summary:
        if status == "success":
            summary = "Compiled %s and delivered the contract fields with source evidence." % (root_tex or "the manuscript")
        elif status == "partial":
            summary = "Delivered an editable draft and evidence; the remaining gaps are listed in limitations."
        elif status == "failed":
            summary = "No usable deliverable was produced; see limitations for the blocking cause."
        else:
            summary = "Blocked on a decision that needs a human; see uncertainties."

    result = dict(draft) if isinstance(draft, dict) else {}
    result.update({
        "case_id": str(case_id),
        "status": status,
        "summary": summary,
        "deliverables": files,
        "facts": facts,
        "citations": citations,
        "changes": changes,
        "uncertainties": uncertainties,
        "limitations": limitations,
    })
    # Make the root source easy to find for contract mapping and for reviewers.
    if root_tex:
        result.setdefault("tex_file", root_tex)
    if pdf:
        result.setdefault("pdf_file", pdf)

    # Fill every declared contract field that the draft left empty.
    mapping = {}
    ctx = {
        "case_id": str(case_id), "status": status, "summary": summary,
        "tex": root_tex, "pdf": pdf, "bib": bib, "deliverables": files,
        "facts": facts, "citations": citations, "changes": changes,
        "uncertainties": uncertainties, "limitations": limitations,
        "paths": expected_paths,
    }
    missing_contract = []
    for field in contract_fields:
        top = re.split(r"\.|\[", field)[0].strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_\-]*$", top or ""):
            continue
        desc = contract_value
        node = contract_value
        for part in re.split(r"\.(?![^\[]*\])", field):
            key = re.match(r"^([^\[\]]+)", part)
            if not key or not isinstance(node, dict) or key.group(1) not in node:
                node = None
                break
            node = node[key.group(1)]
        value = contract_value_for(field, node if isinstance(node, str) else desc, ctx)
        exists = False
        cur = result
        for part in re.split(r"\.(?![^\[]*\])", field):
            m = re.match(r"^([^\[\]]+)", part)
            if isinstance(cur, dict) and m and m.group(1) in cur:
                cur = cur[m.group(1)]
                exists = True
            else:
                exists = False
                break
        if not exists or cur in (None, "", [], {}):
            if set_path(result, field, value):
                mapping[field] = value if not isinstance(value, (dict, list)) else "<%s>" % type(value).__name__
            else:
                missing_contract.append(field)
    for path in expected_paths:
        candidate = path if os.path.isabs(path) else os.path.join(output, path)
        if not os.path.isfile(candidate):
            missing_contract.append(path)

    verification = result.get("verification")
    if not isinstance(verification, dict):
        verification = {}
    verification["compile"] = {
        "status": compile_status,
        "engine": build.get("engine") if isinstance(build, dict) else None,
        "passes": build.get("passes") if isinstance(build, dict) else 0,
        "pdf": pdf,
        "log": "evidence/build.log" if os.path.isfile(os.path.join(output, "evidence", "build.log")) else None,
    }
    verification["audit"] = {
        "errors": audit_errors, "warnings": audit_warnings,
        "report": "evidence/audit.json" if os.path.isfile(os.path.join(output, "evidence", "audit.json")) else None,
    }
    verification["fact_check"] = {
        "unsourced": (fc_summary or {}).get("unsourced") if isinstance(fc_summary, dict) else None,
        "report": "evidence/fact_check.json" if os.path.isfile(os.path.join(output, "evidence", "fact_check.json")) else None,
        "summary": fc_summary if isinstance(fc_summary, dict) else None,
    }
    verification["repair"] = {
        "fixed": bool(repair.get("fixed")), "rounds": len(repair.get("rounds") or []),
        "changes": len(repair.get("changes") or []),
        "report": "evidence/repair_report.json" if os.path.isfile(os.path.join(output, "evidence", "repair_report.json")) else None,
    }
    verification["output_contract"] = {
        "checked": True, "source_key": contract_key,
        "fields": contract_fields, "expected_paths": expected_paths,
        "missing": missing_contract, "filled": mapping,
    }
    result["verification"] = verification

    out = args.json_out or os.path.join(output, "result.json")
    write_json(out, result)
    print("wrote: %s" % out)
    print("case_id: %s" % case_id)
    print("status: %s (compile=%s, pdf=%s, audit_errors=%s, fact_issues=%s)" %
          (status, compile_status, bool(pdf), audit_errors, fc_bad))
    print("deliverables: %d, facts: %d, citations: %d, changes: %d" %
          (len(files), len(facts), len(citations), len(changes)))
    print("contract fields: %d, filled now: %d, missing: %d" %
          (len(contract_fields), len(mapping), len(missing_contract)))
    for item in missing_contract[:20]:
        print("  MISSING: %s" % item)
    return 0 if status in ("success", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
