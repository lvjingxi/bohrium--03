#!/usr/bin/env python3
"""Inventory the case input and seed a safe working directory.

Usage:
  python3 scripts/init_workspace.py --case /input/case.json \
      --task /input/task.md --work /app/work [--input /input] [--force]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from latex_common import (  # noqa: E402
    contract_expected_paths, is_file_contract, read_text, sha256_file, write_json,
)


TASK_TYPE_HINTS = [
    ("compile_fix", ("编译", "compile", "报错", "error", "cannot", "undefined control", "latexmk")),
    ("citation", ("引用", "citation", "cite", "参考文献", "bibtex", "biber", ".bib")),
    ("table", ("表格", "table", "tabular", "三线表", "列宽", "longtable")),
    ("math", ("公式", "equation", "math", "符号", "编号", "align")),
    ("template", ("模板", "template", "期刊", "会议", "学位论文", "class", "格式")),
    ("bilingual", ("翻译", "双语", "translate", "bilingual", "中英", "术语")),
    ("revision", ("改写", "润色", "校对", "revise", "polish", "proofread", "压缩", "扩写")),
    ("writing", ("撰写", "写作", "write", "draft", "引言", "方法", "摘要", "abstract")),
    ("structured", ("结构化", "json", "schema", "output_contract", "字段")),
]


def safe_load_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh), None
    except FileNotFoundError:
        return {}, "file not found"
    except Exception as exc:  # noqa: BLE001 - report any parse failure
        return {}, "%s: %s" % (type(exc).__name__, exc)


def flatten_contract(value, prefix=""):
    """Return an ordered list of field paths from dict/list/str contracts."""
    fields = []
    if isinstance(value, dict):
        for key, val in value.items():
            path = "%s.%s" % (prefix, key) if prefix else str(key)
            if isinstance(val, (dict, list)) and val:
                sub = flatten_contract(val, path)
                if sub:
                    fields.extend(sub)
                else:
                    fields.append(path)
            else:
                fields.append(path)
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            path = "%s[%d]" % (prefix, idx) if prefix else "[%d]" % idx
            if isinstance(item, (dict, list)):
                fields.extend(flatten_contract(item, path))
            else:
                fields.append("%s=%s" % (path, item))
    elif isinstance(value, str) and value.strip():
        fields.append(value.strip())
    return fields


def find_contract(case):
    candidates = [
        "output_contract", "outputs", "output", "deliverables",
        "expected_outputs", "result_contract", "submission_contract",
    ]
    for key in candidates:
        if key in case and case[key] not in (None, "", [], {}):
            return key, case[key]
    # nested under task / requirements
    for parent in ("task", "requirements", "spec", "evaluation"):
        sub = case.get(parent)
        if isinstance(sub, dict):
            for key in candidates:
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


def guess_task_types(case, task_text):
    # An explicit task_type in case.json is authoritative; text hints are only
    # a fallback and are noisy (a README can mention "compile" without the task
    # being a compile-fix task).
    for key in ("task_type", "taskType"):
        val = case.get(key) if isinstance(case, dict) else None
        if isinstance(val, str) and val.strip():
            return [val.strip()]
    text = json.dumps(case, ensure_ascii=False).lower() + "\n" + (task_text or "").lower()
    hits = []
    for name, words in TASK_TYPE_HINTS:
        if any(word.lower() in text for word in words):
            hits.append(name)
    return hits or ["unspecified"]


def inventory(input_dir):
    entries = []
    if not os.path.isdir(input_dir):
        return entries
    for base, dirs, files in os.walk(input_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, input_dir).replace("\\", "/")
            try:
                size = os.path.getsize(path)
            except OSError:
                size = -1
            item = {"path": rel, "abs_path": path, "size": size,
                    "ext": os.path.splitext(name)[1].lower()}
            if size >= 0 and size <= 8 * 1024 * 1024:
                try:
                    item["sha256"] = sha256_file(path)
                except OSError:
                    item["sha256"] = None
            else:
                item["sha256"] = None
            if item["ext"] in (".txt", ".md", ".tex", ".bib", ".json", ".yaml",
                               ".yml", ".csv", ".tsv", ".xml", ".html", ".rst"):
                item["likely_text"] = True
            else:
                item["likely_text"] = False
            entries.append(item)
    return entries


def seed_result(case_id, contract_fields):
    result = {
        "case_id": case_id,
        "status": "partial",
        "summary": "",
        "deliverables": [],
        "facts": [],
        "citations": [],
        "changes": [],
        "uncertainties": [],
        "limitations": [],
        "verification": {},
    }
    field_name_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-]*$")
    for field in contract_fields:
        top = field.split(".")[0].split("[")[0].strip()
        if field_name_re.match(top or "") and top not in result:
            result[top] = None
    return result


def main():
    parser = argparse.ArgumentParser(description="Inventory /input and seed /app/work.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--task", default="/input/task.md")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--input", default="/input")
    parser.add_argument("--force", action="store_true",
                        help="overwrite existing facts.json / result_draft.json")
    args = parser.parse_args()

    case, case_error = safe_load_json(args.case)
    task_text = ""
    task_error = None
    try:
        task_text = read_text(args.task)
    except FileNotFoundError:
        task_error = "file not found"
    except Exception as exc:  # noqa: BLE001
        task_error = "%s: %s" % (type(exc).__name__, exc)

    case_id = (case.get("case_id") or case.get("caseId") or case.get("id")
               or "unknown")
    if not isinstance(case_id, (str, int)):
        case_id = str(case_id)
    contract_key, contract_value = find_contract(case)
    contract_fields = flatten_contract(contract_value) if contract_value is not None else []
    file_contract = bool(contract_value is not None and is_file_contract(contract_value))
    if file_contract:
        contract_fields = []

    for sub in ("tex", "build", "evidence", "sources", "notes"):
        os.makedirs(os.path.join(args.work, sub), exist_ok=True)
    try:
        if os.path.isdir("/app"):
            os.makedirs("/app/output", exist_ok=True)
    except OSError:
        pass
    input_entries = inventory(args.input)

    summary = {
        "case_id": case_id,
        "case_file": os.path.abspath(args.case),
        "task_file": os.path.abspath(args.task),
        "case_load_error": case_error,
        "task_load_error": task_error,
        "task_types_guess": guess_task_types(case, task_text),
        "output_contract_key": contract_key,
        "output_contract_kind": "files" if file_contract else "fields",
        "output_contract_fields": contract_fields,
        "expected_output_paths": contract_expected_paths(contract_value)
        if contract_value is not None else [],
        "output_contract_raw": contract_value,
        "case_top_level_keys": sorted(case.keys()) if isinstance(case, dict) else [],
        "constraints": {k: case[k] for k in
                        ("constraints", "requirements", "deliverable", "format",
                         "language", "audience", "template", "engine", "deadline")
                        if k in case},
        "input_inventory": input_entries,
        "input_file_count": len(input_entries),
        "next_steps": [
            "Read /input/task.md and case.json yourself; this summary is a map, not a substitute.",
            "Open every material file and record facts in facts.json before drafting.",
            "Write or repair sources under work/tex/.",
            "Run tex_audit.py, build_latex.py, fact_check.py, then make_result.py and verify_outputs.py.",
        ],
        "notes": [
            "Do not infer content from file names or labels; read the actual files.",
            "If case.json or task.md is missing, report it in limitations and continue with what exists.",
        ],
    }
    write_json(os.path.join(args.work, "case_summary.json"), summary)

    facts_path = os.path.join(args.work, "facts.json")
    if args.force or not os.path.exists(facts_path):
        write_json(facts_path, {
            "case_id": case_id,
            "terms": [],
            "facts": [],
            "citations": [],
            "conflicts": [],
            "gaps": [],
        })

    changes_path = os.path.join(args.work, "changes.json")
    if args.force or not os.path.exists(changes_path):
        write_json(changes_path, {"case_id": case_id, "changes": []})

    draft_path = os.path.join(args.work, "result_draft.json")
    if args.force or not os.path.exists(draft_path):
        write_json(draft_path, seed_result(case_id, contract_fields))

    print("case_id: %s" % case_id)
    print("task types (guess): %s" % ", ".join(summary["task_types_guess"]))
    print("output contract: %s" % (contract_key or "not declared; using canonical fields"))
    if contract_fields:
        print("contract fields (%d):" % len(contract_fields))
        for field in contract_fields[:40]:
            print("  - %s" % field)
        if len(contract_fields) > 40:
            print("  ... %d more" % (len(contract_fields) - 40))
    if summary["expected_output_paths"]:
        print("expected output paths:")
        for path in summary["expected_output_paths"]:
            print("  - %s" % path)
    print("input files: %d" % len(summary["input_inventory"]))
    for item in summary["input_inventory"][:30]:
        print("  %s  %s bytes" % (item["path"], item["size"]))
    if len(summary["input_inventory"]) > 30:
        print("  ... %d more" % (len(summary["input_inventory"]) - 30))
    if case_error:
        print("WARNING: case.json: %s" % case_error, file=sys.stderr)
    if task_error:
        print("WARNING: task.md: %s" % task_error, file=sys.stderr)
    print("wrote: %s" % os.path.join(args.work, "case_summary.json"))


if __name__ == "__main__":
    main()
