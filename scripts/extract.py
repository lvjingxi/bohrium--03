#!/usr/bin/env python3
"""Extract material files into paragraph records with page and bbox provenance.

Supported: PDF (PyMuPDF / pdfplumber / pypdf / pdftotext / OCR), DOCX, PPTX,
LaTeX, Markdown, HTML and plain text. The output is deliberately conservative:
if a page cannot be read, it is reported as unreadable instead of guessed.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common

TERMINAL = tuple(".!?:;。！？：；”’)\"]")
CAPTION_RE = re.compile(r"^\s*(?:Fig(?:ure)?\.?|Table|Scheme|Chart|Extended Data Fig(?:ure)?\.?|Supplementary Fig(?:ure)?\.?|图|表)\s*[0-9IVX]+", re.I)
REF_HEADING_RE = re.compile(r"^\s*(?:\d+\.?\s*)?(?:References|Bibliography|参考文献|参考资料)\s*$", re.I)
HEADING_NUM_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?|[IVX]+\.?|[A-Z]\.)\s+\S")
PAGE_NUM_RE = re.compile(r"^\s*(?:page\s*)?[-–—]?\s*\d{1,4}\s*[-–—]?\s*$", re.I)
SECTION_WORD_RE = re.compile(
    r"^(?:Abstract|Introduction|Background|Related Work|Methods?|Materials and Methods|Results|Discussion|Conclusions?|"
    r"References|Bibliography|Appendix|Supplementary(?: Material)?|摘要|引言|前言|方法|结果|讨论|结论|参考文献|附录|补充材料)"
    r"(?:\s*[:：].{0,80})?$",
    re.I,
)
MATH_CHARS = set("=+−-×÷∑∫√≈≠≤≥∞∂∇αβγδεζηθικλμνξπρστυφχψωΓΔΘΛΞΠΣΦΨΩ±∓∝∈∉⊂⊃∪∩→←↔⟨⟩")


def clean_text(text):
    text = common.dehyphenate(text)
    text = text.replace("\u00ad", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def is_terminal(text):
    text = text.rstrip()
    return bool(text) and (text[-1] in TERMINAL or text.endswith("et al.") or text.endswith("etc."))


def classify(text, font=None, page=None, first_page=False, in_refs=False, body_size=0):
    text = text.strip()
    if not text:
        return "empty"
    if re.match(r"^arXiv:\d{4}\.\d{4,5}v\d+", text):
        return "header"
    if re.search(r"Permission to make digital|Provided proper attribution|hereby grants permission", text, re.I):
        return "front_matter"
    if re.search(r"^\d+(?:st|nd|rd|th)\s+Conference on\b", text, re.I):
        return "front_matter"
    if re.match(r"^[∗*†‡]", text) and re.search(r"Equal contribution|Corresponding author|These authors|contributed equally", text, re.I):
        return "footnote"
    if body_size and font and font.get("size") and font["size"] < body_size * 0.86 and page is not None and len(text) < 800:
        return "footnote"
    if CAPTION_RE.match(text):
        return "caption"
    if REF_HEADING_RE.match(text):
        return "heading"
    size = (font or {}).get("size") or 0
    bold = (font or {}).get("bold") or False
    if first_page and page == 1 and size >= 14 and len(text) < 300:
        return "title"
    if HEADING_NUM_RE.match(text) and len(text) < 200 and not is_terminal(text):
        return "heading"
    if bold and len(text) < 160 and not is_terminal(text):
        return "heading"
    if size >= 13 and len(text) < 200 and not is_terminal(text):
        return "heading"
    if in_refs:
        return "reference"
    if len(text) < 500 and len(re.findall(r"\b(?:Invariant|No|Yes|Dataset|Weight|Batch|Layer)\b", text)) >= 3:
        return "table"
    digits = sum(ch.isdigit() for ch in text)
    if len(text) > 40 and digits / max(1, len(text)) > 0.18 and ("\t" in text or text.count("  ") >= 2):
        return "table"
    if len(text) < 220:
        math = sum(ch in MATH_CHARS for ch in text)
        latin = len(re.findall(r"[A-Za-z]", text))
        if math >= 2 and math / max(1, len(text)) > 0.03 and latin > 0:
            if re.search(r"\(\d+[a-z]?\)\s*$", text) or math >= 3:
                return "equation"
    return "body"


def formula_like_text(text):
    """Heuristic for a standalone or fragmented mathematical block."""
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", text or "").strip()
    if not s or len(s) > 280:
        return False
    letters = sum(ch.isalpha() for ch in s)
    math = sum(ch in MATH_CHARS for ch in s)
    has_control = bool(re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text or ""))
    if re.search(r"[=≈≤≥∑∫√±∓∂∇]", s):
        if len(s) < 180 or letters < 35:
            return True
    if math >= 2 and math / max(1, len(s)) > 0.035:
        return True
    if len(s) < 90 and letters < 28 and (math >= 1 or has_control):
        return True
    if re.fullmatch(r"[A-Za-z]\s*[A-Za-z]?", s):
        return True
    if re.fullmatch(r"[A-Z]\s*[Xx]", s):
        return True
    if re.fullmatch(r"[a-z]\s*=\s*\d+", s):
        return True
    tokens = s.split()
    if len(tokens) <= 8 and all(len(t) <= 2 for t in tokens) and any(t.isdigit() or t == "=" for t in tokens):
        return True
    if len(s) < 22 and re.search(r"[A-Za-z]\s*[\(（]", s) and "P (" in s + " ":
        return True
    return False


def merge_formula_clusters(blocks):
    """Merge adjacent fragments of one display equation into a single block."""
    out = []
    for b in blocks:
        b["_formula"] = formula_like_text(b.get("text", ""))
        if out and b["_formula"] and out[-1].get("_formula"):
            prev = out[-1]
            overlap_y = min(prev["bbox"][3], b["bbox"][3]) - max(prev["bbox"][1], b["bbox"][1])
            gap_y = b["bbox"][1] - prev["bbox"][3]
            near_x = b["bbox"][0] <= prev["bbox"][2] + 60
            if overlap_y > -8 or gap_y < 14:
                if near_x:
                    parts = [prev["text"], b["text"]]
                    prev["text"] = " ".join(p for p in parts if p)
                    prev["bbox"] = [
                        min(prev["bbox"][0], b["bbox"][0]), min(prev["bbox"][1], b["bbox"][1]),
                        max(prev["bbox"][2], b["bbox"][2]), max(prev["bbox"][3], b["bbox"][3]),
                    ]
                    continue
        out.append(b)
    return out


def mark_table_regions(blocks):
    """Group the cell blocks following a 'Table N:' caption into one table record."""
    out = []
    i = 0
    while i < len(blocks):
        b = blocks[i]
        text = b.get("text", "").strip()
        if re.match(r"^Table\s*[0-9IVX]+[:.]", text, re.I) and len(text) < 400:
            out.append(b)
            j = i + 1
            cells = []
            while j < len(blocks):
                nb = blocks[j]
                nt = nb.get("text", "").strip()
                if not nt:
                    j += 1
                    continue
                if re.match(r"^(?:Table|Figure|Fig\.)\s*[0-9IVX]+[:.]", nt, re.I):
                    break
                if len(nt) > 220 and is_terminal(nt):
                    break
                if SECTION_WORD_RE.match(nt) and len(nt) < 80:
                    break
                cells.append(nb)
                j += 1
            if len(cells) >= 3:
                merged = {
                    "text": "\n".join(c["text"] for c in cells),
                    "bbox": [
                        min(c["bbox"][0] for c in cells), min(c["bbox"][1] for c in cells),
                        max(c["bbox"][2] for c in cells), max(c["bbox"][3] for c in cells),
                    ],
                    "font": cells[0].get("font") or {},
                    "_table": True,
                    "_table_cells": [c["text"] for c in cells],
                }
                out.append(merged)
                i = j
                continue
        out.append(b)
        i += 1
    return out


def page_column_blocks(blocks, page_width):
    """Order blocks for one page, handling a two-column layout.

    A block whose x-range straddles the page midpoint is treated as full-width and
    acts as a reading-order separator. Each block gets (segment, column, y0, x0).
    """
    mid = page_width / 2.0
    text_blocks = [b for b in blocks if b.get("text", "").strip()]
    if not text_blocks:
        return []
    wide = sum(1 for b in text_blocks if (b["bbox"][2] - b["bbox"][0]) > page_width * 0.5)
    if wide >= max(1, len(text_blocks) * 0.5):
        # Single-column layout: y-order is the reading order, including narrow headings.
        return sorted(text_blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))
    full = [b for b in text_blocks if b["bbox"][0] < mid - 8 and b["bbox"][2] > mid + 8]
    full_sorted = sorted(full, key=lambda b: (b["bbox"][1], b["bbox"][0]))

    def segment_of(block):
        y0 = block["bbox"][1]
        return sum(1 for f in full_sorted if f["bbox"][3] <= y0 + 1 and f is not block)

    for b in text_blocks:
        x0, _, x1, _ = b["bbox"]
        if b in full:
            b["_col"] = -1
        elif x1 <= mid + 8:
            b["_col"] = 0
        elif x0 >= mid - 8:
            b["_col"] = 1
        else:
            b["_col"] = 0 if (x0 + x1) / 2 < mid else 1
        b["_seg"] = segment_of(b)
    return sorted(text_blocks, key=lambda b: (b["_seg"], b["_col"], b["bbox"][1], b["bbox"][0]))


def _block_from_fitz(raw, page_number, page_width, page_height):
    lines = []
    sizes = []
    bold_chars = 0
    italic_chars = 0
    total_chars = 0
    for line in raw.get("lines", []):
        parts = []
        for span in line.get("spans", []):
            t = span.get("text", "")
            if not t:
                continue
            parts.append(t)
            size = float(span.get("size") or 0)
            sizes.append(size)
            n = len(t)
            total_chars += n
            flags = int(span.get("flags") or 0)
            if flags & 16:
                bold_chars += n
            if flags & 2:
                italic_chars += n
        text = "".join(parts).strip()
        if text:
            lines.append((text, line.get("bbox") or raw.get("bbox")))
    if not lines:
        return None
    text = clean_text("\n".join(t for t, _ in lines))
    if not text:
        return None
    sizes_sorted = sorted(sizes)
    median_size = sizes_sorted[len(sizes_sorted) // 2] if sizes_sorted else 0
    bbox = list(raw.get("bbox") or [0, 0, page_width, page_height])
    return {
        "text": text,
        "bbox": bbox,
        "font": {
            "size": round(median_size, 2),
            "bold": bold_chars > max(1, total_chars * 0.5),
            "italic": italic_chars > max(1, total_chars * 0.5),
        },
    }


def extract_pdf_fitz(path, args, source_id):
    try:
        import fitz  # PyMuPDF
    except Exception:
        return None
    doc = fitz.open(path)
    pages = []
    images = []
    removed_running = []
    body_sizes = []
    warnings = []

    page_count = doc.page_count
    max_pages = args.max_pages if args.max_pages and args.max_pages > 0 else page_count

    raw_pages = []
    for pno in range(min(page_count, max_pages)):
        page = doc[pno]
        rect = page.rect
        width, height = float(rect.width), float(rect.height)
        data = page.get_text("dict")
        blocks = []
        for raw in data.get("blocks", []):
            if raw.get("type") == 0:
                b = _block_from_fitz(raw, pno + 1, width, height)
                if b:
                    blocks.append(b)
            elif raw.get("type") == 1:
                bbox = list(raw.get("bbox") or [0, 0, width, height])
                area = max(0.0, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
                if area > width * height * 0.01:
                    images.append({"page": pno + 1, "bbox": bbox, "area_ratio": round(area / (width * height), 4)})
        ordered = page_column_blocks(blocks, width)
        ordered = mark_table_regions(ordered)
        ordered = merge_formula_clusters(ordered)
        for b in ordered:
            body_sizes.append(b["font"]["size"])
        raw_pages.append({"page": pno + 1, "width": width, "height": height, "blocks": ordered, "text_chars": sum(len(b["text"]) for b in blocks)})

    body_size = 0
    if body_sizes:
        ss = sorted(body_sizes)
        body_size = ss[len(ss) // 2]

    # Running headers/footers: repeated near the top/bottom edge.
    edge_texts = {}
    for p in raw_pages:
        for b in p["blocks"]:
            y0, y1 = b["bbox"][1], b["bbox"][3]
            if y0 < p["height"] * 0.08 or y1 > p["height"] * 0.92:
                key = re.sub(r"\d+", "#", b["text"].strip().lower())
                if len(key) <= 120:
                    edge_texts.setdefault(key, []).append((p["page"], b["text"]))
    running_keys = {
        key for key, rows in edge_texts.items()
        if len({r[0] for r in rows}) >= max(2, int(len(raw_pages) * 0.3 + 0.999))
        or (PAGE_NUM_RE.match(rows[0][1]) and len(rows) >= 2)
    }

    section = ""
    in_refs = False
    ordinal = 0
    prev = None
    for p in raw_pages:
        for b in p["blocks"]:
            text = b["text"]
            key = re.sub(r"\d+", "#", text.strip().lower())
            if key in running_keys and (b["bbox"][1] < p["height"] * 0.08 or b["bbox"][3] > p["height"] * 0.92):
                removed_running.append({"page": p["page"], "text": text[:120]})
                continue
            if PAGE_NUM_RE.match(text):
                removed_running.append({"page": p["page"], "text": text[:120]})
                continue
            first = p["page"] == 1 and not pages
            kind = classify(text, b["font"], p["page"], first_page=True, in_refs=in_refs, body_size=body_size)
            if b.get("_table"):
                kind = "table"
            if b.get("_formula") and kind not in {"heading", "caption", "reference", "table", "title"}:
                kind = "equation"
            if (p["page"] == 1 and kind == "body" and not section
                    and ("@" in text or re.search(r"\b(?:University|Institute|Department|Inc\.|Ltd\.|Corporation)\b", text))):
                kind = "front_matter"
            if kind == "heading":
                section = re.sub(r"^\s*(?:\d+(?:\.\d+)*\.?|[IVX]+\.?|[A-Z]\.)\s*", "", text).strip()
                if REF_HEADING_RE.match(text):
                    in_refs = True
                    section = "References"
                else:
                    in_refs = False
            if in_refs and kind not in {"heading", "reference"}:
                kind = "reference"
            # Conservative continuation merge across page/column boundaries.
            if (prev and kind == "body" and prev["kind"] == "body" and not is_terminal(prev["text"])
                    and re.match(r"^[a-z(]", text) and p["page"] <= prev.get("page_end", 0) + 1):
                prev_text = prev["text"].rstrip()
                if prev_text.endswith(("-", "‐", "‑")):
                    merged = prev_text[:-1] + text.lstrip()
                else:
                    merged = prev_text + " " + text
                prev["text"] = clean_text(merged)
                prev["spans"].append({"page": p["page"], "bbox": b["bbox"], "char_count": len(text)})
                prev["page_end"] = p["page"]
                prev["continued"] = True
                prev["char_count"] = len(prev["text"])
                continue
            ordinal += 1
            rec = {
                "pid": f"{source_id}-p{p['page']:03d}-b{ordinal:04d}",
                "source_id": source_id,
                "ordinal": ordinal,
                "page": p["page"],
                "page_end": p["page"],
                "bbox": [round(x, 2) for x in b["bbox"]],
                "kind": kind,
                "section": section,
                "text": text,
                "char_count": len(text),
                "font": b["font"],
                "continued": False,
                "extraction": "pymupdf",
                "ocr": False,
                "spans": [{"page": p["page"], "bbox": [round(x, 2) for x in b["bbox"]], "char_count": len(text)}],
            }
            if b.get("_table"):
                rec["table_lines"] = len(b.get("_table_cells") or [])
                rec["table_structure"] = "flattened_grid"
            pages.append(rec)
            prev = rec

    # OCR pages with no usable text layer.
    ocr_pages = []
    for p in raw_pages:
        if p["text_chars"] >= 40 or args.ocr == "never":
            continue
        ocr_text = None
        try:
            pix = doc[p["page"] - 1].get_pixmap(dpi=args.dpi)
            img_path = Path(args.work) / "figures" / f"{source_id}-page-{p['page']:03d}.png"
            img_path.parent.mkdir(parents=True, exist_ok=True)
            pix.save(str(img_path))
            ocr_text = run_ocr_image(str(img_path))
        except Exception as exc:
            warnings.append(f"page {p['page']}: OCR failed: {exc}")
        if ocr_text:
            ocr_pages.append(p["page"])
            ordinal += 1
            rec = {
                "pid": f"{source_id}-p{p['page']:03d}-b{ordinal:04d}",
                "source_id": source_id,
                "ordinal": ordinal,
                "page": p["page"],
                "page_end": p["page"],
                "bbox": [0, 0, p["width"], p["height"]],
                "kind": "body",
                "section": section,
                "text": clean_text(ocr_text),
                "char_count": len(ocr_text),
                "font": {},
                "continued": False,
                "extraction": "ocr",
                "ocr": True,
                "ocr_confidence": "unknown",
                "spans": [{"page": p["page"], "bbox": [0, 0, p["width"], p["height"]], "char_count": len(ocr_text)}],
            }
            pages.append(rec)

    unreadable = [p["page"] for p in raw_pages if p["text_chars"] < 40 and p["page"] not in ocr_pages]
    meta = {
        "source_id": source_id,
        "path": str(path),
        "kind": "pdf",
        "pages": page_count,
        "pages_read": min(page_count, max_pages),
        "extraction": "pymupdf",
        "body_font_size": round(body_size, 2),
        "images": images[:200],
        "removed_running_text": removed_running[:50],
        "ocr_pages": ocr_pages,
        "unreadable_pages": unreadable,
        "warnings": warnings,
    }
    return pages, meta


def run_ocr_image(image_path):
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
        return pytesseract.image_to_string(Image.open(image_path), lang="eng+chi_sim")
    except Exception:
        pass
    for cmd in (
        ["tesseract", image_path, "stdout", "-l", "eng+chi_sim"],
        ["tesseract", image_path, "stdout"],
    ):
        if shutil.which(cmd[0]):
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                if out.returncode == 0 and out.stdout.strip():
                    return out.stdout
            except Exception:
                continue
    return None


def extract_pdf_pdfplumber(path, args, source_id):
    try:
        import pdfplumber  # type: ignore
    except Exception:
        return None
    pages = []
    meta = {"source_id": source_id, "path": str(path), "kind": "pdf", "extraction": "pdfplumber", "images": [], "unreadable_pages": [], "warnings": []}
    with pdfplumber.open(path) as pdf:
        meta["pages"] = len(pdf.pages)
        limit = min(len(pdf.pages), args.max_pages if args.max_pages and args.max_pages > 0 else len(pdf.pages))
        ordinal = 0
        section = ""
        for pno, page in enumerate(pdf.pages[:limit], 1):
            text = page.extract_text(layout=True) or ""
            if len(text.strip()) < 40:
                meta["unreadable_pages"].append(pno)
                continue
            # Split on blank lines; pdfplumber layout keeps columns as spaces.
            chunks = [c for c in re.split(r"\n\s*\n", text) if c.strip()]
            for chunk in chunks:
                chunk = clean_text(chunk)
                if not chunk:
                    continue
                kind = classify(chunk, None, pno, first_page=True)
                if kind == "heading":
                    section = chunk[:120]
                ordinal += 1
                pages.append({
                    "pid": f"{source_id}-p{pno:03d}-b{ordinal:04d}",
                    "source_id": source_id, "ordinal": ordinal, "page": pno, "page_end": pno,
                    "bbox": [0, 0, float(page.width), float(page.height)],
                    "kind": kind, "section": section, "text": chunk, "char_count": len(chunk),
                    "font": {}, "continued": False, "extraction": "pdfplumber", "ocr": False,
                    "spans": [{"page": pno, "bbox": [0, 0, float(page.width), float(page.height)], "char_count": len(chunk)}],
                })
    return pages, meta


def extract_pdf_pypdf(path, args, source_id):
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        try:
            from PyPDF2 import PdfReader  # type: ignore
        except Exception:
            return None
    reader = PdfReader(str(path))
    pages = []
    meta = {"source_id": source_id, "path": str(path), "kind": "pdf", "extraction": "pypdf", "pages": len(reader.pages), "images": [], "unreadable_pages": [], "warnings": []}
    limit = min(len(reader.pages), args.max_pages if args.max_pages and args.max_pages > 0 else len(reader.pages))
    ordinal = 0
    for pno in range(limit):
        text = reader.pages[pno].extract_text() or ""
        if len(text.strip()) < 40:
            meta["unreadable_pages"].append(pno + 1)
            continue
        for chunk in [c for c in re.split(r"\n\s*\n", text) if c.strip()]:
            chunk = clean_text(chunk)
            ordinal += 1
            kind = classify(chunk, None, pno + 1, first_page=True)
            pages.append({
                "pid": f"{source_id}-p{pno+1:03d}-b{ordinal:04d}", "source_id": source_id,
                "ordinal": ordinal, "page": pno + 1, "page_end": pno + 1, "bbox": None,
                "kind": kind, "section": "", "text": chunk, "char_count": len(chunk),
                "font": {}, "continued": False, "extraction": "pypdf", "ocr": False,
                "spans": [{"page": pno + 1, "bbox": None, "char_count": len(chunk)}],
            })
    return pages, meta


def extract_pdf_pdftotext(path, args, source_id):
    exe = shutil.which("pdftotext")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=180)
        text = out.stdout.decode("utf-8", errors="replace")
    except Exception:
        return None
    if not text.strip():
        return None
    page_texts = text.split("\f")
    pages = []
    meta = {"source_id": source_id, "path": str(path), "kind": "pdf", "extraction": "pdftotext", "pages": len(page_texts), "images": [], "unreadable_pages": [], "warnings": []}
    limit = min(len(page_texts), args.max_pages if args.max_pages and args.max_pages > 0 else len(page_texts))
    ordinal = 0
    for pno in range(limit):
        ptext = page_texts[pno]
        if len(ptext.strip()) < 40:
            meta["unreadable_pages"].append(pno + 1)
            continue
        for chunk in [c for c in re.split(r"\n\s*\n", ptext) if c.strip()]:
            chunk = clean_text(chunk)
            if not chunk:
                continue
            ordinal += 1
            kind = classify(chunk, None, pno + 1, first_page=True)
            pages.append({
                "pid": f"{source_id}-p{pno+1:03d}-b{ordinal:04d}", "source_id": source_id,
                "ordinal": ordinal, "page": pno + 1, "page_end": pno + 1, "bbox": None,
                "kind": kind, "section": "", "text": chunk, "char_count": len(chunk),
                "font": {}, "continued": False, "extraction": "pdftotext", "ocr": False,
                "spans": [{"page": pno + 1, "bbox": None, "char_count": len(chunk)}],
            })
    return pages, meta


def extract_docx(path, args, source_id):
    try:
        import docx  # type: ignore
    except Exception:
        return None
    doc = docx.Document(str(path))
    pages = []
    ordinal = 0
    section = ""
    for para in doc.paragraphs:
        text = clean_text(para.text)
        if not text:
            continue
        style = (para.style.name or "") if para.style else ""
        kind = "heading" if style.lower().startswith("heading") or style.lower() == "title" else "body"
        if style.lower() == "title":
            kind = "title"
        if kind == "heading":
            section = text
        ordinal += 1
        pages.append({
            "pid": f"{source_id}-b{ordinal:04d}", "source_id": source_id, "ordinal": ordinal,
            "page": None, "page_end": None, "bbox": None, "kind": kind, "section": section,
            "text": text, "char_count": len(text), "font": {"style": style},
            "continued": False, "extraction": "python-docx", "ocr": False,
            "spans": [{"page": None, "bbox": None, "char_count": len(text)}],
        })
    for ti, table in enumerate(doc.tables, 1):
        rows = []
        for row in table.rows:
            rows.append(" | ".join(clean_text(cell.text) for cell in row.cells))
        text = "\n".join(rows).strip()
        if text:
            ordinal += 1
            pages.append({
                "pid": f"{source_id}-t{ti:03d}", "source_id": source_id, "ordinal": ordinal,
                "page": None, "page_end": None, "bbox": None, "kind": "table", "section": section,
                "text": text, "char_count": len(text), "font": {}, "continued": False,
                "extraction": "python-docx", "ocr": False, "table_rows": len(table.rows),
                "spans": [{"page": None, "bbox": None, "char_count": len(text)}],
            })
    meta = {"source_id": source_id, "path": str(path), "kind": "docx", "extraction": "python-docx", "pages": None, "images": [], "unreadable_pages": [], "warnings": []}
    return pages, meta


def extract_pptx(path, args, source_id):
    try:
        from pptx import Presentation  # type: ignore
    except Exception:
        return None
    prs = Presentation(str(path))
    pages = []
    ordinal = 0
    section = ""
    for si, slide in enumerate(prs.slides, 1):
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            text = clean_text(shape.text_frame.text)
            if not text:
                continue
            kind = "title" if getattr(shape, "is_placeholder", False) and "title" in str(getattr(shape, "name", "")).lower() else "body"
            if len(text) < 160 and not is_terminal(text):
                kind = "heading" if kind == "body" else kind
            if kind == "heading":
                section = text
            ordinal += 1
            pages.append({
                "pid": f"{source_id}-s{si:03d}-b{ordinal:04d}", "source_id": source_id, "ordinal": ordinal,
                "page": si, "page_end": si, "bbox": None, "kind": kind, "section": section,
                "text": text, "char_count": len(text), "font": {}, "continued": False,
                "extraction": "python-pptx", "ocr": False,
                "spans": [{"page": si, "bbox": None, "char_count": len(text)}],
            })
        for ti, shape in enumerate(slide.shapes, 1):
            if not getattr(shape, "has_table", False):
                continue
            rows = []
            for row in shape.table.rows:
                rows.append(" | ".join(clean_text(cell.text) for cell in row.cells))
            text = "\n".join(rows).strip()
            if text:
                ordinal += 1
                pages.append({
                    "pid": f"{source_id}-s{si:03d}-t{ti:03d}", "source_id": source_id, "ordinal": ordinal,
                    "page": si, "page_end": si, "bbox": None, "kind": "table", "section": section,
                    "text": text, "char_count": len(text), "font": {}, "continued": False,
                    "extraction": "python-pptx", "ocr": False, "table_rows": len(shape.table.rows),
                    "spans": [{"page": si, "bbox": None, "char_count": len(text)}],
                })
    meta = {"source_id": source_id, "path": str(path), "kind": "pptx", "extraction": "python-pptx", "pages": len(prs.slides), "images": [], "unreadable_pages": [], "warnings": []}
    return pages, meta


def split_heading_prefix(text):
    """Split a leading heading line from the body that follows it."""
    lines = text.splitlines()
    if len(lines) < 2:
        return [text]
    first = lines[0].strip()
    rest = "\n".join(lines[1:]).strip()
    if not first or not rest or len(first) > 100 or is_terminal(first):
        return [text]
    if SECTION_WORD_RE.match(first) or HEADING_NUM_RE.match(first):
        return [first, rest]
    # A short title-case line followed by prose is a heading in text exports.
    words = first.split()
    if len(words) <= 10 and first[0].isupper() and not first.endswith("."):
        return [first, rest]
    return [text]


def extract_text_file(path, args, source_id):
    ext = Path(path).suffix.lower()
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    pages = []
    ordinal = 0
    section = ""
    if ext in {".tex"}:
        text = re.sub(r"(?<!\\)%.*$", "", text, flags=re.M)
        chunks = re.split(r"\n\s*\n", text)
    elif ext in {".html", ".htm"}:
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.I | re.S)
        text = re.sub(r"<h([1-6])[^>]*>(.*?)</h\1>", lambda m: "\n\n" + "#" * int(m.group(1)) + " " + re.sub(r"<[^>]+>", "", m.group(2)) + "\n\n", text, flags=re.I | re.S)
        text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
        text = re.sub(r"</p>", "\n\n", text, flags=re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        text = html.unescape(text)
        chunks = re.split(r"\n\s*\n", text)
    else:
        chunks = re.split(r"\n\s*\n", text)
    expanded = []
    for chunk in chunks:
        chunk = clean_text(chunk)
        if not chunk:
            continue
        expanded.extend(split_heading_prefix(chunk))

    for chunk in expanded:
        chunk = clean_text(chunk)
        if not chunk:
            continue
        kind = "body"
        if chunk.startswith("#"):
            kind = "heading"
            chunk = chunk.lstrip("#").strip()
            section = chunk
        elif ext == ".tex" and re.match(r"\\(?:sub)*section\{", chunk):
            kind = "heading"
            m = re.match(r"\\(?:sub)*section\{(.*?)\}", chunk)
            if m:
                section = m.group(1)
        elif CAPTION_RE.match(chunk):
            kind = "caption"
        elif SECTION_WORD_RE.match(chunk) and len(chunk) < 120:
            kind = "heading"
            section = chunk
        elif ordinal == 0 and len(chunk) < 220 and not is_terminal(chunk):
            kind = "title"
        ordinal += 1
        page = None
        if ext == ".tex":
            # Keep a best-effort source line number as an anchor.
            page = None
        pages.append({
            "pid": f"{source_id}-b{ordinal:04d}", "source_id": source_id, "ordinal": ordinal,
            "page": page, "page_end": page, "bbox": None, "kind": kind, "section": section,
            "text": chunk, "char_count": len(chunk), "font": {}, "continued": False,
            "extraction": "text", "ocr": False,
            "spans": [{"page": page, "bbox": None, "char_count": len(chunk)}],
        })
    meta = {"source_id": source_id, "path": str(path), "kind": ext.lstrip(".") or "text", "extraction": "text", "pages": None, "images": [], "unreadable_pages": [], "warnings": []}
    return pages, meta


def extract_one(path, args, source_id):
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        for fn in (extract_pdf_fitz, extract_pdf_pdfplumber, extract_pdf_pypdf, extract_pdf_pdftotext):
            try:
                result = fn(path, args, source_id)
            except Exception as exc:
                print(f"WARNING: {fn.__name__} failed for {path}: {exc}", file=sys.stderr)
                result = None
            if result and result[0]:
                return result
            if result and not result[0]:
                # A recognisable PDF with no text is a real finding; keep it if OCR was attempted.
                return result
        raise RuntimeError("no PDF extractor available (tried PyMuPDF, pdfplumber, pypdf, pdftotext)")
    if ext == ".docx":
        result = extract_docx(path, args, source_id)
        if result is None:
            raise RuntimeError("python-docx is not installed")
        return result
    if ext == ".pptx":
        result = extract_pptx(path, args, source_id)
        if result is None:
            raise RuntimeError("python-pptx is not installed")
        return result
    return extract_text_file(path, args, source_id)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", action="append", required=True, help="material file; repeat for multiple sources")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--source-id", default=None)
    ap.add_argument("--ocr", choices=["auto", "never", "force"], default="auto")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--max-pages", type=int, default=0)
    args = ap.parse_args()

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    figures = work / "figures"
    figures.mkdir(parents=True, exist_ok=True)

    existing_sources = common.read_json(work / "sources.json", default=[]) or []
    existing_paragraphs = common.read_jsonl(work / "paragraphs.jsonl")
    used_ids = {s.get("source_id") for s in existing_sources if isinstance(s, dict)}
    existing_pids = {p.get("pid") for p in existing_paragraphs}

    all_sources = list(existing_sources)
    all_paragraphs = list(existing_paragraphs)
    warnings = []
    base_id = args.source_id

    for idx, input_path in enumerate(args.input, 1):
        path = Path(input_path)
        if not path.exists():
            warnings.append(f"input not found: {input_path}")
            print(f"ERROR: input not found: {input_path}", file=sys.stderr)
            continue
        source_id = base_id or f"S{idx}"
        if len(args.input) > 1 and base_id and idx > 1:
            source_id = f"{base_id}-{idx}"
        n = 1
        candidate = source_id
        while candidate in used_ids:
            n += 1
            candidate = f"{source_id}-{n}"
        source_id = candidate
        used_ids.add(source_id)
        try:
            paragraphs, meta = extract_one(str(path), args, source_id)
        except Exception as exc:
            warnings.append(f"{input_path}: extraction failed: {exc}")
            print(f"ERROR: {input_path}: {exc}", file=sys.stderr)
            meta = {
                "source_id": source_id, "path": str(path), "kind": common.material_kind(str(path)),
                "extraction": "failed", "pages": None, "images": [], "unreadable_pages": [],
                "warnings": [str(exc)], "error": str(exc),
            }
            paragraphs = []
        # Ensure unique pids and recompute char offsets over the concatenated source.
        for p in paragraphs:
            pid = p["pid"]
            if pid in existing_pids:
                k = 2
                while f"{pid}-{k}" in existing_pids:
                    k += 1
                p["pid"] = f"{pid}-{k}"
            existing_pids.add(p["pid"])
        offset = 0
        for p in paragraphs:
            p["char_start"] = offset
            p["char_end"] = offset + len(p["text"])
            offset = p["char_end"] + 2
        meta["char_count"] = sum(len(p["text"]) for p in paragraphs)
        meta["paragraph_count"] = len(paragraphs)
        meta["language"] = common.detect_lang(" ".join(p["text"] for p in paragraphs[:40]))
        if meta.get("unreadable_pages"):
            meta["status"] = "partial"
        elif paragraphs:
            meta["status"] = "ok"
        else:
            meta["status"] = "failed"
        all_sources.append(meta)
        all_paragraphs.extend(paragraphs)
        print(f"{source_id}: {meta.get('status')} | pages={meta.get('pages')} | paragraphs={len(paragraphs)} | chars={meta.get('char_count')} | method={meta.get('extraction')}")
        if meta.get("ocr_pages"):
            print(f"  OCR pages: {meta['ocr_pages']}")
        if meta.get("unreadable_pages"):
            print(f"  UNREADABLE pages: {meta['unreadable_pages']}")
        if meta.get("warnings"):
            for w in meta["warnings"]:
                print(f"  WARNING: {w}")

    # Stable global ordinal for downstream ordering.
    for i, p in enumerate(all_paragraphs, 1):
        p["ordinal"] = i
    common.write_json(work / "sources.json", all_sources)
    common.write_jsonl(work / "paragraphs.jsonl", all_paragraphs)
    common.write_json(work / "extract_warnings.json", warnings)
    print(f"TOTAL: sources={len(all_sources)} paragraphs={len(all_paragraphs)}")
    print(f"WROTE: {work / 'sources.json'}, {work / 'paragraphs.jsonl'}")
    if warnings:
        print("WARNINGS:")
        for w in warnings:
            print("  - " + w)


if __name__ == "__main__":
    main()
