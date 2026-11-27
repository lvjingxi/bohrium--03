#!/usr/bin/env python3
"""Fast validation of one translated chunk before moving to the next."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
import checks
from glossary import load_glossary


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--chunk", required=True)
    ap.add_argument("--translation", required=True)
    ap.add_argument("--paragraphs", default="/app/work/paragraphs.jsonl")
    ap.add_argument("--glossary", default="/app/work/glossary.csv")
    ap.add_argument("--out", default=None)
    ap.add_argument("--target-lang", default="auto", choices=["auto", "zh", "en"])
    args = ap.parse_args()

    chunk = common.read_json(args.chunk)
    rows = common.read_jsonl(args.translation)
    paragraphs = {p["pid"]: p for p in common.read_jsonl(args.paragraphs)}
    glossary = load_glossary(args.glossary) if Path(args.glossary).exists() else []

    expected = list(chunk.get("pids") or [])
    by_pid = {}
    duplicates = []
    extras = []
    for row in rows:
        pid = row.get("pid")
        if not pid:
            extras.append({"row": row, "reason": "missing pid"})
            continue
        if pid in by_pid:
            duplicates.append(pid)
        by_pid[pid] = row
        if pid not in expected:
            extras.append({"pid": pid, "reason": "pid not in chunk"})
    missing = [pid for pid in expected if pid not in by_pid]
    empty = [pid for pid in expected if pid in by_pid and not str(by_pid[pid].get("target", "")).strip()]

    flags = []
    for pid in expected:
        if pid not in by_pid:
            continue
        p = paragraphs.get(pid) or next((x for x in chunk.get("paragraphs", []) if x.get("pid") == pid), None)
        if not p:
            continue
        flags.extend(checks.check_paragraph(p, by_pid[pid].get("target", ""), glossary, target_lang=args.target_lang))

    result = {
        "chunk_id": chunk.get("chunk_id"),
        "translation": str(args.translation),
        "expected_pids": len(expected),
        "produced_pids": len(by_pid),
        "missing_pids": missing,
        "duplicate_pids": duplicates,
        "extra_rows": extras,
        "empty_targets": empty,
        "flag_summary": checks.summarize(flags),
        "critical_count": sum(1 for f in flags if f["severity"] == "critical"),
        "flags": flags,
        "status": "ok" if not missing and not duplicates and not extras and not empty and not any(f["severity"] == "critical" for f in flags) else "needs_repair",
    }
    out = args.out or str(Path(args.translation).with_suffix(".check.json"))
    common.write_json(out, result)

    print(f"{result['chunk_id']}: {result['produced_pids']}/{result['expected_pids']} pids | status={result['status']} | flags={result['flag_summary']}")
    if missing:
        print("MISSING PIDS: " + ", ".join(missing[:20]))
    if duplicates:
        print("DUPLICATE PIDS: " + ", ".join(duplicates[:20]))
    if extras:
        print(f"EXTRA ROWS: {len(extras)}")
    if empty:
        print("EMPTY TARGETS: " + ", ".join(empty[:20]))
    criticals = [f for f in flags if f["severity"] == "critical"]
    for f in criticals[:15]:
        print(f"  CRITICAL {f['code']} [{f.get('pid')}]: {f['message']}")
    if len(criticals) > 15:
        print(f"  ... {len(criticals) - 15} more critical flags; see {out}")
    print(f"WROTE: {out}")
    sys.exit(2 if result["status"] == "needs_repair" else 0)


if __name__ == "__main__":
    main()
