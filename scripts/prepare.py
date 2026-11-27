#!/usr/bin/env python3
"""Select the translation scope and split it into context-carrying chunks."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
from glossary import load_glossary, source_occurrences

DEFAULT_EXCLUDE = {"empty", "header", "footer", "reference", "front_matter", "meta", "footnote"}
TRANSLATE_KINDS = {"title", "heading", "body", "caption", "table", "equation", "front_matter", "meta", "abstract"}


def load_scope(path, brief, paragraphs):
    task = (brief.get("task_text") or "")
    hints = brief.get("scope_hints") or {}
    scope = {}
    if path and Path(path).exists():
        try:
            scope = common.read_json(path)
        except Exception as exc:
            print(f"WARNING: cannot parse scope {path}: {exc}", file=sys.stderr)
    if not isinstance(scope, dict):
        scope = {}
    mode = scope.get("mode")
    if mode not in {"full", "sections", "pages", "pids", "range"}:
        if scope.get("sections"):
            mode = "sections"
        elif scope.get("pages"):
            mode = "pages"
        elif scope.get("pids"):
            mode = "pids"
        else:
            mode = "full"
    include_refs = bool(scope.get("include_references"))
    if re.search(r"参考文献|references|reference list|bibliography", task, re.I) and re.search(r"翻译|translate|译", task, re.I):
        include_refs = True
    exclude_kinds = set(scope.get("exclude_kinds") or DEFAULT_EXCLUDE)
    if include_refs:
        exclude_kinds.discard("reference")
    result = {
        "mode": mode,
        "sections": scope.get("sections") or hints.get("sections") or [],
        "pages": scope.get("pages") or hints.get("pages") or [],
        "pids": scope.get("pids") or [],
        "include_kinds": scope.get("include_kinds") or sorted(TRANSLATE_KINDS),
        "exclude_kinds": sorted(exclude_kinds),
        "include_references": include_refs,
        "max_paragraphs": scope.get("max_paragraphs"),
        "notes": scope.get("notes", ""),
        "source": "file" if path and Path(path).exists() else "auto",
    }
    return result


def section_matches(section, wanted):
    if not section:
        return False
    s = section.lower().strip()
    for w in wanted:
        wl = str(w).lower().strip()
        if not wl:
            continue
        if s == wl or s.startswith(wl) or wl in s:
            return True
    return False


def page_in_ranges(page, ranges):
    if page is None:
        return False
    for r in ranges:
        if isinstance(r, (int, float)):
            if int(page) == int(r):
                return True
        elif isinstance(r, (list, tuple)) and len(r) >= 2:
            if int(r[0]) <= int(page) <= int(r[1]):
                return True
    return False


def select_paragraphs(paragraphs, scope):
    selected = []
    excluded = []
    for p in paragraphs:
        kind = p.get("kind") or "body"
        text = (p.get("text") or "").strip()
        reason = None
        if not text:
            reason = "empty"
        elif kind in scope["exclude_kinds"]:
            reason = f"kind:{kind}"
        elif kind not in scope["include_kinds"] and kind not in {"body", "heading"}:
            reason = f"kind:{kind}"
        elif scope["mode"] == "sections" and scope["sections"]:
            if not section_matches(p.get("section", ""), scope["sections"]):
                reason = "outside_section"
        elif scope["mode"] == "pages" and scope["pages"]:
            if not page_in_ranges(p.get("page"), scope["pages"]):
                reason = "outside_page_range"
        elif scope["mode"] == "pids" and scope["pids"]:
            if p.get("pid") not in scope["pids"]:
                reason = "not_selected_pid"
        if reason:
            excluded.append({"pid": p.get("pid"), "page": p.get("page"), "kind": kind, "reason": reason, "chars": len(text)})
        else:
            selected.append(p)
    if scope.get("max_paragraphs"):
        selected = selected[: int(scope["max_paragraphs"])]
    return selected, excluded


def make_chunks(selected, paragraphs_by_pid, glossary, work, max_chars, max_paragraphs):
    chunks = []
    current = []
    current_chars = 0

    def flush():
        nonlocal current, current_chars
        if not current:
            return
        idx = len(chunks) + 1
        chunk_id = f"chunk-{idx:03d}"
        text_blob = "\n".join(p.get("text", "") for p in current)
        g_rows = []
        for row in glossary:
            if not (row.get("target") or row.get("aliases")):
                continue
            n = source_occurrences(text_blob, row["source"])
            if n:
                g_rows.append({
                    "source": row["source"],
                    "target": row.get("target", ""),
                    "aliases": row.get("aliases", ""),
                    "category": row.get("category", "term"),
                    "locked": bool(row.get("locked")),
                    "occurrences_in_chunk": n,
                })
        g_rows.sort(key=lambda r: (not r["locked"], -r["occurrences_in_chunk"], r["source"]))
        # Context: previous two selected paragraphs and next two, for pronoun/connective resolution.
        first_ord = current[0]["ordinal"]
        last_ord = current[-1]["ordinal"]
        prev_ctx = [p for p in selected if p["ordinal"] < first_ord][-2:]
        next_ctx = [p for p in selected if p["ordinal"] > last_ord][:2]
        chunk = {
            "chunk_id": chunk_id,
            "output_file": f"translations/{chunk_id}.jsonl",
            "pids": [p["pid"] for p in current],
            "paragraph_count": len(current),
            "source_chars": current_chars,
            "sections": sorted({p.get("section", "") for p in current if p.get("section")}),
            "pages": (
                [min(p.get("page") for p in current if p.get("page") is not None),
                 max((p.get("page_end") or p.get("page")) for p in current if (p.get("page_end") or p.get("page")) is not None)]
                if any(p.get("page") is not None for p in current) else [None, None]
            ),
            "paragraphs": [
                {
                    "pid": p["pid"],
                    "page": p.get("page"),
                    "page_end": p.get("page_end"),
                    "kind": p.get("kind"),
                    "section": p.get("section"),
                    "text": p.get("text"),
                    "continued": p.get("continued", False),
                }
                for p in current
            ],
            "context": {
                "prev": [{"pid": p["pid"], "text": p.get("text")} for p in prev_ctx],
                "next": [{"pid": p["pid"], "text": p.get("text")} for p in next_ctx],
            },
            "glossary": g_rows,
            "instructions": (
                "Translate every pid exactly once into target. Keep numerals, units, citation markers, "
                "figure/table numbers, equations and Latin names verbatim. Use the locked glossary targets. "
                "Write one JSON object per line with pid, target, notes, terms, uncertainty. Do not merge or split paragraphs."
            ),
        }
        chunks.append(chunk)
        current = []
        current_chars = 0

    for p in selected:
        n = len(p.get("text") or "")
        if current and (current_chars + n > max_chars or len(current) >= max_paragraphs):
            flush()
        current.append(p)
        current_chars += n
    flush()
    return chunks


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--paragraphs", default="/app/work/paragraphs.jsonl")
    ap.add_argument("--glossary", default="/app/work/glossary.csv")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--brief", default=None)
    ap.add_argument("--scope", default=None)
    ap.add_argument("--max-chars", type=int, default=2400)
    ap.add_argument("--max-paragraphs", type=int, default=20)
    args = ap.parse_args()

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    paragraphs = common.read_jsonl(args.paragraphs)
    if not paragraphs:
        raise SystemExit(f"no paragraphs in {args.paragraphs}; run extract.py first")
    if args.brief is None:
        args.brief = str(work / "case_brief.json")
    if args.scope is None:
        args.scope = str(work / "scope.json")
    brief = common.read_json(args.brief, default={}) or {}
    glossary = load_glossary(args.glossary) if Path(args.glossary).exists() else []
    if not glossary:
        print("WARNING: no glossary found; translation will proceed without locked terms", file=sys.stderr)

    scope = load_scope(args.scope, brief, paragraphs)
    selected, excluded = select_paragraphs(paragraphs, scope)
    if not selected:
        raise SystemExit("scope selected 0 paragraphs; check scope.json, include_kinds and exclude_kinds")

    chunks_dir = work / "chunks"
    trans_dir = work / "translations"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    trans_dir.mkdir(parents=True, exist_ok=True)
    # Clear stale chunk files from a previous run, but never delete translations.
    for old in chunks_dir.glob("chunk-*.json"):
        old.unlink()

    by_pid = {p["pid"]: p for p in paragraphs}
    chunks = make_chunks(selected, by_pid, glossary, work, args.max_chars, args.max_paragraphs)
    for chunk in chunks:
        common.write_json(chunks_dir / f"{chunk['chunk_id']}.json", chunk)

    index = {
        "scope": scope,
        "selected_count": len(selected),
        "selected_chars": sum(len(p.get("text") or "") for p in selected),
        "excluded_count": len(excluded),
        "chunk_count": len(chunks),
        "chunks": [
            {
                "chunk_id": c["chunk_id"],
                "pids": c["pids"],
                "paragraph_count": c["paragraph_count"],
                "source_chars": c["source_chars"],
                "pages": c["pages"],
                "output_file": c["output_file"],
            }
            for c in chunks
        ],
        "excluded_summary": {},
    }
    summary = {}
    for e in excluded:
        summary[e["reason"]] = summary.get(e["reason"], 0) + 1
    index["excluded_summary"] = summary
    common.write_json(work / "chunk_index.json", index)
    common.write_json(work / "scope.json", scope)

    print(f"scope: mode={scope['mode']} selected={len(selected)} paragraphs, {index['selected_chars']} chars")
    print(f"excluded: {len(excluded)} ({summary})")
    print(f"chunks: {len(chunks)}")
    for c in chunks:
        print(f"  {c['chunk_id']}: {c['paragraph_count']} paragraphs, {c['source_chars']} chars, pages {c['pages'][0]}-{c['pages'][1]}, -> {c['output_file']}")
    print("NEXT: translate each chunk in order and write one JSON object per pid to work/translations/chunk-NNN.jsonl")
    print("After each chunk run check_chunk.py; after the last, run verify.py then finalize.py")


if __name__ == "__main__":
    main()
