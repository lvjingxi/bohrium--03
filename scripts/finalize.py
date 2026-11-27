#!/usr/bin/env python3
"""Assemble result.json (contract-aware) and the human-reviewable artifacts."""

from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
from glossary import load_glossary, write_glossary, source_occurrences, target_present

SKILL_VERSION = "1.0.0"


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_translations(path):
    path = Path(path)
    rows = {}
    duplicates = []
    files = [path] if path.is_file() else sorted(path.glob("*.jsonl"))
    for file in files:
        if file.name.endswith(".check.json"):
            continue
        for row in common.read_jsonl(file):
            pid = row.get("pid")
            if not pid:
                continue
            if pid in rows:
                duplicates.append(pid)
            rows[pid] = row
    return rows, files, duplicates


def blockquote(text):
    lines = (text or "").splitlines() or [""]
    return "\n".join("> " + line if line else ">" for line in lines)


def normalize_key(name):
    return re.sub(r"[^0-9a-z一-鿿]+", "", str(name).lower())


ALIASES = {
    # case / status
    "caseid": "case_id", "case": "case_id", "id": "case_id", "案例编号": "case_id", "案例id": "case_id",
    "status": "status", "state": "status", "runstatus": "status", "状态": "status", "运行状态": "status",
    "statusreason": "status_reason", "reason": "status_reason", "原因": "status_reason",
    # translation
    "translation": "translation.paragraphs", "translations": "translation.paragraphs",
    "translated": "translation.paragraphs", "bilingual": "translation.paragraphs",
    "bilingualparagraphs": "translation.paragraphs", "paragraphs": "translation.paragraphs",
    "segments": "translation.paragraphs", "translationsegments": "translation.paragraphs",
    "译文": "translation.paragraphs", "翻译": "translation.paragraphs", "双语": "translation.paragraphs",
    "双语对照": "translation.paragraphs", "段落": "translation.paragraphs",
    "target": "translation", "targettext": "translation", "output": "translation",
    "translationtext": "translation.full_text", "fulltranslation": "translation.full_text",
    "fulltext": "translation.full_text", "全文译文": "translation.full_text",
    # glossary
    "glossary": "glossary", "terms": "glossary", "terminology": "glossary", "termtable": "glossary",
    "术语表": "glossary", "术语": "glossary", "词汇表": "glossary",
    # evidence
    "evidence": "evidence", "evidences": "evidence", "sources": "evidence", "source": "source",
    "locations": "evidence", "provenance": "evidence", "citations": "evidence", "pageanchors": "evidence",
    "证据": "evidence", "来源": "evidence", "定位": "evidence", "出处": "evidence",
    # uncertainty
    "uncertainty": "uncertainty", "uncertainties": "uncertainty", "unknowns": "uncertainty",
    "limitations": "uncertainty", "caveats": "uncertainty", "uncertainitems": "uncertainty",
    "不确定": "uncertainty", "不确定性": "uncertainty", "限制": "uncertainty", "无法判断": "uncertainty",
    # verification
    "verification": "verification", "checks": "verification", "qa": "verification",
    "quality": "verification", "qualityreport": "verification", "verificationreport": "verification",
    "核验": "verification", "检查": "verification", "自查": "verification", "质量": "verification",
    # summary / method / language / artifacts
    "summary": "summary", "abstract": "summary.abstract", "answer": "summary",
    "摘要": "summary", "概要": "summary", "总览": "summary",
    "method": "method", "methods": "method", "approach": "method", "rationale": "method",
    "方法": "method", "说明": "method",
    "language": "language", "languages": "language", "direction": "language",
    "语言": "language", "方向": "language",
    "artifacts": "artifacts", "files": "artifacts", "outputs": "artifacts",
    "文件": "artifacts", "交付物": "artifacts",
    "coverage": "translation.coverage", "stats": "translation.coverage", "statistics": "translation.coverage",
    "metadata": "metadata", "meta": "metadata", "run": "run", "runinfo": "run",
    "caseidstatus": "case_id",
}


def canonical_lookup(canonical, path):
    cur = canonical
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None, False
    return cur, True


