#!/usr/bin/env python3
"""Terminology candidates, glossary validation and locked-term enforcement.

Subcommands:
  candidates  rank term candidates from paragraphs.jsonl
  template    write a fillable glossary CSV from candidates
  check       validate a glossary and optionally check translated paragraphs
  merge-seed  merge the bundled academic seed list under a user glossary
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

STOPWORDS = set("""
a an the and or but if then than that this these those of in on at to for from by with without
as is are was were be been being it its their they we our you your he she his her them us
which who whom whose what when where why how all any both each few more most other some such
no nor not only own same so too very can will just should now also may might must could would
using used use uses based shown show shows given present presents respectively however therefore
thus hence whereas while within between among across during after before under over above below
into onto about than via per versus vs et al fig figure table eq equation section ref reference
data result results method methods study studies paper article work works approach approaches
case cases number numbers value values time times high low higher lower large small larger smaller
increase decrease increased decreased significantly significant difference differences new novel
here there we our they their this that these those it its can could may might should would
""".split())

ACRONYM_DEF_RE = re.compile(r"([A-Z][A-Za-z0-9\-]+(?:\s+[A-Za-z0-9\-]+){0,6})\s*\(([A-Z][A-Z0-9\-]{1,9})\)")
ACRONYM_RE = re.compile(r"\b[A-Z][A-Z0-9\-]{1,9}\b")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]*(?:\.[A-Za-z0-9]+)*")
TERM_SUFFIX_RE = re.compile(r"\b[A-Za-z][A-Za-z\-]{3,}(?:tion|sion|ment|ity|ance|ence|ase|ogen|esis|ysis|osis|emia|pathy|ase|in|ome|omics)\b", re.I)


def read_paragraphs(path):
    rows = common.read_jsonl(path)
    if not rows:
        raise SystemExit(f"no paragraphs in {path}; run extract.py first")
    return rows


def ngrams(words, n):
    for i in range(0, len(words) - n + 1):
        yield tuple(words[i:i + n])


def term_ok(term):
    words = term.split()
    if not words:
        return False
    if all(w.lower() in STOPWORDS for w in words):
        return False
    if len(term) < 3:
        return False
    if term.isdigit():
        return False
    return True


def extract_candidates(paragraphs, top=80, min_count=2):
    counts = Counter()
    sections = defaultdict(set)
    pids = defaultdict(list)
    definitions = {}
    category = {}

    for p in paragraphs:
        text = p.get("text", "")
        if not text:
            continue
        # Acronym definitions.
        for m in ACRONYM_DEF_RE.finditer(text):
            full, acr = m.group(1).strip(), m.group(2).strip()
            if term_ok(full):
                definitions[acr] = full
                definitions[full] = acr
        words = [w for w in WORD_RE.findall(text) if w.lower() not in STOPWORDS and len(w) > 1]
        lowered = [w.lower() for w in words]
        for n in (1, 2, 3, 4):
            for gram in ngrams(lowered, n):
                if n == 1 and len(gram[0]) < 4:
                    continue
                phrase = " ".join(gram)
                if not term_ok(phrase):
                    continue
                counts[phrase] += 1
                sections[phrase].add(p.get("section") or "")
                if len(pids[phrase]) < 8:
                    pids[phrase].append(p.get("pid"))
        for acr in ACRONYM_RE.findall(text):
            if acr.lower() in STOPWORDS or len(acr) < 2:
                continue
            counts[acr] += 1
            sections[acr].add(p.get("section") or "")
            if len(pids[acr]) < 8:
                pids[acr].append(p.get("pid"))
            category[acr] = "acronym"
        for m in TERM_SUFFIX_RE.finditer(text):
            w = m.group(0)
            if w.lower() not in STOPWORDS:
                counts[w.lower()] += 1
                sections[w.lower()].add(p.get("section") or "")
                if len(pids[w.lower()]) < 8:
                    pids[w.lower()].append(p.get("pid"))

    scored = []
    for term, count in counts.items():
        if count < min_count:
            continue
        words = term.split()
        spread = len([s for s in sections[term] if s])
        score = count * (1.0 + 0.35 * (len(words) - 1)) * (1.0 + min(spread, 6) / 6.0)
        if term.isupper() and len(term) >= 2:
            score *= 1.25
        if "-" in term:
            score *= 1.10
        if term in definitions:
            score *= 1.30
        cat = category.get(term, "term")
        if term in definitions:
            cat = "acronym"
        scored.append({
            "source": term,
            "count": count,
            "section_count": spread,
            "score": round(score, 3),
            "category": cat,
            "definition": definitions.get(term, ""),
            "pids": pids[term][:8],
            "sections": sorted(s for s in sections[term] if s)[:8],
        })

    # Remove dominated substrings: if "attention" and "self attention" both appear,
    # keep the longer phrase when it has the same or greater count.
    scored.sort(key=lambda r: (r["score"], len(r["source"])), reverse=True)
    kept = []
    for row in scored:
        low = row["source"]
        dominated = False
        for other in kept:
            high = other["source"]
            if low != high and re.search(r"(?<![A-Za-z])" + re.escape(low) + r"(?![A-Za-z])", high) and other["count"] >= row["count"]:
                dominated = True
                break
        if not dominated:
            kept.append(row)
        if len(kept) >= top:
            break
    return kept


def normalize_header(row):
    mapping = {}
    for key, val in row.items():
        k = (key or "").strip().lower()
        if k in {"source", "term", "原文", "术语", "src"}:
            mapping["source"] = (val or "").strip()
        elif k in {"target", "translation", "译文", "译名", "tgt"}:
            mapping["target"] = (val or "").strip()
        elif k in {"aliases", "alias", "同义译名", "备选译名"}:
            mapping["aliases"] = (val or "").strip()
        elif k in {"category", "type", "类别", "类型"}:
            mapping["category"] = (val or "").strip()
        elif k in {"locked", "lock", "锁定", "必须一致"}:
            mapping["locked"] = (val or "").strip()
        elif k in {"notes", "note", "备注", "说明"}:
            mapping["notes"] = (val or "").strip()
        else:
            mapping[key] = (val or "").strip() if isinstance(val, str) else val
    return mapping


def load_glossary(path):
    path = Path(path)
    rows = []
    if not path.exists():
        return rows
    if path.suffix.lower() == ".json":
        data = common.read_json(path)
        if isinstance(data, dict):
            data = data.get("terms") or data.get("glossary") or []
        for item in data:
            if isinstance(item, str):
                rows.append({"source": item, "target": "", "aliases": "", "category": "term", "locked": "true", "notes": ""})
            elif isinstance(item, dict):
                rows.append(normalize_header(item))
    else:
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for raw in reader:
                rows.append(normalize_header(raw))
    cleaned = []
    seen = set()
    for row in rows:
        source = (row.get("source") or "").strip()
        if not source:
            continue
        key = source.lower()
        if key in seen:
            continue
        seen.add(key)
        locked = str(row.get("locked", "true")).strip().lower()
        row["locked"] = locked not in {"false", "0", "no", "n", "否", "不锁定"}
        row["source"] = source
        row["target"] = (row.get("target") or "").strip()
        row["aliases"] = (row.get("aliases") or "").strip()
        row["category"] = (row.get("category") or "term").strip()
        row["notes"] = (row.get("notes") or "").strip()
        cleaned.append(row)
    return cleaned


def write_glossary(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["source", "target", "aliases", "category", "locked", "notes"]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "source": row.get("source", ""),
                "target": row.get("target", ""),
                "aliases": row.get("aliases", ""),
                "category": row.get("category", "term"),
                "locked": "true" if row.get("locked", True) else "false",
                "notes": row.get("notes", ""),
            })


def source_occurrences(text, term):
    if not text or not term:
        return 0
    if common.cjk_ratio(term) > 0.2:
        return text.count(term)
    escaped = re.escape(term).replace(r"\ ", r"\s+")
    if not re.search(r"[A-Za-z]$", term):
        suffix = ""
    else:
        suffix = r"(?:s|es)?" if not term.lower().endswith("s") else ""
    pattern = r"(?<![A-Za-z0-9])" + escaped + suffix + r"(?![A-Za-z0-9])"
    return len(re.findall(pattern, text, re.I))


def target_present(text, row):
    targets = [t.strip() for t in (row.get("target", "") + "|" + row.get("aliases", "")).split("|") if t.strip()]
    if not targets:
        return None
    for t in targets:
        if common.cjk_ratio(t) > 0.2:
            if t in text:
                return t
        else:
            suffix = r"(?:s|es)?" if re.search(r"[A-Za-z]$", t) and not t.lower().endswith("s") else ""
            if re.search(r"(?<![A-Za-z0-9])" + re.escape(t) + suffix + r"(?![A-Za-z0-9])", text, re.I):
                return t
    return None


def cmd_candidates(args):
    paragraphs = read_paragraphs(args.paragraphs)
    cands = extract_candidates(paragraphs, top=args.top, min_count=args.min_count)
    payload = {
        "source": str(args.paragraphs),
        "paragraph_count": len(paragraphs),
        "candidate_count": len(cands),
        "candidates": cands,
        "note": "Candidates are untranslated. Review them and write glossary.csv with source,target,aliases,category,locked,notes.",
    }
    common.write_json(args.out, payload)
    print(f"candidates: {len(cands)} -> {args.out}")
    for row in cands[:args.show]:
        defn = f" = {row['definition']}" if row.get("definition") else ""
        print(f"  {row['source']}{defn}  (count={row['count']}, sections={row['section_count']}, score={row['score']})")


def cmd_template(args):
    cands = common.read_json(args.candidates)
    rows = []
    for item in cands.get("candidates", []):
        rows.append({
            "source": item["source"],
            "target": "",
            "aliases": "",
            "category": item.get("category", "term"),
            "locked": "true" if item.get("count", 0) >= args.lock_min_count else "false",
            "notes": (item.get("definition") or "")[:120],
        })
    write_glossary(args.out, rows)
    print(f"template: {len(rows)} rows -> {args.out} (fill target; empty targets are reported by check)")


def cmd_check(args):
    rows = load_glossary(args.glossary)
    problems = []
    warnings = []
    if not rows:
        problems.append("glossary is empty or missing")
    for i, row in enumerate(rows, 2):
        if not row.get("target") and row.get("locked"):
            problems.append(f"line {i}: locked term '{row['source']}' has no target")
        if row.get("locked") and not row.get("target") and not row.get("aliases"):
            warnings.append(f"line {i}: '{row['source']}' locked but has no target/alias")
    result = {
        "glossary": str(args.glossary),
        "terms": len(rows),
        "locked": sum(1 for r in rows if r.get("locked")),
        "problems": problems,
        "warnings": warnings,
    }
    if args.paragraphs and args.translations:
        paragraphs = {p["pid"]: p for p in read_paragraphs(args.paragraphs)}
        targets = {}
        tdir = Path(args.translations)
        files = [tdir] if tdir.is_file() else sorted(tdir.glob("*.jsonl"))
        for file in files:
            for row in common.read_jsonl(file):
                if row.get("pid") and row.get("target") is not None:
                    targets[row["pid"]] = str(row["target"])
        missing = []
        coverage = []
        for row in rows:
            if not row.get("target") and not row.get("aliases"):
                continue
            occ = []
            for pid, p in paragraphs.items():
                n = source_occurrences(p.get("text", ""), row["source"])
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
                    miss.append({"pid": pid, "count": n, "target_excerpt": target[:160]})
            coverage.append({
                "source": row["source"],
                "target": row.get("target"),
                "occurrences": sum(n for _, n in occ),
                "paragraphs": len(occ),
                "missing": miss,
            })
            if miss:
                missing.append({"source": row["source"], "target": row.get("target"), "missing_count": len(miss), "examples": miss[:5]})
        result["term_coverage"] = coverage
        result["missing_locked_terms"] = missing
        result["missing_term_paragraphs"] = sum(m["missing_count"] for m in missing)
    common.write_json(args.out, result)
    print(f"glossary: {result['terms']} terms, {result['locked']} locked")
    for p in problems:
        print("ERROR: " + p)
    for w in warnings:
        print("WARNING: " + w)
    if "missing_locked_terms" in result:
        print(f"locked-term missing paragraphs: {result['missing_term_paragraphs']}")
        for m in result["missing_locked_terms"][:10]:
            print(f"  {m['source']} -> {m['target']}: missing in {m['missing_count']} paragraph(s), e.g. {m['examples'][0]['pid']}")
    if problems:
        return 2
    return 0


def cmd_merge_seed(args):
    user = load_glossary(args.glossary) if Path(args.glossary).exists() else []
    seed = load_glossary(args.seed) if Path(args.seed).exists() else []
    by_source = {r["source"].lower(): r for r in seed}
    for row in user:
        by_source[row["source"].lower()] = row
    merged = list(by_source.values())
    write_glossary(args.out, merged)
    print(f"merged: {len(seed)} seed + {len(user)} user -> {len(merged)} rows at {args.out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("candidates")
    p.add_argument("--paragraphs", default="/app/work/paragraphs.jsonl")
    p.add_argument("--out", default="/app/work/glossary_candidates.json")
    p.add_argument("--top", type=int, default=80)
    p.add_argument("--min-count", type=int, default=2)
    p.add_argument("--show", type=int, default=30)
    p.set_defaults(func=cmd_candidates)

    p = sub.add_parser("template")
    p.add_argument("--candidates", default="/app/work/glossary_candidates.json")
    p.add_argument("--out", default="/app/work/glossary.csv")
    p.add_argument("--lock-min-count", type=int, default=3)
    p.set_defaults(func=cmd_template)

    p = sub.add_parser("check")
    p.add_argument("--glossary", default="/app/work/glossary.csv")
    p.add_argument("--paragraphs")
    p.add_argument("--translations")
    p.add_argument("--out", default="/app/work/glossary_check.json")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("merge-seed")
    p.add_argument("--glossary", default="/app/work/glossary.csv")
    p.add_argument("--seed", default=str(Path(__file__).resolve().parent.parent / "assets" / "glossary-seed.csv"))
    p.add_argument("--out", default="/app/work/glossary_merged.csv")
    p.set_defaults(func=cmd_merge_seed)

    args = ap.parse_args()
    sys.exit(args.func(args) or 0)


if __name__ == "__main__":
    main()
