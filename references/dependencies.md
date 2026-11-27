# Dependencies and runtime fallbacks

The skill is written for a pinned scientific-Python image but degrades
gracefully. It never installs anything at runtime and never fetches a model or a
network resource.

## Required

- Python 3.8+ (tested with CPython 3.9 on Windows and with the standard library
  only for contract parsing and text sources).
- The supplied material files. No other input is required.

## PDF extraction, in order of preference

| Priority | Library / tool | What it gives | If missing |
|---|---|---|---|
| 1 | PyMuPDF (`fitz`) | text blocks, bbox, font size/flags, page rendering | fall through |
| 2 | pdfplumber | text with layout, bbox | fall through |
| 3 | pypdf / PyPDF2 | page text, no bbox | fall through |
| 4 | `pdftotext` (Poppler) | page text, layout | fall through |
| 5 | OCR (`pytesseract` + Pillow, or `tesseract`, or `pdftoppm` + `tesseract`) | text from image-only pages | mark page unreadable |

`extract.py` reports the method actually used in `sources.json.extraction`. Page
anchors are exact with PyMuPDF/pdfplumber; with `pdftotext`/pypdf the page number
is exact but the bbox is absent (`bbox: null`). The skill never invents a bbox.

## Office and text

| Format | Library | Fallback |
|---|---|---|
| DOCX | `python-docx` | report unsupported; do not unzip and guess |
| PPTX | `python-pptx` | report unsupported |
| TeX / Markdown / HTML / TXT | standard library | always available |

## OCR

OCR is attempted only when a PDF page has fewer than 40 characters of text.
The rendered page is saved under `/app/work/figures/`. OCR text is marked
`extraction: "ocr"`, `ocr: true`, and the page is listed in
`sources.json.ocr_pages`. If neither `pytesseract` nor the `tesseract` binary is
available, the page is listed in `unreadable_pages` and the final status becomes
`partial` or `failed`.

## Installation notes (for a human maintainer, not the runtime agent)

The scripts do not require installation. If the pinned image lacks a library and
you are allowed to extend the image, the conventional packages are:

```bash
python3 -m pip install pymupdf pdfplumber pypdf python-docx python-pptx pillow pytesseract
# system OCR:
apt-get install -y tesseract-ocr tesseract-ocr-chi-sim poppler-utils
```

Do not run this during a scored run. The evaluation image's declared tools
(`pdf-text-tool`, `pdf-render-tool`, `ocr-tool`, `scientific-python`) are the
authority for what is preinstalled.

## Reproducibility

- `sources.json` records path, SHA-256, page count, extraction method, OCR pages
  and unreadable pages.
- `run_manifest.json` records the extraction methods and counts.
- Re-running `extract.py` on the same file and library produces the same
  paragraph order and the same page anchors. PID suffixes are only added when
  appending a second source that reuses an ID.
