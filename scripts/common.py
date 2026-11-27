#!/usr/bin/env python3
"""Shared helpers for the literature-translation workbench.

Standard library only. Imported by the other scripts in this directory.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

TEXT_EXTS = {".pdf", ".docx", ".pptx", ".tex", ".md", ".markdown", ".txt", ".html", ".htm"}
OFFICE_EXTS = {".docx", ".pptx"}
CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\-]+")


def eprint(*args, **kwargs):
    print(*args, file=sys.stderr, **kwargs)


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except FileNotFoundError:
        if default is not None:
            return default
        raise
    except Exception as exc:
        if default is not None:
            return default
        raise ValueError(f"cannot parse JSON {path}: {exc}") from exc


def write_text(path, text, encoding="utf-8"):
    """Path.write_text with an explicit newline, compatible with Python 3.8+."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding=encoding, newline="\n") as fh:
        fh.write(text)


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def read_jsonl(path):
    rows = []
    path = Path(path)
    if not path.exists():
        return rows
    with open(path, "r", encoding="utf-8-sig") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSONL: {exc}") from exc
    return rows


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def sha256_file(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            if limit and h.digest_size and False:
                break
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_ws(text):
    text = text.replace("­", "")
    text = text.replace(" ", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def dehyphenate(text):
    """Join words broken by a line-end hyphen, but keep real hyphenated compounds."""
    text = re.sub(r"(?<=[A-Za-z])-\s*\n\s*(?=[a-z])", "", text)
    text = re.sub(r"(?<=[A-Za-z])‐\s*\n\s*(?=[a-z])", "", text)
    return text


def cjk_ratio(text):
    if not text:
        return 0.0
    cjk = len(CJK_RE.findall(text))
    return cjk / max(1, len(text))


def latin_word_ratio(text):
    if not text:
        return 0.0
    words = LATIN_WORD_RE.findall(text)
    return sum(len(w) for w in words) / max(1, len(text))


def detect_lang(text):
    """Return 'zh', 'en', or 'unknown' using a simple character heuristic."""
    sample = (text or "")[:20000]
    if not sample.strip():
        return "unknown"
    ratio = cjk_ratio(sample)
    words = len(LATIN_WORD_RE.findall(sample))
    if ratio >= 0.18:
        return "zh"
    if words >= 20 and ratio < 0.05:
        return "en"
    if ratio >= 0.08:
        return "zh"
    return "en" if words else "unknown"


def split_sentences(text):
    """Lightweight sentence splitter that keeps citations and abbreviations intact."""
    if not text:
        return []
    protected = re.sub(
        r"(\b(?:e\.g|i\.e|et al|vs|Fig|Eq|Ref|No|Dr|Prof|approx|cf|resp)\.)",
        lambda m: m.group(1).replace(".", "․"),
        text,
    )
    parts = re.split(r"(?<=[。！？!?;；])\s+|(?<=\.)\s+(?=[A-Z0-9(\[])", protected)
    out = []
    for part in parts:
        part = part.replace("․", ".").strip()
        if part:
            out.append(part)
    return out


# ---------------------------------------------------------------------------
# Contract handling
# ---------------------------------------------------------------------------

_CONTRACT_KEYS = [
    "output_contract",
    "outputContract",
    "output-contract",
    "result_contract",
    "resultContract",
    "contract",
    "required_outputs",
    "requiredOutputs",
    "outputs",
]

_FIELD_SPEC_KEYS = {"type", "description", "required", "path", "file", "filename", "output", "artifact", "format", "items", "properties"}


def find_contract(case):
    """Return (raw_contract, source_key) from a case object, or (None, None)."""
    if not isinstance(case, dict):
        return None, None
    for key in _CONTRACT_KEYS:
        if key in case and case[key] not in (None, "", [], {}):
            return case[key], key
    for container_key in ("task", "spec", "request", "input", "meta", "metadata"):
        container = case.get(container_key)
        if isinstance(container, dict):
            for key in _CONTRACT_KEYS:
                if key in container and container[key] not in (None, "", [], {}):
                    return container[key], f"{container_key}.{key}"
    return None, None


def _spec_field(name, spec, required=True, prefix=""):
    field_name = f"{prefix}{name}" if not prefix else f"{prefix}.{name}"
    entry = {
        "name": field_name,
        "key": name,
        "type": None,
        "description": "",
        "required": required,
        "artifact_path": None,
        "items": None,
        "properties": None,
    }
    if isinstance(spec, str):
        s = spec.strip()
        low = s.lower()
        if low in {"string", "str", "text", "number", "integer", "int", "boolean", "bool", "array", "list", "object", "dict", "file"}:
            entry["type"] = "object" if low in {"dict"} else ("array" if low in {"list"} else ("file" if low == "file" else low))
        else:
            entry["description"] = s
    elif isinstance(spec, list):
        entry["type"] = "array"
        entry["description"] = "array"
    elif isinstance(spec, dict):
        entry["type"] = spec.get("type")
        entry["description"] = spec.get("description") or spec.get("desc") or ""
        if "required" in spec:
            entry["required"] = bool(spec.get("required"))
        entry["items"] = spec.get("items")
        entry["properties"] = spec.get("properties")
        for key in ("path", "file", "filename", "output", "artifact"):
            if isinstance(spec.get(key), str):
                entry["artifact_path"] = spec[key]
                break
        if entry["artifact_path"] is None and re.search(r"\.(md|json|csv|txt|jsonl|html|docx|pdf)$", name, re.I):
            entry["artifact_path"] = name
    return entry


def normalize_contract(raw):
    """Normalise the many contract spellings into a list of field descriptors."""
    result = {
        "raw": raw,
        "fields": [],
        "artifact_paths": [],
        "shape": "none",
        "notes": [],
    }
    if raw is None:
        return result

    def add(entry):
        if entry and entry["name"]:
            result["fields"].append(entry)
            if entry.get("artifact_path"):
                result["artifact_paths"].append(entry["artifact_path"])

    if isinstance(raw, list):
        result["shape"] = "list"
        for item in raw:
            if isinstance(item, str):
                add(_spec_field(item, "string"))
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key") or item.get("path")
                if name:
                    add(_spec_field(name, item, required=bool(item.get("required", True))))
                else:
                    for k, v in item.items():
                        add(_spec_field(k, v))
        return result

    if isinstance(raw, str):
        result["shape"] = "string"
        add(_spec_field(raw, "string"))
        return result

    if not isinstance(raw, dict):
        result["shape"] = "unknown"
        result["notes"].append("contract is neither object, array nor string")
        return result

    if "properties" in raw and isinstance(raw["properties"], dict):
        result["shape"] = "json_schema"
        required = set(raw.get("required") or [])
        for name, spec in raw["properties"].items():
            add(_spec_field(name, spec, required=(not required or name in required)))
        return result

    if "fields" in raw:
        result["shape"] = "fields"
        fields = raw["fields"]
        if isinstance(fields, dict):
            for name, spec in fields.items():
                add(_spec_field(name, spec))
        elif isinstance(fields, list):
            for item in fields:
                if isinstance(item, str):
                    add(_spec_field(item, "string"))
                elif isinstance(item, dict):
                    name = item.get("name") or item.get("field") or item.get("key")
                    if name:
                        add(_spec_field(name, item, required=bool(item.get("required", True))))
        for key in ("artifacts", "outputs", "files"):
            val = raw.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        result["artifact_paths"].append(item)
                    elif isinstance(item, dict) and isinstance(item.get("path"), str):
                        result["artifact_paths"].append(item["path"])
        return result

    if "required" in raw and isinstance(raw.get("required"), list):
        result["shape"] = "required"
        required = set(raw["required"])
        for name in raw["required"]:
            spec = raw.get(name, "string")
            add(_spec_field(name, spec, required=True))
        for name, spec in raw.items():
            if name in {"required", "artifacts", "outputs", "files"}:
                continue
            if name not in required:
                add(_spec_field(name, spec, required=False))
        for key in ("artifacts", "outputs", "files"):
            val = raw.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        result["artifact_paths"].append(item)
                    elif isinstance(item, dict) and isinstance(item.get("path"), str):
                        result["artifact_paths"].append(item["path"])
        return result

    # Fall back to the object's own keys as fields.
    result["shape"] = "object"
    meta_keys = {"artifacts", "outputs", "files", "description", "notes", "version", "schema_version"}
    for name, spec in raw.items():
        if name in meta_keys:
            continue
        if isinstance(spec, dict) and not (set(spec) & _FIELD_SPEC_KEYS):
            add(_spec_field(name, spec, required=True))
        else:
            add(_spec_field(name, spec, required=True))
    for key in ("artifacts", "outputs", "files"):
        val = raw.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str):
                    result["artifact_paths"].append(item)
                elif isinstance(item, dict) and isinstance(item.get("path"), str):
                    result["artifact_paths"].append(item["path"])
    return result


def find_case_id(case):
    if isinstance(case, dict):
        for key in ("case_id", "caseId", "caseID", "id", "ID", "task_id", "taskId"):
            val = case.get(key)
            if isinstance(val, (str, int)) and str(val).strip():
                return str(val)
        for container_key in ("case", "task", "input", "meta", "metadata"):
            container = case.get(container_key)
            if isinstance(container, dict):
                found = find_case_id(container)
                if found:
                    return found
    if isinstance(case, list) and case:
        return find_case_id(case[0])
    return ""


def find_task_text(case):
    if isinstance(case, dict):
        for key in ("task", "instruction", "prompt", "task_text", "description", "question"):
            val = case.get(key)
            if isinstance(val, str) and len(val.strip()) > 20:
                return val
        for container_key in ("case", "input", "spec", "request"):
            container = case.get(container_key)
            if isinstance(container, dict):
                found = find_task_text(container)
                if found:
                    return found
    return ""


def resolve_candidate(path_value, bases):
    if not isinstance(path_value, str) or not path_value.strip():
        return None
    raw = path_value.strip().strip('"\'')
    if raw.startswith("file://"):
        raw = raw[7:]
    raw = os.path.expandvars(os.path.expanduser(raw))
    candidates = []
    p = Path(raw)
    if p.is_absolute():
        candidates.append(p)
    else:
        for base in bases:
            candidates.append(Path(base) / p)
    for cand in candidates:
        try:
            if cand.exists():
                return str(cand.resolve())
        except OSError:
            continue
    return None


def looks_like_material(value):
    if not isinstance(value, str):
        return False
    s = value.strip()
    if len(s) > 500 or "\n" in s:
        return False
    ext = Path(s.split("?")[0]).suffix.lower()
    return ext in TEXT_EXTS


def walk_json_strings(obj, prefix=""):
    """Yield (json_path, string) for strings in a nested JSON value."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk_json_strings(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk_json_strings(v, f"{prefix}[{i}]")
    elif isinstance(obj, str):
        yield prefix, obj


def discover_materials(case, case_path):
    """Find material paths in the case object, then scan conventional input dirs."""
    case_dir = str(Path(case_path).resolve().parent)
    bases = [case_dir, "/input", os.getcwd(), "/app", "/app/input", "/data"]
    found = []
    missing = []
    seen = set()

    def consider(value):
        resolved = resolve_candidate(value, bases)
        if resolved:
            p = Path(resolved)
            files = []
            if p.is_dir():
                for child in sorted(p.rglob("*")):
                    if child.is_file() and child.suffix.lower() in TEXT_EXTS:
                        files.append(str(child.resolve()))
            elif p.suffix.lower() in TEXT_EXTS:
                files = [str(p.resolve())]
            for f in files:
                if f not in seen:
                    seen.add(f)
                    found.append(f)
        elif looks_like_material(value):
            missing.append(value)

    if case is not None:
        for json_path, value in walk_json_strings(case):
            low_path = json_path.lower()
            if any(skip in low_path for skip in ("contract", "output", "artifact", "result", "schema")):
                continue
            consider(value)

    # Conventional locations, if the case did not name files.
    for base in ["/input", case_dir]:
        bp = Path(base)
        if not bp.exists():
            continue
        derived_names = {
            "task.md", "case.json", "instruction.md", "skill.md", "readme.md",
            "chunks_dump.txt", "paragraph_dump.txt", "bilingual.md", "translation.jsonl",
            "evidence.jsonl", "result.json", "verification.json", "verification_report.json",
            "case_brief.json", "glossary.csv", "glossary_candidates.json", "glossary_check.json",
            "scope.json", "sources.json", "paragraphs.jsonl", "chunk_index.json",
            "run_manifest.json", "contract_report.json", "extract_warnings.json",
        }
        derived_dirs = {"out", "chunks", "translations", "figures", "__pycache__", ".git"}
        for child in sorted(bp.rglob("*")):
            if not child.is_file():
                continue
            if child.suffix.lower() not in TEXT_EXTS:
                continue
            name = child.name.lower()
            if name in derived_names:
                continue
            if any(part.lower() in derived_dirs for part in child.parts[:-1]):
                continue
            if re.search(r"\.check\.json$|\.check\.jsonl$", name):
                continue
            real = str(child.resolve())
            if real not in seen:
                seen.add(real)
                found.append(real)

    # De-duplicate and drop obvious non-materials.
    clean = []
    for f in found:
        name = Path(f).name.lower()
        if name in {"task.md", "case.json"}:
            continue
        if Path(f).suffix.lower() not in TEXT_EXTS:
            continue
        clean.append(f)
    return sorted(clean), sorted(set(missing))


def material_kind(path):
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in {".docx", ".pptx"}:
        return ext[1:]
    if ext in {".tex", ".md", ".markdown"}:
        return ext[1:]
    if ext in {".html", ".htm"}:
        return "html"
    return "text"


def safe_relpath(path, root):
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve())).replace("\\", "/")
    except Exception:
        return Path(path).name


def dedupe(seq):
    seen = set()
    out = []
    for item in seq:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out
