#!/usr/bin/env python3
"""Pre-delivery gate for /app/output.

Checks the case contract, result.json shape, editable deliverables, real PDF
evidence, provenance coverage, placeholders, secrets and absolute paths.

Usage:
  python3 scripts/verify_outputs.py --case /input/case.json \
      --output /app/output --result /app/output/result.json [--strict]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from latex_common import (  # noqa: E402
    contract_expected_paths, is_file_contract, read_text, write_json,
)

STATUS_ENUM = ("success", "partial", "failed", "stuck")
SOURCE_EXTS = (".tex", ".bib", ".md", ".txt", ".csv", ".tsv", ".json", ".yaml",
               ".yml", ".py", ".r", ".m", ".jl", ".sty", ".cls", ".bst", ".cfg")
OFFICE_EXTS = (".docx", ".pptx", ".odt", ".odp", ".xlsx", ".ods")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".svg", ".webp")
PLACEHOLDER_RE = re.compile(r"\b(?:TODO|FIXME|XXX|TBD)\b|待补|\?\?|\\todo\b")
UNCERTAINTY_RE = re.compile(r"待确认|需人工确认|HUMAN CHECK")
SECRET_RE = re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}")
ABS_PATH_RE = re.compile(r"[A-Za-z]:[\\/]|/home/[^/\s]+/|/Users/[^/\s]+/|file://")
FIELD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-]*$")
CONTRACT_DESC_RE = re.compile(
    r"^(path to|the path|list of|array of|object with|a list|a path|description)\b",
    re.I,
)


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh), None
    except FileNotFoundError:
        return None, "not found"
    except Exception as exc:  # noqa: BLE001
        return None, "%s: %s" % (type(exc).__name__, exc)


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
    safe_keys = ("output_contract", "outputs", "expected_outputs",
                 "result_contract", "submission_contract")
    found = _walk_contract(case, "", safe_keys, 0)
    return found if found else (None, None)


def _walk_contract(obj, prefix, keys, depth):
    if depth > 5:
        return None
    if isinstance(obj, dict):
        for key, val in obj.items():
            path = "%s.%s" % (prefix, key) if prefix else str(key)
            if key in keys and val not in (None, "", [], {}):
                return path, val
            sub = _walk_contract(val, path, keys, depth + 1)
            if sub:
                return sub
    elif isinstance(obj, list):
        for idx, val in enumerate(obj):
            sub = _walk_contract(val, "%s[%d]" % (prefix, idx), keys, depth + 1)
            if sub:
                return sub
    return None


def get_path(obj, field):
    """Return (exists, value) for a dotted/bracketed contract field."""
    parts = re.split(r"\.(?![^\[]*\])", field)
    cur = obj
    for part in parts:
        m = re.match(r"^([^\[\]]+)(?:\[(\d+)\])?$", part.strip())
        if not m:
            return False, None
        key, idx = m.group(1), m.group(2)
        if not isinstance(cur, dict) or key not in cur:
            return False, None
        cur = cur[key]
        if idx is not None:
            if not isinstance(cur, list) or int(idx) >= len(cur):
                return False, None
            cur = cur[int(idx)]
    return True, cur


def has_path(obj, field):
    return get_path(obj, field)[0]


def iter_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            for item in iter_strings(value):
                yield item
    elif isinstance(obj, list):
        for value in obj:
            for item in iter_strings(value):
                yield item


def resolve(path, output):
    if not path:
        return None
    path = str(path)
    if os.path.isabs(path):
        return os.path.abspath(path)
    return os.path.abspath(os.path.join(output, path))


def inside(path, root):
    try:
        return os.path.commonpath([os.path.abspath(path), os.path.abspath(root)]) == os.path.abspath(root)
    except ValueError:
        return False


def main():
    parser = argparse.ArgumentParser(description="Verify /app/output before delivery.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--result", default=None)
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    output = os.path.abspath(args.output)
    result_path = os.path.abspath(args.result or os.path.join(output, "result.json"))
    case, case_error = load_json(args.case)
    result, result_error = load_json(result_path)

    errors = []
    warnings = []
    checks = []

    def ok(name, detail=""):
        checks.append({"check": name, "status": "ok", "detail": detail})

    def err(name, detail):
        errors.append({"check": name, "detail": detail})
        checks.append({"check": name, "status": "error", "detail": detail})

    def warn(name, detail):
        warnings.append({"check": name, "detail": detail})
        checks.append({"check": name, "status": "warning", "detail": detail})

    if not os.path.isdir(output):
        err("output_dir", "Output directory does not exist: %s" % output)
    if result_error:
        err("result_json", "Cannot read result.json: %s" % result_error)
        print_report(output, result_path, checks, errors, warnings, args.json_out)
        return 1
    if not isinstance(result, dict):
        err("result_json", "result.json must be a JSON object.")
        print_report(output, result_path, checks, errors, warnings, args.json_out)
        return 1
    ok("result_json", result_path)

    case_id = None
    if isinstance(case, dict):
        case_id = case.get("case_id") or case.get("caseId") or case.get("id")
    if case_error:
        warn("case_json", "case.json unavailable (%s); contract checks are canonical only." % case_error)
    if case_id is not None and str(result.get("case_id")) != str(case_id):
        err("case_id", "result.case_id=%r does not match case=%r" %
            (result.get("case_id"), case_id))
    elif case_id is None and not result.get("case_id"):
        warn("case_id", "No case_id in case.json or result.json.")
    else:
        ok("case_id", str(result.get("case_id")))

    status = result.get("status")
    if status not in STATUS_ENUM:
        err("status", "status=%r is not one of %s" % (status, list(STATUS_ENUM)))
    else:
        ok("status", status)

    for key in ("deliverables", "facts", "citations", "changes",
                "uncertainties", "limitations", "verification"):
        if key not in result:
            err("result_field", "Missing canonical field: %s" % key)
        elif key in ("deliverables", "facts", "citations", "changes",
                     "uncertainties", "limitations") and not isinstance(result[key], list):
            err("result_field", "%s must be a list." % key)
        elif key == "verification" and not isinstance(result[key], dict):
            err("result_field", "verification must be an object.")
    if not errors or all(e["check"] != "result_field" for e in errors):
        ok("canonical_fields", "all canonical fields present")

    contract_key, contract_value = find_contract(case if isinstance(case, dict) else {})
    file_contract = bool(contract_value is not None and is_file_contract(contract_value))
    contract_fields = (flatten_contract(contract_value)
                       if contract_value is not None and not file_contract else [])
    missing = []
    unfilled = []
    for field in contract_fields:
        top = field.split(".")[0].split("[")[0].strip()
        if not FIELD_NAME_RE.match(top or ""):
            continue
        exists, value = get_path(result, field)
        if not exists:
            missing.append(field)
        elif value is None or value == "" or value == [] or value == {}:
            unfilled.append(field)
        elif isinstance(value, str) and CONTRACT_DESC_RE.match(value.strip()):
            unfilled.append(field)
    if missing:
        err("output_contract", "Missing declared contract fields: %s" % ", ".join(missing[:40]))
    elif unfilled and status == "success":
        err("output_contract", "Contract fields present but empty: %s" % ", ".join(unfilled[:40]))
    elif unfilled:
        warn("output_contract", "Contract fields present but empty: %s" % ", ".join(unfilled[:40]))
    elif contract_fields:
        ok("output_contract", "%d fields present" % len(contract_fields))
    elif file_contract:
        ok("output_contract", "file-oriented contract; output paths are checked below")
    else:
        warn("output_contract", "Case declares no machine-readable output_contract; canonical fields used.")

    expected_paths = contract_expected_paths(contract_value) if contract_value is not None else []
    missing_files = []
    for rel in expected_paths:
        path = resolve(rel, output)
        if not path or not os.path.isfile(path):
            missing_files.append(rel)
    if missing_files:
        err("output_contract_files",
            "Contract-declared output files are missing: %s" % ", ".join(missing_files[:30]))
    elif expected_paths:
        ok("output_contract_files", "%d expected files present" % len(expected_paths))

    deliverables = result.get("deliverables") or []
    if status in ("success", "partial") and not deliverables:
        err("deliverables", "status=%s but deliverables is empty." % status)
    seen_paths = set()
    tex_files = []
    pdf_files = []
    all_files = []
    if os.path.isdir(output):
        for base, dirs, files in os.walk(output):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
            for name in files:
                path = os.path.join(base, name)
                all_files.append(path)
                ext = os.path.splitext(name)[1].lower()
                if ext == ".pdf":
                    pdf_files.append(path)
                if ext == ".tex":
                    tex_files.append(path)
                if os.path.islink(path):
                    warn("symlink", "Symlink in output: %s" % os.path.relpath(path, output))

    for idx, item in enumerate(deliverables):
        if not isinstance(item, dict):
            err("deliverable", "deliverables[%d] is not an object." % idx)
            continue
        rel = item.get("path")
        if not rel:
            err("deliverable", "deliverables[%d] has no path." % idx)
            continue
        path = resolve(rel, output)
        if not inside(path, output):
            err("deliverable", "deliverables[%d] escapes output directory: %s" % (idx, rel))
            continue
        seen_paths.add(os.path.abspath(path))
        if not os.path.isfile(path):
            err("deliverable", "deliverables[%d] file missing: %s" % (idx, rel))
            continue
        size = os.path.getsize(path)
        if size <= 0:
            err("deliverable", "deliverables[%d] is empty: %s" % (idx, rel))
        ext = os.path.splitext(path)[1].lower()
        if ext not in SOURCE_EXTS and ext not in OFFICE_EXTS and ext not in (".pdf",) \
                and ext not in (".png", ".jpg", ".jpeg", ".svg", ".eps") \
                and ext not in (".bib", ".bst", ".cls", ".sty"):
            warn("deliverable", "deliverables[%d] has an unusual extension: %s" % (idx, rel))
        if ext in (".tex", ".bib", ".md", ".csv", ".tsv", ".json", ".txt", ".yaml", ".yml"):
            try:
                text = read_text(path)
            except OSError:
                text = ""
            if PLACEHOLDER_RE.search(text):
                err("placeholder", "%s contains an unresolved placeholder (TODO/待补/??)." % rel)
            if UNCERTAINTY_RE.search(text) and not result.get("uncertainties"):
                warn("uncertainty_marker",
                     "%s contains an uncertainty marker but result.uncertainties is empty." % rel)
            if SECRET_RE.search(text):
                err("secret", "%s contains a credential-like string." % rel)
        if ext in OFFICE_EXTS:
            previews = [p for p in all_files
                        if os.path.splitext(p)[1].lower() in IMAGE_EXTS + (".pdf",)]
            if not previews:
                err("office_preview", "%s is an Office/diagram deliverable but has no rendered PDF/PNG preview." % rel)
        if item.get("compiled") is True and not pdf_files:
            err("compiled", "deliverables[%d] claims compiled=true but no PDF exists." % idx)
    if deliverables:
        ok("deliverables", "%d declared" % len(deliverables))

    for tex_path in tex_files:
        try:
            text = read_text(tex_path)
        except OSError:
            continue
        rel = os.path.relpath(tex_path, output)
        if not re.search(r"\\documentclass", text):
            warn("tex_root", "%s has no \\documentclass (may be an included fragment)." % rel)
        if re.search(r"\\begin\s*\{document\}", text) and not re.search(r"\\end\s*\{document\}", text):
            err("tex_document", "%s has \\begin{document} but no \\end{document}." % rel)
        if PLACEHOLDER_RE.search(text):
            err("placeholder", "%s contains an unresolved placeholder." % rel)
        if UNCERTAINTY_RE.search(text) and not result.get("uncertainties"):
            warn("uncertainty_marker",
                 "%s contains an uncertainty marker but result.uncertainties is empty." % rel)

    verification = result.get("verification") or {}
    compile_info = verification.get("compile") if isinstance(verification, dict) else None
    if isinstance(compile_info, dict) and compile_info.get("status") == "success":
        pdf_rel = compile_info.get("pdf")
        pdf_path = resolve(pdf_rel, output) if pdf_rel else None
        if not pdf_path or not os.path.isfile(pdf_path):
            err("compile_evidence", "verification.compile.status=success but PDF is missing: %r" % pdf_rel)
        elif os.path.getsize(pdf_path) < 1000:
            err("compile_evidence", "PDF is suspiciously small (%d bytes)." % os.path.getsize(pdf_path))
        else:
            try:
                with open(pdf_path, "rb") as fh:
                    header = fh.read(5)
                if header != b"%PDF-":
                    err("compile_evidence", "File does not start with %%PDF-: %s" % pdf_rel)
                else:
                    ok("compile_evidence", pdf_rel)
            except OSError as exc:
                err("compile_evidence", "Cannot read PDF: %s" % exc)
        log_rel = compile_info.get("log")
        if log_rel:
            log_path = resolve(log_rel, output)
            if not log_path or not os.path.isfile(log_path):
                err("compile_log", "Compile log is missing: %r" % log_rel)
    elif tex_files and status == "success":
        err("compile_evidence",
            "status=success with .tex deliverables but no verification.compile success record.")
    elif tex_files:
        warn("compile_evidence", "No successful compile record; deliverable is source-only.")

    facts = result.get("facts") or []
    invalid_facts = [f for f in facts if not isinstance(f, dict)
                     or not f.get("source") or not isinstance(f.get("source"), dict)
                     or not f["source"].get("file") or not f["source"].get("locator")]
    if invalid_facts:
        err("facts", "%d fact(s) lack source.file/source.locator." % len(invalid_facts))
    if not facts and status == "success":
        fact_check = verification.get("fact_check") if isinstance(verification, dict) else None
        numbers = None
        if isinstance(fact_check, dict) and isinstance(fact_check.get("summary"), dict):
            numbers = fact_check["summary"].get("numbers_in_manuscript")
        has_cite = False
        for tex_path in tex_files:
            try:
                if re.search(r"\\[a-zA-Z]*cite[a-zA-Z]*\s*(?:\[[^\]]*\]\s*)*\{",
                             read_text(tex_path)):
                    has_cite = True
                    break
            except OSError:
                pass
        if numbers == 0 and not has_cite and not tex_files:
            warn("facts", "facts is empty, but the output has no manuscript numbers or citations.")
        elif numbers == 0 and not has_cite:
            warn("facts", "facts is empty and the .tex source has no numbers/citations; "
                          "confirm that no factual claim needs a source.")
        else:
            err("facts", "status=success but facts is empty; source mapping is required.")
    elif facts:
        ok("facts", "%d entries" % len(facts))

    citations = result.get("citations") or []
    cited_in_source = False
    for tex_path in tex_files:
        try:
            if re.search(r"\\[a-zA-Z]*cite[a-zA-Z]*\s*(?:\[[^\]]*\]\s*)*\{", read_text(tex_path)):
                cited_in_source = True
                break
        except OSError:
            pass
    if cited_in_source and not citations:
        err("citations", "The manuscript uses \\cite but result.citations is empty.")
    for idx, item in enumerate(citations):
        if not isinstance(item, dict) or not item.get("key"):
            err("citation", "citations[%d] has no key." % idx)
        elif not item.get("source") and item.get("status") not in ("resolved", "verified"):
            warn("citation", "citations[%d] key=%s has no source/status." % (idx, item.get("key")))
    if citations:
        ok("citations", "%d entries" % len(citations))

    changes = result.get("changes") or []
    task_text = json.dumps(case, ensure_ascii=False) if isinstance(case, dict) else ""
    edit_like = any(word in task_text for word in
                    ("revise", "revision", "repair", "fix", "polish", "proofread",
                     "改写", "润色", "校对", "修复", "修改"))
    if edit_like and not changes:
        warn("changes", "Task looks like revision/repair but changes is empty.")
    for idx, item in enumerate(changes):
        if not isinstance(item, dict) or not item.get("reason"):
            warn("change", "changes[%d] has no reason." % idx)
    if changes:
        ok("changes", "%d entries" % len(changes))

    for key in ("uncertainties", "limitations"):
        if not isinstance(result.get(key), list):
            err(key, "%s must be a list." % key)

    for path in all_files:
        rel = os.path.relpath(path, output)
        if ABS_PATH_RE.search(rel):
            warn("absolute_path", "Output filename contains an absolute path: %s" % rel)
    result_abs_paths = [s for s in iter_strings(result) if ABS_PATH_RE.search(s)]
    if result_abs_paths:
        warn("absolute_path", "result.json contains %d absolute path(s); use paths relative to /app/output."
             % len(result_abs_paths))
    if not all_files:
        err("output_dir", "Output directory is empty.")
    elif not any(os.path.splitext(p)[1].lower() in (".tex", ".bib", ".md", ".json", ".csv", ".pdf")
                 for p in all_files):
        warn("output_dir", "Output has no editable source or PDF.")

    print_report(output, result_path, checks, errors, warnings, args.json_out)
    if errors:
        return 1
    if args.strict and warnings:
        return 1
    return 0


def print_report(output, result_path, checks, errors, warnings, json_out):
    status = "error" if errors else ("warning" if warnings else "ok")
    print("Output verification: %s" % status)
    print("output: %s" % output)
    print("result: %s" % result_path)
    print("checks: %d, errors: %d, warnings: %d" %
          (len(checks), len(errors), len(warnings)))
    for item in checks:
        if item["status"] != "ok":
            print("  %-7s %-20s %s" % (item["status"], item["check"], item["detail"]))
    report = {
        "schema": "latex-output-verification/v1",
        "status": status,
        "output": output,
        "result": result_path,
        "summary": {"checks": len(checks), "errors": len(errors),
                    "warnings": len(warnings)},
        "checks": checks,
    }
    if json_out:
        write_json(json_out, report)
        print("wrote: %s" % json_out)


if __name__ == "__main__":
    sys.exit(main())
