#!/usr/bin/env python3
"""Shared, dependency-free helpers for the LaTeX academic writing skill.

Only the Python standard library is used.  Every public function is written to
be tolerant of malformed LaTeX: a diagnostic is better than a traceback.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile

TEXT_ENCODINGS = ("utf-8", "utf-8-sig", "gb18030", "latin-1")


def read_text(path):
    """Read a text file with a small encoding fallback chain."""
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in TEXT_ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path, text):
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def write_json(path, obj):
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def _escaped(text, index):
    """True when text[index] is preceded by an odd number of backslashes."""
    n = 0
    j = index - 1
    while j >= 0 and text[j] == "\\":
        n += 1
        j -= 1
    return n % 2 == 1


def strip_comments(text):
    """Remove LaTeX comments while preserving newlines and offsets."""
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "%" and not _escaped(text, i):
            while i < n and text[i] != "\n":
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def parse_braced(text, start):
    """Parse a balanced {...} group.

    ``start`` must point at the opening brace.  Returns (content, end_index)
    where end_index is one past the closing brace, or (None, start) when the
    group is unbalanced.
    """
    if start >= len(text) or text[start] != "{":
        return None, start
    depth = 0
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "{" and not _escaped(text, i):
            depth += 1
        elif ch == "}" and not _escaped(text, i):
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
        i += 1
    return None, start


def parse_optional(text, start):
    """Parse an optional [...] group; returns (content, end_index)."""
    if start >= len(text) or text[start] != "[":
        return None, start
    depth = 0
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "[" and not _escaped(text, i):
            depth += 1
        elif ch == "]" and not _escaped(text, i):
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
        i += 1
    return None, start


def command_args(text, name, max_args=1):
    """Yield (raw_args, start, end) for ``\\name[opt]{arg}...`` occurrences."""
    pattern = re.compile(r"\\" + re.escape(name) + r"(?![A-Za-z@])")
    for m in pattern.finditer(text):
        pos = m.end()
        while pos < len(text) and text[pos] in " \t":
            pos += 1
        _, pos = parse_optional(text, pos)
        while pos < len(text) and text[pos] in " \t":
            pos += 1
        args = []
        for _ in range(max_args):
            content, end = parse_braced(text, pos)
            if content is None:
                break
            args.append(content)
            pos = end
            while pos < len(text) and text[pos] in " \t":
                pos += 1
        if args:
            yield args, m.start(), pos


def _candidate_tex(base):
    if os.path.isfile(base):
        return base
    for ext in (".tex", ""):
        p = base + ext
        if os.path.isfile(p):
            return p
    return None


def expand_inputs(root_path, max_files=200):
    """Expand \\input/\\include recursively.

    Returns (lines, missing) where lines is a list of dicts with keys text,
    file, line.  ``missing`` lists include targets that could not be found.
    """
    root_path = os.path.abspath(root_path)
    lines = []
    missing = []
    seen = []

    def resolve_target(target, base):
        cand = _candidate_tex(os.path.join(base, target))
        if cand is None:
            cand = _candidate_tex(os.path.join(os.path.dirname(root_path), target))
        if cand is None:
            cand = _candidate_tex(os.path.join(os.getcwd(), target))
        return cand

    def walk(path, depth):
        if depth > 12 or len(seen) > max_files:
            return
        real = os.path.realpath(path)
        if real in seen:
            return
        seen.append(real)
        text = strip_comments(read_text(path))
        base = os.path.dirname(path)
        for lineno, raw in enumerate(text.splitlines(), 1):
            # Splice included files at the point of the include so that
            # environment/brace checks see document order.
            only = re.match(r"^\s*\\(?:input|include|subfile)\s*\{([^}]+)\}\s*$", raw)
            if only:
                target = only.group(1).strip()
                cand = resolve_target(target, base)
                if cand is None:
                    missing.append({"target": target, "referenced_from": path,
                                    "line": lineno})
                else:
                    walk(cand, depth + 1)
                continue
            lines.append({"text": raw, "file": path, "line": lineno})
            inline = re.search(r"\\(?:input|include|subfile)\s*\{([^}]+)\}", raw)
            if inline:
                target = inline.group(1).strip()
                cand = resolve_target(target, base)
                if cand is None:
                    missing.append({"target": target, "referenced_from": path,
                                    "line": lineno})
                else:
                    walk(cand, depth + 1)

    walk(root_path, 0)
    return lines, missing


def find_root_tex(start):
    """Find a likely main .tex under ``start`` (file or directory)."""
    if os.path.isfile(start) and start.lower().endswith(".tex"):
        return os.path.abspath(start)
    roots = []
    for base, _dirs, files in os.walk(start):
        for name in files:
            if not name.lower().endswith(".tex"):
                continue
            path = os.path.join(base, name)
            try:
                text = strip_comments(read_text(path))
            except OSError:
                continue
            if re.search(r"\\documentclass\b", text):
                roots.append(path)
    if not roots:
        return None
    roots.sort(key=lambda p: (0 if os.path.basename(p).lower() in
                              ("main.tex", "paper.tex", "ms.tex", "thesis.tex")
                              else 1, len(p)))
    return roots[0]


CITE_COMMANDS = (
    "cite", "citep", "citet", "citealp", "citealt", "citeauthor",
    "citeyear", "parencite", "textcite", "autocite", "footcite",
    "smartcite", "supercite", "nocite",
)


def extract_cite_keys(text):
    """Return a list of dicts {key, line, command} for citation commands."""
    result = []
    line_starts = [0]
    for m in re.finditer(r"\n", text):
        line_starts.append(m.end())
    for name in CITE_COMMANDS:
        for args, start, _end in command_args(text, name, max_args=1):
            key_arg = args[0]
            # biblatex allows \cite[see][p.3]{key}; command_args only takes the
            # first optional group, so fall back to a targeted search.
            if not key_arg:
                continue
            for key in key_arg.split(","):
                key = key.strip()
                if not key or key == "*":
                    continue
                line = 1
                lo, hi = 0, len(line_starts) - 1
                while lo <= hi:
                    mid = (lo + hi) // 2
                    if line_starts[mid] <= start:
                        line = mid + 1
                        lo = mid + 1
                    else:
                        hi = mid - 1
                result.append({"key": key, "line": line, "command": name})
    # biblatex multi-optional form: \cite[pre][post]{key}
    for m in re.finditer(r"\\(?:parencite|textcite|autocite|footcite|cite)\s*(?:\[[^\]]*\]\s*){2}\{([^}]+)\}", text):
        line = text[:m.start()].count("\n") + 1
        for key in m.group(1).split(","):
            key = key.strip()
            if key and key != "*":
                result.append({"key": key, "line": line, "command": "multi-opt"})
    # de-duplicate (key, line, command)
    seen = set()
    unique = []
    for item in result:
        sig = (item["key"], item["line"], item["command"])
        if sig not in seen:
            seen.add(sig)
            unique.append(item)
    return unique


def parse_bib_keys(text):
    """Extract entry keys from a .bib file."""
    keys = []
    for m in re.finditer(r"@\s*([A-Za-z]+)\s*[{(]\s*([^,\s]+)\s*,", text):
        entry_type = m.group(1).lower()
        if entry_type in ("comment", "string", "preamble"):
            continue
        keys.append(m.group(2))
    return keys


def parse_bibitems(text):
    keys = []
    for args, _start, _end in command_args(text, "bibitem", max_args=1):
        keys.append(args[0].strip())
    return keys


def classify_error(message):
    """Map a LaTeX error message to (category, root_cause, suggested_fix)."""
    msg = message.strip()
    low = msg.lower()
    rules = [
        (r"file [`'\"]([^'\"]+?\.(?:cls|sty))' not found|file .* not found.*(?:cls|sty)",
         "missing_package_or_class",
         "A class or package file is absent from the TeX tree.",
         "Locate the .cls/.sty under /input or the template; set TEXINPUTS or copy it next to the root. Install the TeX package if available; otherwise report the missing file and do not substitute a different template silently."),
        (r"undefined control sequence",
         "undefined_command",
         "A macro or environment is not defined, often because a package is missing or a command is misspelled.",
         "Find the first undefined command in the log, check spelling and the package that defines it, add \\usepackage{...} in the preamble, or replace it with a standard command."),
        (r"missing \\$ inserted|missing \$ inserted",
         "math_mode",
         "Text or a symbol that requires math mode was used outside math mode (or a math delimiter is unbalanced).",
         "Wrap the symbol in $...$/\\(...\\) or fix the unmatched $; check subscripts and Greek letters."),
        (r"runaway argument",
         "runaway_argument",
         "A brace or environment argument was never closed, so TeX consumed the rest of the file.",
         "Inspect the reported line and the preceding \\newcommand/\\begin; balance braces and \\end."),
        (r"extra alignment tab|misplaced \\noalign|extra \\span",
         "table_alignment",
         "A table row has more cells than the column specification, or booktabs rules are misplaced.",
         "Count & against the column spec; use \\multicolumn for merged cells; put \\toprule/\\midrule/\\bottomrule between rows, not inside a row."),
        (r"citation .* undefined|reference .* undefined|there were undefined references",
         "undefined_citation_or_reference",
         "A \\cite key is absent from the .bib/.bbl, or a \\ref label has not been written to the .aux yet.",
         "Check the key/label spelling, run bibtex/biber, and compile at least twice more. Do not invent a bibliography entry."),
        (r"font .* not found|font shape .* undefined|unicode character .* not set up",
         "font_or_encoding",
         "The engine cannot find a font or does not understand a character.",
         "Switch to XeLaTeX/LuaLaTeX with fontspec/ctex, choose an installed font, or escape the character. Record the font actually used."),
        (r"option clash",
         "package_conflict",
         "The same package was loaded twice with different options.",
         "Load the package once in the preamble with the union of required options; remove the duplicate."),
        (r"tex capacity exceeded|no room for a new",
         "capacity",
         "TeX memory/register limits were exceeded, often from huge tables or recursion.",
         "Simplify the construct, split the table, avoid deep recursion, or raise memory with the engine's configuration if permitted."),
        (r"restricted \\write18|shell escape",
         "shell_escape",
         "A package or command needs shell escape, which is disabled.",
         "Avoid the feature, pre-generate the external file, or enable shell escape only if the environment allows it and record the change."),
        (r"emergency stop|fatal error",
         "fatal",
         "TeX stopped before producing a PDF.",
         "Read the first error above the stop; fix it and rerun. Do not treat the emergency stop itself as the root cause."),
        (r"i can't find file|file .* not found|cannot find file",
         "missing_file",
         "An input, image, bibliography or class file could not be found.",
         "Resolve the path relative to the root, check case/spaces, set TEXINPUTS/BIBINPUTS, and verify the file exists in /input before claiming it."),
        (r"underfull|overfull",
         "layout_warning",
         "A box is over/underfull; this is usually a warning, not a fatal error.",
         "Fix only when it changes visible layout: adjust column widths, allow hyphenation, or rephrase. Do not blanket-suppress with \\sloppy."),
    ]
    for pattern, category, cause, fix in rules:
        if re.search(pattern, low):
            return category, cause, fix
    return "unknown", "Unclassified TeX error.", "Read the full log around the first error, isolate it in a minimal example, and record the exact command and engine."


def parse_log_errors(log_text):
    """Parse a LaTeX .log into errors and warnings with best-effort location."""
    errors = []
    warnings = []
    lines = log_text.splitlines()
    current_loc = None
    i = 0
    while i < len(lines):
        line = lines[i]
        # -file-line-error format: ./file.tex:12: Undefined control sequence.
        m = re.match(r"^(?:\./)?(.+?\.(?:tex|sty|cls|bbl|aux)):(\d+):\s*(.+)$", line)
        if m:
            current_loc = (m.group(1), int(m.group(2)))
            msg = m.group(3).strip()
            category, cause, fix = classify_error(msg)
            errors.append({"message": msg, "file": m.group(1), "line": int(m.group(2)),
                           "category": category, "root_cause": cause,
                           "suggested_fix": fix, "raw": line})
            i += 1
            continue
        if line.startswith("!"):
            msg = line[1:].strip()
            loc = current_loc
            # look ahead for l.N or file:line
            j = i + 1
            while j < min(i + 8, len(lines)):
                lm = re.match(r"^l\.(\d+)\s*(.*)$", lines[j])
                if lm:
                    loc = (loc[0] if loc else None, int(lm.group(1)))
                    break
                fm = re.match(r"^(?:\./)?(.+?\.(?:tex|sty|cls)):(\d+):", lines[j])
                if fm:
                    loc = (fm.group(1), int(fm.group(2)))
                    break
                j += 1
            category, cause, fix = classify_error(msg)
            errors.append({"message": msg,
                           "file": loc[0] if loc else None,
                           "line": loc[1] if loc else None,
                           "category": category, "root_cause": cause,
                           "suggested_fix": fix, "raw": line})
        elif line.startswith("LaTeX Warning:") or re.match(r"^Package .* Warning:", line):
            warnings.append({"message": line.strip(), "line_no": i + 1})
        elif line.startswith("Overfull \\hbox") or line.startswith("Underfull \\hbox"):
            warnings.append({"message": line.strip(), "line_no": i + 1})
        elif "There were undefined references" in line:
            warnings.append({"message": line.strip(), "line_no": i + 1})
        i += 1
    # de-duplicate identical errors
    seen = set()
    unique = []
    for err in errors:
        sig = (err.get("message"), err.get("file"), err.get("line"))
        if sig not in seen:
            seen.add(sig)
            unique.append(err)
    return unique, warnings


def first_error_summary(errors):
    if not errors:
        return None
    first = errors[0]
    return {
        "message": first.get("message"),
        "file": first.get("file"),
        "line": first.get("line"),
        "category": first.get("category"),
        "root_cause": first.get("root_cause"),
        "suggested_fix": first.get("suggested_fix"),
    }


FILE_SPEC_KEYS = ("path", "file", "filename", "output_path")
FILE_CONTAINER_KEYS = ("files", "outputs", "artifacts", "expected_outputs",
                       "deliverables")


def is_file_spec(value):
    return isinstance(value, dict) and any(k in value for k in FILE_SPEC_KEYS)


def is_file_contract(value):
    """True when the contract describes output files rather than result fields."""
    if is_file_spec(value):
        return True
    if isinstance(value, list):
        return bool(value) and all(is_file_spec(item) for item in value)
    if isinstance(value, dict):
        for key in FILE_CONTAINER_KEYS:
            sub = value.get(key)
            if isinstance(sub, list) and sub and all(is_file_spec(item) for item in sub):
                return True
            if is_file_spec(sub):
                return True
    return False


def contract_expected_paths(value):
    """Extract concrete output paths from a file-oriented output_contract.

    Handles both ``[{"path": "main.tex", ...}]`` and ``{"main.tex": "..."}``.
    Descriptive strings such as "path to the revised .tex" are ignored.
    """
    paths = []

    def looks_like_path(text):
        if not isinstance(text, str):
            return False
        text = text.strip()
        if not text or " " in text or text.lower().startswith("path to"):
            return False
        if text.startswith(("http://", "https://")):
            return False
        return bool(re.search(r"\.[A-Za-z0-9]{1,8}$", text) or "/" in text or "\\" in text)

    def walk(node):
        if isinstance(node, dict):
            for key, val in node.items():
                if looks_like_path(key):
                    paths.append(key.strip())
                if key.lower() in ("path", "file", "filename", "output_path") \
                        and looks_like_path(val):
                    paths.append(val.strip())
                walk(val)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, str):
            if looks_like_path(node):
                paths.append(node.strip())

    walk(value)
    seen = set()
    unique = []
    for path in paths:
        path = path.replace("\\", "/")
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def eprint(*args, **kwargs):
    print(*args, file=sys.stderr, **kwargs)