def map_contract_field(field, canonical):
    """Resolve one contract field to a canonical value. Returns (value, mapped_to, present)."""
    name = field["name"]
    key = normalize_key(name)
    path = ALIASES.get(key)
    if path is None:
        # Fuzzy rules.
        if "case" in key and "id" in key:
            path = "case_id"
        elif "status" in key or "状态" in key:
            path = "status"
        elif "gloss" in key or "term" in key or "术语" in key:
            path = "glossary"
        elif "evidence" in key or "source" in key or "citation" in key or "证据" in key:
            path = "evidence"
        elif "uncertain" in key or "limitation" in key or "unknown" in key or "不确定" in key:
            path = "uncertainty"
        elif "verif" in key or "check" in key or "quality" in key or "核验" in key:
            path = "verification"
        elif "bilingual" in key or "paragraph" in key or "segment" in key or "translat" in key or "译文" in key:
            path = "translation.paragraphs"
        elif "summary" in key or "abstract" in key or "摘要" in key:
            path = "summary"
        elif "method" in key or "方法" in key:
            path = "method"
        elif "language" in key or "语言" in key:
            path = "language"
        elif "artifact" in key or "file" in key or "output" in key or "文件" in key:
            path = "artifacts"
        elif "coverage" in key:
            path = "translation.coverage"
    if path is None:
        return None, None, False
    value, present = canonical_lookup(canonical, path)
    return value, path, present


def coerce(value, field, canonical, out_dir, artifacts_by_rel):
    """Coerce a canonical value to the contract's requested shape."""
    if value is None:
        return None
    ftype = (field.get("type") or "").lower()
    path = field.get("artifact_path")

    # A contract field that names a file is materialised as that file.
    if path:
        rel = path.replace("\\", "/").lstrip("./")
        target = out_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if rel.lower().endswith(".md"):
            content = canonical.get("_bilingual_md", "")
            common.write_text(target, content)
        elif rel.lower().endswith(".csv"):
            rows = canonical.get("glossary") or []
            write_glossary(target, [
                {
                    "source": r.get("source", ""), "target": r.get("target", ""),
                    "aliases": r.get("aliases", ""), "category": r.get("category", "term"),
                    "locked": r.get("locked", True), "notes": r.get("notes", ""),
                } for r in rows
            ])
        elif rel.lower().endswith(".jsonl"):
            source = out_dir / "translation.jsonl"
            if source.exists():
                common.write_text(target, source.read_text(encoding="utf-8"))
            else:
                common.write_jsonl(target, canonical.get("translation", {}).get("paragraphs", []))
        elif rel.lower().endswith(".json"):
            common.write_json(target, value)
        else:
            if isinstance(value, str):
                common.write_text(target, value)
            else:
                common.write_text(target, json.dumps(value, ensure_ascii=False, indent=2))
        artifacts_by_rel[rel] = str(target)
        return rel

    if not ftype:
        return value
    if ftype in {"file", "path"}:
        if isinstance(value, str) and (out_dir / value).exists():
            return value
        if isinstance(value, dict) and value.get("path"):
            return value["path"]
        return None
    if ftype in {"array", "list"}:
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            for key in ("paragraphs", "items", "terms", "entries"):
                if isinstance(value.get(key), list):
                    return value[key]
            return [value]
        return [value] if value != "" else []
    if ftype in {"object", "dict"}:
        if isinstance(value, dict):
            return value
        return {"value": value}
    if ftype in {"string", "str", "text"}:
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            if all(isinstance(x, str) for x in value):
                return "\n\n".join(value)
            if all(isinstance(x, dict) for x in value) and any("target" in x for x in value):
                return "\n\n".join(str(x.get("target", "")) for x in value)
            return json.dumps(value, ensure_ascii=False)
        if isinstance(value, dict):
            if "full_text" in value:
                return value["full_text"]
            if "paragraphs" in value:
                return "\n\n".join(str(p.get("target", "")) for p in value["paragraphs"])
            return json.dumps(value, ensure_ascii=False)
        return str(value)
    if ftype in {"number", "integer", "int"}:
        try:
            return float(value) if ftype == "number" else int(value)
        except Exception:
            return value
    if ftype in {"boolean", "bool"}:
        return bool(value)
    return value


def build_full_text(paragraphs):
    parts = []
    for p in paragraphs:
        target = (p.get("target") or "").strip()
        parts.append(target if target else f"[未翻译 / NOT TRANSLATED: {p.get('pid')}]")
    return "\n\n".join(parts)


