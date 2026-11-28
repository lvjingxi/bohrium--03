#!/usr/bin/env python3
"""Merge a working result draft into a contract-complete result.json.

The case's own output_contract wins.  Missing contract fields are created as
null so the gap is visible rather than silently omitted; the script prints every
gap and (with --strict) exits nonzero so the agent must fill it.

Usage:
  python3 scripts/make_result.py --case /input/case.json \
      --draft /app/work/result_draft.json --out /app/output/result.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from latex_common import (  # noqa: E402
    contract_expected_paths, is_file_contract, write_json,
)

CANONICAL_FIELDS = [
    "case_id", "status", "summary", "deliverables", "facts", "citations",
    "changes", "uncertainties", "limitations", "verification",
]
STATUS_ENUM = ("success", "partial", "failed", "stuck")
FIELD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-]*$")


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh), None
    except FileNotFoundError:
        return default, "not found"
    except Exception as exc:  # noqa: BLE001
        return default, "%s: %s" % (type(exc).__name__, exc)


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


def top_key(field):
    key = field.split(".")[0].split("[")[0].strip()
    return key if FIELD_NAME_RE.match(key or "") else None


def main():
    parser = argparse.ArgumentParser(description="Build contract-complete result.json.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--draft", default="/app/work/result_draft.json")
    parser.add_argument("--out", default="/app/output/result.json")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    case, case_error = load_json(args.case, {})
    draft, draft_error = load_json(args.draft, {})
    if not isinstance(draft, dict):
        print("ERROR: draft must be a JSON object.", file=sys.stderr)
        return 2

    case_id = None
    if isinstance(case, dict):
        case_id = (case.get("case_id") or case.get("caseId") or case.get("id"))
    if case_id is None:
        case_id = draft.get("case_id") or "unknown"
    case_id = str(case_id)

    contract_key, contract_value = find_contract(case if isinstance(case, dict) else {})
    file_contract = bool(contract_value is not None and is_file_contract(contract_value))
    fields = flatten_contract(contract_value) if contract_value is not None and not file_contract else []
    top_fields = []
    notes = []
    for field in fields:
        key = top_key(field)
        if key:
            if key not in top_fields:
                top_fields.append(key)
        else:
            notes.append(field)

    result = dict(draft)
    result["case_id"] = case_id
    for key in CANONICAL_FIELDS:
        if key not in result:
            if key in ("deliverables", "facts", "citations", "changes",
                       "uncertainties", "limitations"):
                result[key] = []
            elif key == "verification":
                result[key] = {}
            elif key == "status":
                result[key] = "partial"
            elif key == "summary":
                result[key] = ""
            else:
                result[key] = None

    missing_contract = []
    for key in top_fields:
        if key not in result:
            result[key] = None
            missing_contract.append(key)
    if file_contract:
        notes.append("file-oriented output_contract: contract fields are output paths, "
                     "not result.json keys; verify_outputs checks each path")
    if not top_fields and not file_contract:
        notes.append("case did not declare a machine-readable output_contract; "
                     "canonical fields were used")

    status = result.get("status")
    if not isinstance(status, str) or status not in STATUS_ENUM:
        notes.append("status %r is not one of %s; left unchanged" % (status, list(STATUS_ENUM)))
    if result.get("status") == "success" and not result.get("deliverables"):
        notes.append("status=success but deliverables is empty; verify_outputs will fail")

    verification = result.get("verification")
    if not isinstance(verification, dict):
        verification = {}
    expected_paths = contract_expected_paths(contract_value) if contract_value is not None else []
    verification["output_contract"] = {
        "declared": bool(top_fields) or bool(expected_paths),
        "source_key": contract_key,
        "fields": top_fields,
        "expected_paths": expected_paths,
        "missing_at_build": missing_contract,
        "notes": notes,
    }
    result["verification"] = verification

    result.setdefault("limitations", [])
    if case_error:
        result["limitations"].append("case.json could not be loaded: %s" % case_error)
    if draft_error:
        result["limitations"].append("result draft could not be loaded: %s" % draft_error)

    write_json(args.out, result)
    print("wrote: %s" % args.out)
    print("case_id: %s" % case_id)
    print("status: %s" % result.get("status"))
    print("contract fields: %d, missing: %d" % (len(top_fields), len(missing_contract)))
    for key in missing_contract:
        print("  MISSING: %s (set to null; fill it or mark the output partial)" % key)
    for note in notes:
        print("  NOTE: %s" % note)
    if args.strict and (missing_contract or notes):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
