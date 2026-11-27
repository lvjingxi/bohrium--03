#!/usr/bin/env python3
"""Resolve the case inputs, normalise output_contract, and write case_brief.json."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common


def detect_direction(task_text, case, materials):
    blob = " ".join([task_text or "", json.dumps(case, ensure_ascii=False)[:20000]])
    low = blob.lower()
    if re.search(r"中\s*译\s*英|汉\s*译\s*英|translate\s+(?:[^.\n]{0,40}?\s+)?(?:in)?to\s+english|into\s+english|chinese\s*(?:→|->|to)\s*english", low):
        return {"source": "zh", "target": "en", "confidence": "explicit", "evidence": "task names Chinese→English"}
    if re.search(r"英\s*译\s*中|translate\s+(?:[^.\n]{0,40}?\s+)?(?:in)?to\s+chinese|into\s+chinese|english\s*(?:→|->|to)\s*chinese", low):
        return {"source": "en", "target": "zh", "confidence": "explicit", "evidence": "task names English→Chinese"}
    task_lang = common.detect_lang(task_text or "")
    if task_lang == "zh":
        return {"source": "en", "target": "zh", "confidence": "inferred", "evidence": "task is Chinese; default scientific direction is English→Chinese"}
    if task_lang == "en":
        return {"source": "zh", "target": "en", "confidence": "low", "evidence": "task is English; direction must be confirmed from the material"}
    return {"source": "unknown", "target": "unknown", "confidence": "none", "evidence": "no task text"}


def detect_scope_hints(text):
    hints = {"pages": [], "sections": [], "phrases": []}
    if not text:
        return hints
    for m in re.finditer(r"(?:第\s*)?(\d{1,3})\s*[-–—~至到]\s*(\d{1,3})\s*页", text):
        hints["pages"].append([int(m.group(1)), int(m.group(2))])
    for m in re.finditer(r"\b(?:pages?|pp?\.)\s*(\d{1,3})\s*[-–—~]\s*(\d{1,3})", text, re.I):
        hints["pages"].append([int(m.group(1)), int(m.group(2))])
    for m in re.finditer(r"\b(?:page|p\.)\s*(\d{1,3})\b", text, re.I):
        hints["pages"].append([int(m.group(1)), int(m.group(1))])
    section_names = [
        "Abstract", "Introduction", "Background", "Related Work", "Methods", "Method",
        "Materials and Methods", "Results", "Discussion", "Conclusion", "Conclusions",
        "References", "Appendix", "Supplementary", "摘要", "引言", "前言", "方法",
        "结果", "讨论", "结论", "参考文献", "附录", "补充材料",
    ]
    for name in section_names:
        if re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", text, re.I):
            hints["sections"].append(name)
    for m in re.finditer(r"(?:只翻译|仅翻译|translate only|limit(?:ed)? to|focus on)[^\n。；;]{0,120}", text, re.I):
        hints["phrases"].append(m.group(0)[:160])
    return hints


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--case-index", type=int, default=0, help="when the case file is a list")
    args = ap.parse_args()

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    warnings = []

    case_path = Path(args.case)
    raw_case = None
    if case_path.exists():
        try:
            raw_case = common.read_json(case_path)
        except Exception as exc:
            warnings.append(f"case.json could not be parsed: {exc}")
    else:
        warnings.append(f"case.json not found at {args.case}")

    case = raw_case
    if isinstance(raw_case, list):
        if not raw_case:
            case = {}
            warnings.append("case.json is an empty list")
        else:
            idx = min(max(args.case_index, 0), len(raw_case) - 1)
            case = raw_case[idx]
            if idx != args.case_index:
                warnings.append(f"case-index {args.case_index} out of range; used {idx}")
            if len(raw_case) > 1:
                warnings.append(f"case.json contains {len(raw_case)} cases; inspected index {idx} only")

    task_text = ""
    task_path = Path(args.task)
    if task_path.exists():
        task_text = task_path.read_text(encoding="utf-8-sig", errors="replace")
    else:
        warnings.append(f"task.md not found at {args.task}")
        task_text = common.find_task_text(case) if isinstance(case, dict) else ""

    materials, missing = common.discover_materials(case, str(case_path))
    material_rows = []
    for path in materials:
        try:
            size = os.path.getsize(path)
            digest = common.sha256_file(path)
            material_rows.append({
                "path": path,
                "kind": common.material_kind(path),
                "bytes": size,
                "sha256": digest,
                "exists": True,
            })
        except OSError as exc:
            material_rows.append({"path": path, "kind": common.material_kind(path), "exists": False, "error": str(exc)})
    for path in missing:
        material_rows.append({"path": path, "kind": common.material_kind(path) if "." in path else "unknown", "exists": False, "declared_only": True})

    # If the case carries long inline source text, persist it as a material.
    inline_text_keys = []
    if isinstance(case, dict):
        for key in ("source_text", "sourceText", "text", "content", "material_text", "paper_text", "sections"):
            val = case.get(key)
            if isinstance(val, str) and len(val.strip()) > 200:
                inline_text_keys.append(key)
                emb = work / "embedded_source.txt"
                common.write_text(emb, val)
                if not any(m["path"] == str(emb) for m in material_rows):
                    material_rows.append({
                        "path": str(emb),
                        "kind": "text",
                        "bytes": len(val.encode("utf-8")),
                        "sha256": common.sha256_text(val),
                        "exists": True,
                        "embedded_from": key,
                    })
                break
    if not material_rows:
        warnings.append("no material files were found; extraction will have nothing to read")

    contract_raw, contract_source = common.find_contract(case)
    contract = common.normalize_contract(contract_raw)
    if contract_raw is None:
        warnings.append("no output_contract found; default result shape will be used")
    if contract["shape"] == "none" and contract_raw is not None:
        warnings.append("output_contract was found but could not be normalised")

    case_id = common.find_case_id(case)
    if not case_id:
        # Fall back to a stable identifier derived from the case filename, never a guessed content id.
        case_id = case_path.stem if case_path.exists() else "unknown-case"
        warnings.append("case_id missing from case.json; used the case filename stem")

    direction = detect_direction(task_text, case, material_rows)
    scope_hints = detect_scope_hints(task_text)

    brief = {
        "case_id": case_id,
        "case_path": str(case_path.resolve()) if case_path.exists() else str(case_path),
        "task_path": str(task_path.resolve()) if task_path.exists() else str(task_path),
        "task_text": task_text,
        "task_excerpt": task_text[:600],
        "task_language": common.detect_lang(task_text),
        "case_keys": sorted(case.keys()) if isinstance(case, dict) else [],
        "case_is_list": isinstance(raw_case, list),
        "case_index": args.case_index if isinstance(raw_case, list) else None,
        "materials": material_rows,
        "missing_materials": missing,
        "embedded_text_keys": inline_text_keys,
        "contract": contract,
        "contract_source": contract_source,
        "direction": direction,
        "scope_hints": scope_hints,
        "warnings": warnings,
    }
    common.write_json(work / "case_brief.json", brief)

    # A compact, actionable console summary (no full task text, no secrets).
    print(f"CASE_ID: {case_id}")
    print(f"TASK: {brief['task_language']} | DIRECTION: {direction['source']} -> {direction['target']} ({direction['confidence']})")
    print(f"CONTRACT: shape={contract['shape']} fields={len(contract['fields'])} source={contract_source}")
    for f in contract["fields"]:
        flags = []
        if f.get("required"):
            flags.append("required")
        if f.get("type"):
            flags.append(str(f["type"]))
        if f.get("artifact_path"):
            flags.append("file=" + str(f["artifact_path"]))
        print(f"  - {f['name']} ({', '.join(flags) or 'field'})")
    if contract["artifact_paths"]:
        print("CONTRACT FILES: " + ", ".join(contract["artifact_paths"]))
    print(f"MATERIALS: {len(material_rows)}")
    for m in material_rows:
        mark = "ok" if m.get("exists") else "MISSING"
        print(f"  [{mark}] {m['path']} ({m.get('kind')}, {m.get('bytes', '?')} bytes)")
    print(f"SCOPE HINTS: pages={scope_hints['pages']} sections={scope_hints['sections']}")
    for w in warnings:
        print(f"WARNING: {w}")
    print("NEXT: python3 scripts/extract.py --input <material> --work " + str(work) + " --source-id S1")
    if contract["fields"]:
        print("NOTE: every contract field must be present in /app/output/result.json; see references/output-contract.md")


if __name__ == "__main__":
    main()
