#!/usr/bin/env python3
"""Full mechanical QA over all translated chunks, with an honest status recommendation."""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import checks
from glossary import load_glossary, source_occurrences, target_present


def load_translations(path):
    path = Path(path)
    rows = []
    files = [path] if path.is_file() else sorted(path.glob("*.jsonl"))
    for file in files:
        if file.name.endswith(".check.json"):
            continue
        for row in common.read_jsonl(file):
            row["_file"] = str(file)
            rows.append(row)
    return rows, files


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--paragraphs", default="/app/work/paragraphs.jsonl")
    ap.add_argument("--translations", default="/app/work/translations")
    ap.add_argument("--glossary", default="/app/work/glossary.csv")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--chunk-index", default=None)
    ap.add_argument("--target-lang", default="auto", choices=["auto", "zh", "en"])
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    paragraphs = common.read_jsonl(args.paragraphs)
    by_pid = {p["pid"]: p for p in paragraphs}
    if not by_pid:
        raise SystemExit(f"no paragraphs in {args.paragraphs}")
    glossary = load_glossary(args.glossary) if Path(args.glossary).exists() else []
    rows, files = load_translations(args.translations)

    if args.chunk_index is None:
        args.chunk_index = str(Path(args.work) / "chunk_index.json")
    chunk_index = common.read_json(args.chunk_index, default=None)
    selected_pids = []
    if chunk_index and chunk_index.get("chunks"):
        for c in chunk_index["chunks"]:
            selected_pids.extend(c.get("pids") or [])
        scope_source = "chunk_index"
    else:
        selected_pids = [
            p["pid"] for p in paragraphs
            if (p.get("text") or "").strip() and p.get("kind") not in {"empty", "header", "footer"}
        ]
        scope_source = "all_nonempty"

    targets = {}
    duplicates = []
    extra_rows = []
    for row in rows:
        pid = row.get("pid")
        if not pid:
            extra_rows.append({"file": row.get("_file"), "reason": "missing pid"})
            continue
        if pid in targets:
            duplicates.append(pid)
        targets[pid] = str(row.get("target", ""))
        if pid not in selected_pids:
            extra_rows.append({"pid": pid, "file": row.get("_file"), "reason": "pid outside selected scope"})

    missing = [pid for pid in selected_pids if pid not in targets]
    empty = [pid for pid in selected_pids if pid in targets and not targets[pid].strip()]
    unknown = [pid for pid in targets if pid not in by_pid]

    flags = []
    per_paragraph = {}
    for pid in selected_pids:
        if pid not in by_pid or pid not in targets:
            continue
        p = by_pid[pid]
        pf = checks.check_paragraph(p, targets[pid], glossary, target_lang=args.target_lang)
        if pf:
            per_paragraph[pid] = pf
            flags.extend(pf)

    # Document-wide terminology coverage.
    term_rows = []
    term_missing = []
    for row in glossary:
        if not (row.get("target") or row.get("aliases")):
            continue
        occ = []
        for pid in selected_pids:
            p = by_pid.get(pid)
            if not p:
                continue
            n = source_occurrences(p.get("text", ""), row.get("source", ""))
            if n:
                occ.append((pid, n))
        if not occ:
            continue
        miss = []
        for pid, n in occ:
            target = targets.get(pid)
            if target is None:
                continue
            if target_present(target, row) is None:
                miss.append(pid)
        entry = {
            "source": row.get("source"),
            "target": row.get("target"),
            "aliases": row.get("aliases"),
            "locked": bool(row.get("locked")),
            "occurrences": sum(n for _, n in occ),
            "paragraphs": len(occ),
            "missing_paragraphs": miss,
            "consistency": round(1.0 - len(miss) / max(1, len(occ)), 4),
        }
        term_rows.append(entry)
        if miss:
            term_missing.append(entry)

    # Coverage by kind and section.
    kind_counts = Counter()
    kind_translated = Counter()
    section_counts = Counter()
    section_translated = Counter()
    for pid in selected_pids:
        p = by_pid.get(pid)
        if not p:
            continue
        kind = p.get("kind") or "body"
        sec = p.get("section") or "(no section)"
        kind_counts[kind] += 1
        section_counts[sec] += 1
        if targets.get(pid, "").strip():
            kind_translated[kind] += 1
            section_translated[sec] += 1

    sources = common.read_json(Path(args.work) / "sources.json", default=[]) or []
    unreadable = []
    ocr_pages = []
    source_warnings = []
    for s in sources:
        for page in s.get("unreadable_pages") or []:
            unreadable.append({"source_id": s.get("source_id"), "page": page, "reason": "no_text_layer"})
        for page in s.get("ocr_pages") or []:
            ocr_pages.append({"source_id": s.get("source_id"), "page": page})
        for w in s.get("warnings") or []:
            source_warnings.append({"source_id": s.get("source_id"), "warning": w})

    critical_flags = [f for f in flags if f["severity"] == "critical"]
    critical_pids = sorted({f.get("pid") for f in critical_flags if f.get("pid")})
    coverage = len([pid for pid in selected_pids if targets.get(pid, "").strip()]) / max(1, len(selected_pids))
    term_consistency = (
        sum(t["consistency"] * t["paragraphs"] for t in term_rows) / max(1, sum(t["paragraphs"] for t in term_rows))
        if term_rows else None
    )

    needs_human = []
    if missing:
        needs_human.append({"reason": "missing_paragraphs", "pids": missing[:200], "count": len(missing)})
    if empty:
        needs_human.append({"reason": "empty_targets", "pids": empty[:200], "count": len(empty)})
    if duplicates:
        needs_human.append({"reason": "duplicate_pids", "pids": sorted(set(duplicates))[:100], "count": len(duplicates)})
    if critical_pids:
        needs_human.append({"reason": "critical_flags", "pids": critical_pids[:200], "count": len(critical_pids)})
    if unreadable:
        needs_human.append({"reason": "unreadable_pages", "pages": unreadable[:100], "count": len(unreadable)})
    if term_missing:
        needs_human.append({
            "reason": "locked_term_missing",
            "terms": [t["source"] for t in term_missing][:50],
            "count": len(term_missing),
        })

    if not targets:
        recommended = "failed"
    elif missing or empty or duplicates or critical_flags or unreadable:
        recommended = "partial"
    else:
        recommended = "success"

    result = {
        "status_recommendation": recommended,
        "scope_source": scope_source,
        "selected_paragraphs": len(selected_pids),
        "translated_paragraphs": len([pid for pid in selected_pids if targets.get(pid, "").strip()]),
        "coverage": round(coverage, 4),
        "translation_files": [str(f) for f in files],
        "missing_pids": missing,
        "empty_pids": empty,
        "duplicate_pids": sorted(set(duplicates)),
        "unknown_pids": unknown,
        "extra_rows": extra_rows[:200],
        "flag_summary": checks.summarize(flags),
        "critical_count": len(critical_flags),
        "critical_pids": critical_pids,
        "flags": flags,
        "per_paragraph_flags": per_paragraph,
        "terminology": {
            "glossary_terms": len(glossary),
            "translated_terms": len(term_rows),
            "locked_terms": sum(1 for r in glossary if r.get("locked")),
            "weighted_consistency": round(term_consistency, 4) if term_consistency is not None else None,
            "terms": term_rows,
            "terms_with_missing": term_missing,
        },
        "coverage_by_kind": {
            k: {"selected": kind_counts[k], "translated": kind_translated[k]}
            for k in sorted(kind_counts)
        },
        "coverage_by_section": {
            k: {"selected": section_counts[k], "translated": section_translated[k]}
            for k in sorted(section_counts, key=lambda s: (-section_counts[s], s))
        },
        "sources": {
            "count": len(sources),
            "unreadable_pages": unreadable,
            "ocr_pages": ocr_pages,
            "warnings": source_warnings,
        },
        "manual_review": needs_human,
    }
    out = args.out or str(Path(args.work) / "verification.json")
    common.write_json(out, result)

    print(f"status recommendation: {recommended}")
    print(f"coverage: {result['translated_paragraphs']}/{result['selected_paragraphs']} ({coverage:.1%})")
    print(f"flags: {result['flag_summary']} | critical pids={len(critical_pids)}")
    if term_consistency is not None:
        print(f"terminology: {len(term_rows)} translated terms, weighted consistency={term_consistency:.1%}, terms with misses={len(term_missing)}")
    print("by kind: " + ", ".join(f"{k}={v['translated']}/{v['selected']}" for k, v in result["coverage_by_kind"].items()))
    if missing:
        print(f"MISSING: {len(missing)} paragraphs, e.g. {missing[:10]}")
    if empty:
        print(f"EMPTY: {len(empty)} paragraphs, e.g. {empty[:10]}")
    if duplicates:
        print(f"DUPLICATE: {len(set(duplicates))} pids")
    for f in critical_flags[:20]:
        print(f"  CRITICAL {f['code']} [{f.get('pid')}]: {f['message']}")
    if len(critical_flags) > 20:
        print(f"  ... {len(critical_flags) - 20} more; see {out}")
    for item in needs_human:
        print(f"REVIEW {item['reason']}: {item.get('count')}")
    print(f"WROTE: {out}")
    sys.exit(2 if recommended != "success" else 0)


if __name__ == "__main__":
    main()
