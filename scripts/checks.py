#!/usr/bin/env python3
"""Mechanical translation checks shared by check_chunk.py and verify.py."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common
from glossary import source_occurrences, target_present

NUMBER_RE = re.compile(
    r"(?<![\w.])([-+]?(?:(?:\d{1,3}(?:,\d{3})+)|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?)(?:\s?([%‰]))?"
)
CITATION_PATTERNS = [
    re.compile(r"\[[0-9][0-9,\s–—\-]*\]"),
    re.compile(r"[（(](?:[A-Z][A-Za-z'\-]+(?:\s+(?:et\s+al\.?|and|&)\s+[A-Z][A-Za-z'\-]+)?),?\s*(?:19|20)\d{2}[a-z]?(?:;\s*[^）)]{0,80})?[）)]"),
    re.compile(r"[（(][^）)]{0,80}(?:19|20)\d{2}[a-z]?[^）)]{0,40}[）)]"),
    re.compile(r"\\cite\{[^}]+\}"),
    re.compile(r"\\(?:ref|eqref|autoref|cref)\{[^}]+\}"),
    re.compile(r"\^\s*\{?\d+\}?"),
]
FORMULA_PATTERNS = [
    re.compile(r"\$[^$\n]+\$"),
    re.compile(r"\\\([^\)\n]+\\\)"),
    re.compile(r"\\\[[^\]]+\\\]"),
    re.compile(r"\\begin\{(?:equation|align|gather|array)\*?\}.*?\\end\{(?:equation|align|gather|array)\*?\}", re.S),
]
FIGREF_RE = re.compile(
    r"\b(?:Fig(?:ure)?\.?|Table|Tab\.?|Scheme|Chart|Extended\s+Data\s+Fig(?:ure)?\.?|Supplementary\s+Fig(?:ure)?\.?)\s*[0-9IVX]+[A-Za-z]?|图\s*\d+|表\s*\d+",
    re.I,
)
EQREF_RE = re.compile(r"\b(?:Eq\.?|Equation)\s*\(?\d+[a-z]?\)?", re.I)
UNIT_RE = re.compile(
    r"(?<=\d)\s?(?:%|‰|°C|°F|K|eV|meV|keV|GeV|TeV|nm|µm|μm|mm|cm|km|m|mL|ml|µL|μL|L|mg|µg|μg|g|kg|ng|pg|"
    r"mol|mmol|µmol|μmol|nmol|M|mM|µM|μM|nM|pM|Pa|kPa|MPa|GPa|bar|atm|Torr|"
    r"h|hr|min|s|ms|µs|μs|ns|ps|Hz|kHz|MHz|GHz|THz|W|kW|MW|J|kJ|MJ|V|mV|A|mA|"
    r"Da|kDa|kbp|bp|kb|Mb|Gb|cfu|CFU|ppm|ppb|wt%|at%|vol%|rpm|g/L|mg/L|µg/mL|μg/mL)(?![A-Za-z])"
)

NEGATION_EN = {
    "not", "no", "never", "none", "neither", "nor", "without", "cannot", "can't", "don't", "doesn't",
    "didn't", "isn't", "aren't", "wasn't", "weren't", "fail", "fails", "failed", "failure",
    "absence", "absent", "lack", "lacks", "lacking", "exclude", "excluded", "except", "only",
    "solely", "merely", "unable", "unlikely", "rather than", "instead of", "free of", "no longer",
}
NEGATION_ZH_SOURCE = [
    "不", "未", "无", "非", "没", "没有", "不能", "无法", "并非", "缺乏", "缺", "除", "仅", "只",
    "排除", "以外", "而不是", "代替", "未发现", "未见", "阴性", "不曾", "从未", "免于", "不含",
]
# Target-side cues avoid common non-negation compounds (不同, 未来, 非常, 无论).
NEGATION_ZH_TARGET = [
    "不是", "不会", "不能", "不可", "不具", "不符", "不存", "不影", "不增", "不显", "不超", "不低",
    "不高", "不易", "不得", "不应", "不适", "不允许", "不接受", "不改变", "不一致", "不确定",
    "不清楚", "不明确", "不显著", "不明显", "不充分", "不适用", "不满足", "不符合",
    "不完整", "不足", "无法", "尚未", "未能", "未发现", "未见", "未达到", "未报告",
    "未测试", "未经", "未观察到", "没有", "无明显", "无显著", "无差异", "无效", "缺乏", "缺少",
    "排除", "除外", "除此之外", "仅", "只", "而非", "而不是", "以外", "而非",
]
HEDGE_EN = {
    "may", "might", "could", "suggest", "suggests", "suggested", "indicate", "indicates", "indicated",
    "likely", "probably", "possibly", "approximately", "about", "around", "up to", "at least",
    "at most", "within", "under", "except", "only", "respectively", "consistent with",
    "associated with", "tend to", "appears to", "seems to", "roughly", "nearly", "up to",
}
HEDGE_ZH = [
    "可能", "或许", "也许", "提示", "表明", "显示", "约", "大约", "左右", "至多", "至少", "以内",
    "以下", "条件下", "范围内", "仅", "分别", "一致", "相关", "倾向于", "似乎", "大致",
    "接近", "不超过", "超过", "不多于", "不少于",
]


def canonical_number(raw):
    s = raw.replace(",", "").replace(" ", "").replace("−", "-").replace("–", "-")
    s = s.lstrip("+")
    try:
        if "e" in s.lower():
            return "num:" + format(float(s), ".12g")
        if "." in s:
            return "num:" + format(float(s), ".12g")
        return "num:" + str(int(s))
    except Exception:
        return "num:" + s


def extract_numbers(text):
    out = Counter()
    units = Counter()
    for m in NUMBER_RE.finditer(text or ""):
        raw = m.group(1)
        pct = m.group(2)
        out[canonical_number(raw) + (pct or "")] += 1
    for m in UNIT_RE.finditer(text or ""):
        units[m.group(0).strip()] += 1
    return out, units


def normalize_citation(token):
    token = token.replace("（", "(").replace("）", ")").replace("，", ",").replace("；", ";")
    token = token.replace("［", "[").replace("］", "]").replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", "", token)


def extract_citations(text):
    out = Counter()
    for pat in CITATION_PATTERNS:
        for m in pat.finditer(text or ""):
            out[normalize_citation(m.group(0))] += 1
    return out


def extract_formulas(text):
    out = Counter()
    for pat in FORMULA_PATTERNS:
        for m in pat.finditer(text or ""):
            out[m.group(0)] += 1
    return out


def extract_refs(text):
    out = Counter()
    for m in FIGREF_RE.finditer(text or ""):
        out[re.sub(r"\s+", "", m.group(0)).lower()] += 1
    for m in EQREF_RE.finditer(text or ""):
        out[re.sub(r"\s+", "", m.group(0)).lower()] += 1
    return out


def _cue_match(cue, text):
    """Word-boundary match for Latin cues, substring match for CJK cues."""
    cue = cue.strip()
    if not cue:
        return False
    if common.cjk_ratio(cue) > 0.2:
        return cue in text
    return re.search(r"(?<![A-Za-z])" + re.escape(cue) + r"(?![A-Za-z])", text, re.I) is not None


def has_any(text, cues):
    return any(_cue_match(c, text or "") for c in cues)


def add(flags, severity, code, message, source="", target="", **details):
    flags.append({
        "severity": severity,
        "code": code,
        "message": message,
        "source_excerpt": (source or "")[:220],
        "target_excerpt": (target or "")[:220],
        **details,
    })


def check_paragraph(p, target, glossary=None, target_lang="zh", source_lang="en"):
    """Return a list of flags for one paragraph."""
    flags = []
    source = p.get("text") or ""
    target = "" if target is None else str(target)
    pid = p.get("pid")
    if target_lang == "auto":
        detected = common.detect_lang(target)
        target_lang = detected if detected in {"zh", "en"} else "zh"
    if not target.strip():
        add(flags, "critical", "empty_target", "target is empty", source, target, pid=pid)
        return flags
    if target.strip() == source.strip():
        add(flags, "critical", "untranslated_identical", "target is identical to source", source, target, pid=pid)
    elif common.detect_lang(target) == "zh" and common.latin_word_ratio(target) > 0.55 and len(target) > 60:
        add(flags, "warning", "mostly_latin", "target is still mostly Latin text", source, target, pid=pid)
    if target_lang == "zh" and len(source) > 40 and len(target) < 0.22 * len(source):
        add(flags, "warning", "short_target", "target is much shorter than source; possible omission", source, target, pid=pid)

    s_nums, s_units = extract_numbers(source)
    t_nums, t_units = extract_numbers(target)
    missing_nums = s_nums - t_nums
    extra_nums = t_nums - s_nums
    if missing_nums:
        add(flags, "critical", "number_missing", "source numbers missing from target: " + ", ".join(list(missing_nums)[:8]), source, target, pid=pid, numbers=list(missing_nums)[:20])
    if extra_nums:
        add(flags, "warning", "number_extra", "target has numbers absent from source: " + ", ".join(list(extra_nums)[:8]), source, target, pid=pid, numbers=list(extra_nums)[:20])
    missing_units = s_units - t_units
    if missing_units:
        add(flags, "critical", "unit_missing", "units missing from target: " + ", ".join(list(missing_units)[:8]), source, target, pid=pid, units=list(missing_units)[:20])

    s_cit = extract_citations(source)
    t_cit = extract_citations(target)
    missing_cit = s_cit - t_cit
    if missing_cit:
        add(flags, "critical", "citation_missing", "citation markers missing from target: " + ", ".join(list(missing_cit)[:8]), source, target, pid=pid, citations=list(missing_cit)[:20])

    s_eq = extract_formulas(source)
    t_eq = extract_formulas(target)
    missing_eq = s_eq - t_eq
    if missing_eq:
        severity = "warning" if any("�" in k or "□" in k for k in missing_eq) else "critical"
        add(flags, severity, "formula_changed", "formula token missing or changed: " + ", ".join(list(missing_eq)[:5]), source, target, pid=pid, formulas=list(missing_eq)[:10])

    s_ref = extract_refs(source)
    t_ref = extract_refs(target)
    missing_ref = s_ref - t_ref
    if missing_ref:
        add(flags, "critical", "crossref_missing", "figure/table/equation references missing: " + ", ".join(list(missing_ref)[:8]), source, target, pid=pid, refs=list(missing_ref)[:20])

    src_neg = has_any(source, NEGATION_EN) or has_any(source, NEGATION_ZH_SOURCE)
    tgt_neg = has_any(target, NEGATION_ZH_TARGET) or has_any(target, NEGATION_EN)
    if src_neg and not tgt_neg:
        add(flags, "critical", "negation_missing", "source carries negation/restriction but target has no negation cue", source, target, pid=pid)
    elif tgt_neg and not src_neg:
        add(flags, "warning", "negation_added", "target has a negation cue absent from source; verify it is intended", source, target, pid=pid)

    src_hedge = has_any(source, HEDGE_EN) or has_any(source, HEDGE_ZH)
    tgt_hedge = has_any(target, HEDGE_ZH) or has_any(target, HEDGE_EN)
    if src_hedge and not tgt_hedge:
        add(flags, "warning", "hedge_missing", "source hedge/limit cue has no obvious target counterpart", source, target, pid=pid)

    if glossary:
        for row in glossary:
            n = source_occurrences(source, row.get("source", ""))
            if not n:
                continue
            if target_present(target, row) is None:
                sev = "critical" if row.get("locked") else "warning"
                add(flags, sev, "term_missing", f"locked term '{row['source']}' requires target '{row.get('target') or row.get('aliases')}'", source, target, pid=pid, term=row.get("source"), expected=row.get("target"))

    if target_lang == "zh":
        if re.search(r"[.!?]\s", source) and not re.search(r"[。！？；]", target):
            add(flags, "warning", "sentence_punctuation", "target has no Chinese sentence punctuation", source, target, pid=pid)
    if re.search(r"[\uE000-\uF8FF\uFFFD]", source):
        add(flags, "warning", "source_garbled", "source contains private-use or replacement characters; verify the affected formula/text", source, target, pid=pid)
    return flags


def summarize(flags):
    out = Counter()
    for f in flags:
        out[f["severity"]] += 1
    return dict(out)