def build_bilingual_md(case_id, status, direction, paragraphs, glossary, verification, sources, out_dir):
    lines = []
    lines.append("---")
    lines.append(f"case_id: {json.dumps(case_id, ensure_ascii=False)}")
    lines.append(f"status: {status}")
    lines.append(f"source_language: {direction.get('source', 'unknown')}")
    lines.append(f"target_language: {direction.get('target', 'unknown')}")
    lines.append("generated_by: weekly-skill " + SKILL_VERSION)
    lines.append("---")
    lines.append("")
    lines.append("# Bilingual translation / 双语对照")
    lines.append("")
    lines.append(f"- **Case / 案例**: `{case_id}`")
    lines.append(f"- **Status / 状态**: `{status}`")
    lines.append(f"- **Direction / 方向**: {direction.get('source', '?')} → {direction.get('target', '?')}")
    lines.append(f"- **Paragraphs / 段落**: {len(paragraphs)}")
    lines.append(f"- **Glossary terms / 术语**: {len(glossary)}")
    if verification:
        lines.append(f"- **Mechanical flags / 机械核验**: {verification.get('flag_summary', {})}")
    lines.append("")
    lines.append("> This document is generated from the supplied source files. Page and bbox anchors point to the source, not to a re-typeset copy. Unflagged text is still not a human certification; see the verification report.")
    lines.append("")
    current_section = None
    for p in paragraphs:
        section = p.get("section") or "(no section)"
        if section != current_section:
            current_section = section
            lines.append(f"## {section}")
            lines.append("")
        pid = p.get("pid")
        page = p.get("page")
        page_end = p.get("page_end")
        loc = f"p.{page}" if page is not None else "no page anchor"
        if page_end and page_end != page:
            loc = f"pp.{page}-{page_end}"
        lines.append(f'<a id="{pid}"></a>')
        lines.append(f"### `{pid}` · {loc} · {p.get('kind', 'body')}")
        lines.append("")
        lines.append("**原文 / Source**")
        lines.append("")
        lines.append(blockquote(p.get("source", "")))
        lines.append("")
        lines.append("**译文 / Translation**")
        lines.append("")
        target = p.get("target", "")
        lines.append(blockquote(target if target else "[未翻译 / NOT TRANSLATED]"))
        lines.append("")
        ev = []
        if p.get("page") is not None:
            ev.append(f"page {p.get('page')}")
        if p.get("bbox"):
            ev.append(f"bbox {p.get('bbox')}")
        if p.get("char_start") is not None:
            ev.append(f"chars {p.get('char_start')}-{p.get('char_end')}")
        if p.get("terms"):
            ev.append("terms: " + ", ".join(str(t) for t in p.get("terms")))
        lines.append(f"**证据 / Evidence**: {'; '.join(ev) if ev else 'source record ' + str(pid)}")
        notes = p.get("notes")
        unc = p.get("uncertainty")
        if notes or unc:
            lines.append("")
            if notes:
                lines.append(f"**备注 / Notes**: {notes}")
            if unc:
                lines.append(f"**不确定 / Uncertainty**: {'; '.join(str(u) for u in unc) if isinstance(unc, list) else unc}")
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## Glossary / 术语表")
    lines.append("")
    lines.append("| Source | Target | Category | Locked | Occurrences | Consistency |")
    lines.append("|---|---|---|---|---|---|")
    for row in glossary:
        cons = row.get("consistency")
        cons_s = f"{cons:.1%}" if isinstance(cons, (int, float)) else ""
        lines.append(f"| {row.get('source','')} | {row.get('target','')} | {row.get('category','')} | {row.get('locked','')} | {row.get('occurrences','')} | {cons_s} |")
    lines.append("")
    if verification:
        lines.append("## Verification summary / 核验摘要")
        lines.append("")
        lines.append(f"- Coverage: {verification.get('translated_paragraphs')}/{verification.get('selected_paragraphs')} ({verification.get('coverage', 0):.1%})")
        lines.append(f"- Flags: {verification.get('flag_summary', {})}")
        terms = verification.get("terminology") or {}
        if terms.get("weighted_consistency") is not None:
            lines.append(f"- Weighted terminology consistency: {terms['weighted_consistency']:.1%}")
        if verification.get("manual_review"):
            lines.append("- Manual review items:")
            for item in verification["manual_review"]:
                lines.append(f"  - {item.get('reason')}: {item.get('count')}")
        lines.append("")
    lines.append("## Sources / 来源")
    lines.append("")
    for s in sources:
        lines.append(f"- `{s.get('path')}` — {s.get('kind')}, {s.get('pages', '?')} pages, extraction={s.get('extraction')}, status={s.get('status')}")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--brief", default="/app/work/case_brief.json")
    ap.add_argument("--paragraphs", default="/app/work/paragraphs.jsonl")
    ap.add_argument("--translations", default="/app/work/translations")
    ap.add_argument("--glossary", default="/app/work/glossary.csv")
    ap.add_argument("--verification", default="/app/work/verification.json")
    ap.add_argument("--contract-map", default="/app/work/contract_map.json")
    ap.add_argument("--out", default="/app/output")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    brief = common.read_json(args.brief, default={}) or {}
    paragraphs = common.read_jsonl(args.paragraphs)
    by_pid = {p["pid"]: p for p in paragraphs}
    glossary_raw = load_glossary(args.glossary) if Path(args.glossary).exists() else []
    verification = common.read_json(args.verification, default={}) or {}
    translations, trans_files, duplicates = load_translations(args.translations)
    sources = common.read_json(Path(args.brief).parent / "sources.json", default=[]) or []
    case_id = brief.get("case_id") or "unknown-case"
    direction = brief.get("direction") or {"source": "unknown", "target": "unknown"}

    # Selected pids come from chunk_index when available.
    chunk_index = common.read_json(Path(args.brief).parent / "chunk_index.json", default={}) or {}
    selected_pids = []
    for c in chunk_index.get("chunks", []):
        selected_pids.extend(c.get("pids") or [])
    if not selected_pids:
        selected_pids = [p["pid"] for p in paragraphs if (p.get("text") or "").strip() and p.get("kind") not in {"empty", "header", "footer"}]

    # Glossary stats copied from verification when present.
    term_stats = {}
    for t in (verification.get("terminology") or {}).get("terms", []):
        term_stats[t.get("source")] = t
    glossary = []
    for row in glossary_raw:
        stat = term_stats.get(row["source"], {})
        locations = []
        for pid in selected_pids:
            p = by_pid.get(pid)
            if p and source_occurrences(p.get("text", ""), row["source"]):
                locations.append({"pid": pid, "page": p.get("page"), "section": p.get("section")})
        glossary.append({
            "source": row["source"],
            "target": row.get("target", ""),
            "aliases": [a.strip() for a in row.get("aliases", "").split("|") if a.strip()],
            "category": row.get("category", "term"),
            "locked": bool(row.get("locked")),
            "notes": row.get("notes", ""),
            "occurrences": stat.get("occurrences", sum(1 for _ in locations)),
            "paragraphs": stat.get("paragraphs", len(locations)),
            "consistency": stat.get("consistency"),
            "missing_paragraphs": stat.get("missing_paragraphs", []),
            "locations": locations[:20],
        })

    out_paragraphs = []
    evidence = []
    uncertainty = []
    for pid in selected_pids:
        p = by_pid.get(pid)
        if not p:
            uncertainty.append({"type": "missing_source_record", "pid": pid, "detail": "pid is in scope but not in paragraphs.jsonl"})
            continue
        row = translations.get(pid, {})
        target = str(row.get("target", ""))
        unc = row.get("uncertainty") or []
        if isinstance(unc, str):
            unc = [unc]
        if not target.strip():
            unc = list(unc) + ["no translation was produced for this paragraph"]
        if p.get("kind") == "table" and (p.get("table_structure") == "flattened_grid" or (p.get("text") or "").count("\n") >= 4):
            unc = list(unc) + ["table_structure_uncertain: the PDF table was flattened into cell order; verify row/column alignment against the page image"]
        if p.get("kind") == "equation" and re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f�]", p.get("text") or ""):
            unc = list(unc) + ["formula_extraction_may_be_garbled: the source equation contains control/replacement characters"]
        out_p = {
            "pid": pid,
            "source_id": p.get("source_id"),
            "page": p.get("page"),
            "page_end": p.get("page_end"),
            "bbox": p.get("bbox"),
            "kind": p.get("kind"),
            "section": p.get("section"),
            "char_start": p.get("char_start"),
            "char_end": p.get("char_end"),
            "source": p.get("text", ""),
            "target": target,
            "terms": row.get("terms") or [],
            "notes": row.get("notes") or "",
            "uncertainty": unc,
            "evidence": {
                "page": p.get("page"),
                "page_end": p.get("page_end"),
                "bbox": p.get("bbox"),
                "char_start": p.get("char_start"),
                "char_end": p.get("char_end"),
                "quote": (p.get("text") or "")[:240],
            },
        }
        out_paragraphs.append(out_p)
        evidence.append({
            "pid": pid,
            "source_id": p.get("source_id"),
            "page": p.get("page"),
            "page_end": p.get("page_end"),
            "bbox": p.get("bbox"),
            "kind": p.get("kind"),
            "section": p.get("section"),
            "char_start": p.get("char_start"),
            "char_end": p.get("char_end"),
            "quote": (p.get("text") or "")[:300],
            "target_excerpt": target[:200],
        })

    # Per-paragraph uncertainty from translation rows and mechanical flags.
    for pid, flags in (verification.get("per_paragraph_flags") or {}).items():
        for f in flags:
            if f.get("severity") == "critical":
                uncertainty.append({
                    "type": "mechanical_flag",
                    "pid": pid,
                    "code": f.get("code"),
                    "detail": f.get("message"),
                })
    for s in sources:
        for page in s.get("unreadable_pages") or []:
            uncertainty.append({"type": "unreadable_page", "source_id": s.get("source_id"), "page": page, "detail": "no text layer and OCR unavailable"})
        for page in s.get("ocr_pages") or []:
            uncertainty.append({"type": "ocr_page", "source_id": s.get("source_id"), "page": page, "detail": "text recovered by OCR; verify against the page image"})
        for w in s.get("warnings") or []:
            uncertainty.append({"type": "source_warning", "source_id": s.get("source_id"), "detail": w})

    # Status.
    translated_count = sum(1 for p in out_paragraphs if p["target"].strip())
    coverage = translated_count / max(1, len(out_paragraphs))
    missing = [p["pid"] for p in out_paragraphs if not p["target"].strip()]
    critical_pids = verification.get("critical_pids") or []
    unreadable = bool((verification.get("sources") or {}).get("unreadable_pages"))
    status_reasons = []
    if not out_paragraphs or translated_count == 0:
        status = "failed"
        status_reasons.append("no paragraph was translated")
    else:
        if missing:
            status_reasons.append(f"{len(missing)} paragraph(s) missing translation")
        if verification.get("critical_count"):
            status_reasons.append(f"{verification.get('critical_count')} critical mechanical flag(s)")
        if unreadable:
            status_reasons.append("at least one source page is unreadable")
        if duplicates:
            status_reasons.append(f"{len(set(duplicates))} duplicated pid(s)")
        status = "partial" if status_reasons else "success"
    if status == "success" and verification.get("status_recommendation") and verification["status_recommendation"] != "success":
        status = verification["status_recommendation"]
        status_reasons.append("verify.py recommended " + verification["status_recommendation"])

    # Summary from abstract-like paragraphs, clearly labelled.
    abstract_source = []
    abstract_target = []
    for p in out_paragraphs:
        sec = (p.get("section") or "").lower()
        if "abstract" in sec or "摘要" in sec:
            abstract_source.append(p["source"])
            abstract_target.append(p["target"])
        if len(abstract_source) >= 4:
            break
    summary = {
        "text": f"Translated {translated_count}/{len(out_paragraphs)} selected paragraphs with {len(glossary)} glossary terms; status={status}.",
        "abstract": {
            "source": "\n\n".join(abstract_source)[:2000],
            "target": "\n\n".join(abstract_target)[:2000],
        } if abstract_source else None,
        "coverage": round(coverage, 4),
    }

    full_text = build_full_text(out_paragraphs)
    run = {
        "skill": "weekly-skill",
        "version": SKILL_VERSION,
        "finished_at": utc_now(),
        "case_id": case_id,
        "status": status,
        "extraction_methods": sorted({s.get("extraction") for s in sources if s.get("extraction")}),
        "translation_files": [str(f) for f in trans_files],
        "paragraphs_selected": len(out_paragraphs),
        "paragraphs_translated": translated_count,
        "coverage": round(coverage, 4),
        "glossary_terms": len(glossary),
        "ocr_pages": sum(len(s.get("ocr_pages") or []) for s in sources),
        "unreadable_pages": sum(len(s.get("unreadable_pages") or []) for s in sources),
        "note": "Mechanical checks are evidence, not a semantic guarantee. No benchmark score is claimed.",
    }

    canonical = {
        "case_id": case_id,
        "status": status,
        "status_reason": "; ".join(status_reasons) if status_reasons else "all selected paragraphs translated; no critical mechanical flags",
        "language": {
            "source": direction.get("source"),
            "target": direction.get("target"),
            "confidence": direction.get("confidence"),
            "evidence": direction.get("evidence"),
        },
        "task": {
            "excerpt": brief.get("task_excerpt", ""),
            "scope": chunk_index.get("scope"),
            "scope_source": chunk_index.get("scope", {}).get("source"),
        },
        "source": {
            "count": len(sources),
            "files": sources,
        },
        "translation": {
            "source_language": direction.get("source"),
            "target_language": direction.get("target"),
            "paragraphs": out_paragraphs,
            "full_text": full_text,
            "coverage": {
                "selected": len(out_paragraphs),
                "translated": translated_count,
                "ratio": round(coverage, 4),
                "missing_pids": missing,
                "by_kind": verification.get("coverage_by_kind"),
                "by_section": verification.get("coverage_by_section"),
                "excluded": chunk_index.get("excluded_summary"),
            },
            "files": {
                "bilingual_markdown": "bilingual.md",
                "translation_jsonl": "translation.jsonl",
            },
        },
        "glossary": glossary,
        "evidence": evidence,
        "verification": verification,
        "uncertainty": uncertainty,
        "summary": summary,
        "method": {
            "name": "terminology-locked, paragraph-anchored bilingual translation",
            "steps": [
                "Resolve case.json, task.md and material files",
                "Extract paragraphs with page/bbox/character anchors",
                "Rank terminology candidates and lock a glossary",
                "Translate in context-carrying chunks, one source paragraph to one target paragraph",
                "Run mechanical checks for numbers, units, citations, formulas, cross-references, negation, hedges, terminology and coverage",
                "Assemble result.json and bilingual artifacts with honest status and uncertainty",
            ],
            "constraints": [
                "No fabricated source text, references or page numbers",
                "No prepared answers: every target string comes from translating the supplied source",
                "Mechanical flags are not a substitute for human review",
            ],
        },
        "artifacts": [],
        "run": run,
    }
    canonical["_bilingual_md"] = ""  # filled after the markdown is built

    # Write the human-readable artifacts first so contract file fields can copy them.
    bilingual = build_bilingual_md(case_id, status, direction, out_paragraphs, glossary, verification, sources, out_dir)
    canonical["_bilingual_md"] = bilingual
    common.write_text(out_dir / "bilingual.md", bilingual)

    common.write_jsonl(out_dir / "translation.jsonl", [
        {
            "pid": p["pid"], "page": p["page"], "page_end": p["page_end"], "bbox": p["bbox"],
            "kind": p["kind"], "section": p["section"], "source": p["source"], "target": p["target"],
            "terms": p["terms"], "notes": p["notes"], "uncertainty": p["uncertainty"],
        } for p in out_paragraphs
    ])
    common.write_jsonl(out_dir / "evidence.jsonl", evidence)
    write_glossary(out_dir / "glossary.csv", [
        {
            "source": r["source"], "target": r["target"], "aliases": "|".join(r["aliases"]),
            "category": r["category"], "locked": r["locked"],
            "notes": r.get("notes", ""),
        } for r in glossary
    ])
    common.write_json(out_dir / "verification_report.json", verification)

    # Contract resolution.
    contract = (brief.get("contract") or {})
    contract_fields = contract.get("fields") or []
    contract_map = common.read_json(args.contract_map, default={}) if Path(args.contract_map).exists() else {}
    artifacts_by_rel = {}
    resolved = {}
    contract_report_fields = []
    for field in contract_fields:
        name = field["name"]
        if name in contract_map:
            spec = contract_map[name]
            if isinstance(spec, str) and spec.startswith("@"):
                rel = spec.split(":", 1)[1].strip()
                value = rel
                present = (out_dir / rel).exists()
                mapped_to = spec
            elif isinstance(spec, str):
                value, present = canonical_lookup(canonical, spec)
                mapped_to = spec
            else:
                value, present, mapped_to = spec, True, "literal"
        else:
            value, mapped_to, present = map_contract_field(field, canonical)
        coerced = coerce(value, field, canonical, out_dir, artifacts_by_rel) if present else None
        if coerced is not None:
            resolved[name] = coerced
        contract_report_fields.append({
            "name": name,
            "required": bool(field.get("required", True)),
            "declared_type": field.get("type"),
            "description": field.get("description", ""),
            "mapped_to": mapped_to,
            "present": bool(present),
            "artifact_path": field.get("artifact_path"),
            "value_type": type(coerced).__name__ if coerced is not None else None,
        })

    # Assemble result: canonical keys, then contract fields (contract shape wins).
    result = dict(canonical)
    result.pop("_bilingual_md", None)
    for name, value in resolved.items():
        if name in result and result[name] != value:
            result.setdefault("canonical", {})[name] = result[name]
        result[name] = value
    # Contract-requested artifact files that were not already produced.
    for rel in contract.get("artifact_paths") or []:
        rel = str(rel).replace("\\", "/").lstrip("./")
        if rel and not (out_dir / rel).exists() and rel.lower().endswith(".md"):
            (out_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            common.write_text(out_dir / rel, bilingual)

    unmapped = [f for f in contract_report_fields if f["required"] and not f["present"]]
    if unmapped:
        result["status"] = "partial" if result.get("status") != "failed" else "failed"
        reason = result.get("status_reason") or ""
        result["status_reason"] = (reason + "; " if reason else "") + "unmapped required contract fields: " + ", ".join(f["name"] for f in unmapped)
        result["uncertainty"].append({
            "type": "contract_unmapped",
            "fields": [f["name"] for f in unmapped],
            "detail": "required output_contract fields could not be resolved; see contract_report.json",
        })
    if contract.get("raw") is not None:
        result["contract"] = {
            "source_shape": contract.get("shape"),
            "field_count": len(contract_fields),
            "fields": contract_report_fields,
            "artifact_paths": contract.get("artifact_paths"),
            "unmapped_required": [f["name"] for f in unmapped],
            "report": "contract_report.json",
        }

    # Artifact inventory (hashes after all files exist).
    artifact_specs = [
        ("bilingual.md", "text/markdown", "human-reviewable bilingual document"),
        ("translation.jsonl", "application/jsonl", "paragraph-level translation records"),
        ("glossary.csv", "text/csv", "executed terminology glossary"),
        ("evidence.jsonl", "application/jsonl", "page/bbox/quote evidence"),
        ("verification_report.json", "application/json", "mechanical QA findings"),
    ]
    artifacts = []
    for rel, mime, desc in artifact_specs:
        f = out_dir / rel
        if f.exists():
            artifacts.append({
                "path": rel,
                "bytes": f.stat().st_size,
                "sha256": common.sha256_file(f),
                "type": mime,
                "description": desc,
            })
    for rel, full in artifacts_by_rel.items():
        f = Path(full)
        if f.exists() and rel not in {a["path"] for a in artifacts}:
            artifacts.append({
                "path": rel,
                "bytes": f.stat().st_size,
                "sha256": common.sha256_file(f),
                "type": "application/octet-stream",
                "description": "contract-requested artifact",
            })
    result["artifacts"] = artifacts
    if isinstance(result.get("run"), dict):
        result["run"]["status"] = result.get("status", result["run"].get("status"))

    contract_report = {
        "case_id": case_id,
        "contract_source": brief.get("contract_source"),
        "shape": contract.get("shape"),
        "field_count": len(contract_fields),
        "fields": contract_report_fields,
        "unmapped_required": [f["name"] for f in unmapped],
        "contract_artifact_paths": contract.get("artifact_paths") or [],
        "note": "Required fields are resolved by name/alias or by work/contract_map.json. Unmapped fields are reported, never fabricated.",
    }
    common.write_json(out_dir / "contract_report.json", contract_report)
    common.write_json(out_dir / "run_manifest.json", run)

    # result.json is written last; it does not list itself as an artifact.
    common.write_json(out_dir / "result.json", result)

    print(f"status: {result['status']}")
    print(f"reason: {result['status_reason']}")
    print(f"paragraphs: {translated_count}/{len(out_paragraphs)} translated")
    print(f"glossary: {len(glossary)} terms")
    print(f"contract: {len(contract_fields)} fields, {len(unmapped)} unmapped required")
    print(f"artifacts: {', '.join(a['path'] for a in artifacts)}")
    print(f"WROTE: {out_dir / 'result.json'}")
    sys.exit(0 if result["status"] in {"success", "partial"} else 2)


if __name__ == "__main__":
    main()
