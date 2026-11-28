#!/usr/bin/env python3
"""Static audit for a LaTeX project.

This is a heuristic linter, not a TeX parser.  It catches the defects that
most often break compilation or silently corrupt a manuscript: unbalanced
braces/environments/math, undefined refs and citations, table column
mismatches, missing graphics/bibliography files, template fields, placeholders
and engine/encoding conflicts.

Usage:
  python3 scripts/tex_audit.py --root main.tex [--json-out audit.json] [--strict]
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from latex_common import (  # noqa: E402
    CITE_COMMANDS, command_args, expand_inputs, extract_cite_keys, find_root_tex,
    parse_bib_keys, parse_bibitems, parse_braced, parse_optional, read_text,
    strip_comments, write_json,
)

MAX_ISSUES = 500


class Auditor:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.root_dir = os.path.dirname(self.root)
        self.lines, self.missing_includes = expand_inputs(self.root)
        self.origins = [(self._rel(item["file"]), item["line"]) for item in self.lines]
        for item in self.missing_includes:
            item["referenced_from"] = self._rel(item.get("referenced_from"))
        self.combined = "\n".join(item["text"] for item in self.lines)
        self.analysis = mask_verbatim(self.combined)
        self.issues = []

    # ------------------------------------------------------------------ utils
    def _rel(self, path):
        if not path:
            return path
        try:
            return os.path.relpath(path, self.root_dir).replace("\\", "/")
        except ValueError:
            return path

    def locate(self, offset):
        if offset is None:
            return None, None
        line_idx = self.combined.count("\n", 0, max(0, offset))
        if line_idx >= len(self.origins):
            line_idx = len(self.origins) - 1
        return self.origins[line_idx] if self.origins else (None, None)

    def add(self, severity, code, message, offset=None, file=None, line=None,
            evidence="", fix=""):
        if offset is not None and file is None:
            file, line = self.locate(offset)
        if len(self.issues) < MAX_ISSUES:
            self.issues.append({
                "severity": severity,
                "code": code,
                "message": message,
                "file": file,
                "line": line,
                "evidence": (evidence or "")[:300],
                "fix": fix,
            })

    # ------------------------------------------------------------------ checks
    def check_includes(self):
        for item in self.missing_includes:
            self.add("error", "missing_include",
                     "Included file not found: %s" % item["target"],
                     file=item["referenced_from"], line=item["line"],
                     fix="Create the included file, fix the path/case, or set TEXINPUTS.")

    def check_balance(self):
        depth = 0
        first_negative = None
        for offset, ch in enumerate(self.analysis):
            if ch == "{" and not _escaped_at(self.analysis, offset):
                depth += 1
            elif ch == "}" and not _escaped_at(self.analysis, offset):
                depth -= 1
                if depth < 0 and first_negative is None:
                    first_negative = offset
        if first_negative is not None:
            self.add("error", "brace_unbalanced",
                     "Unmatched closing brace '}' (brace depth went negative).",
                     offset=first_negative,
                     fix="Remove the extra '}' or add the missing '{' before this point.")
        if depth > 0:
            self.add("error", "brace_unbalanced",
                     "Unclosed '{': %d more opening brace(s) than closing brace(s)." % depth,
                     fix="Balance braces; check \\newcommand, table cells and math arguments.")

        dollars = [
            i for i, ch in enumerate(self.analysis)
            if ch == "$" and not _escaped_at(self.analysis, i)
        ]
        if len(dollars) % 2 == 1:
            self.add("error", "math_unbalanced",
                     "Unbalanced math delimiter '$' (%d unescaped dollar signs)." % len(dollars),
                     offset=dollars[-1],
                     fix="Close the math span or escape a literal dollar as \\$.")

    def check_environments(self):
        stack = []
        pattern = re.compile(r"\\(begin|end)\s*\{([^}]+)\}")
        for m in pattern.finditer(self.analysis):
            kind, name = m.group(1), m.group(2).strip()
            if kind == "begin":
                stack.append((name, m.start()))
            else:
                if not stack:
                    self.add("error", "env_mismatch",
                             "\\end{%s} without a matching \\begin." % name,
                             offset=m.start(), evidence=m.group(0),
                             fix="Remove the stray \\end or add the matching \\begin.")
                    continue
                open_name, open_off = stack[-1]
                if open_name == name:
                    stack.pop()
                else:
                    # search for a matching outer environment
                    found = None
                    for idx in range(len(stack) - 1, -1, -1):
                        if stack[idx][0] == name:
                            found = idx
                            break
                    if found is None:
                        self.add("error", "env_mismatch",
                                 "\\end{%s} does not match the open environment '%s'." %
                                 (name, open_name),
                                 offset=m.start(), evidence=m.group(0),
                                 fix="Close '%s' before \\end{%s}, or fix the environment name." %
                                     (open_name, name))
                    else:
                        # The environments above the match are unclosed; the
                        # matched one is closed by this \end{...}.
                        for _ in range(len(stack) - found - 1):
                            popped_name, popped_off = stack.pop()
                            self.add("error", "env_unclosed",
                                     "Environment '%s' is not closed before \\end{%s}." %
                                     (popped_name, name),
                                     offset=popped_off,
                                     fix="Add \\end{%s} in the right place." % popped_name)
                        stack.pop()
        for name, offset in stack:
            self.add("error", "env_unclosed",
                     "Environment '%s' is never closed." % name,
                     offset=offset,
                     fix="Add \\end{%s}." % name)

    def check_labels_and_refs(self):
        labels = {}
        for args, start, _end in command_args(self.analysis, "label", max_args=1):
            key = args[0].strip()
            if not key:
                self.add("warning", "empty_label", "Empty \\label{}.", offset=start)
                continue
            if key in labels:
                first_file, first_line = labels[key]
                self.add("error", "duplicate_label",
                         "Duplicate label '%s' (first at %s:%s)." % (key, first_file, first_line),
                         offset=start,
                         fix="Give each label a unique key; duplicate labels make \\ref ambiguous.")
            else:
                labels[key] = self.locate(start)

        ref_commands = ("ref", "eqref", "autoref", "pageref", "nameref", "vref",
                        "cref", "Cref", "labelcref", "cpageref")
        referenced = set()
        for name in ref_commands:
            for args, start, _end in command_args(self.analysis, name, max_args=1):
                for key in args[0].split(","):
                    key = key.strip()
                    if not key:
                        continue
                    referenced.add(key)
                    if key not in labels:
                        self.add("error", "undefined_reference",
                                 "Reference '%s' has no matching \\label." % key,
                                 offset=start,
                                 fix="Add \\label{%s} after the target, or fix the key spelling; "
                                     "then compile again so the .aux is updated." % key)
        # \hyperref[label]{text}
        for m in re.finditer(r"\\hyperref\s*\[([^\]]+)\]", self.analysis):
            key = m.group(1).strip()
            referenced.add(key)
            if key not in labels:
                self.add("error", "undefined_reference",
                         "\\hyperref target '%s' has no matching \\label." % key,
                         offset=m.start())
        unused = sorted(set(labels) - referenced)
        for key in unused[:50]:
            file, line = labels[key]
            self.add("info", "unused_label",
                     "Label '%s' is never referenced." % key,
                     file=file, line=line,
                     fix="Remove it, or add the intended \\ref if the text should point here.")

    def check_citations(self):
        cites = extract_cite_keys(self.analysis)
        cite_keys = {}
        for item in cites:
            cite_keys.setdefault(item["key"], item)
        if not cite_keys:
            return

        bib_paths = []
        for args, start, _end in command_args(self.analysis, "bibliography", max_args=1):
            for name in args[0].split(","):
                name = name.strip()
                if name:
                    bib_paths.append(self._resolve_file(name, ".bib", start))
        for args, start, _end in command_args(self.analysis, "addbibresource", max_args=1):
            name = args[0].strip()
            if name:
                bib_paths.append(self._resolve_file(name, "", start))
        # also accept every .bib in the project tree
        for base, _dirs, files in os.walk(self.root_dir):
            for name in files:
                if name.lower().endswith(".bib"):
                    bib_paths.append(os.path.join(base, name))

        bib_keys = set()
        existing_bib = []
        for path in sorted(set(p for p in bib_paths if p and os.path.isfile(p))):
            existing_bib.append(path)
            try:
                bib_keys.update(parse_bib_keys(read_text(path)))
            except OSError:
                self.add("warning", "bib_read_error", "Cannot read bibliography %s" % path)
        bib_keys.update(item.strip() for item in parse_bibitems(self.analysis) if item.strip())

        if not existing_bib and not parse_bibitems(self.analysis):
            first = cites[0] if cites else {}
            line_no = first.get("line")
            file = line = None
            if line_no and 0 < line_no <= len(self.origins):
                file, line = self.origins[line_no - 1]
            self.add("error", "missing_bibliography",
                     "Citations are used but no readable .bib file or thebibliography entries exist.",
                     file=file, line=line,
                     fix="Provide the real .bib file referenced by the case, or add \\bibitem entries; "
                         "do not invent references.")
        for key, item in cite_keys.items():
            if key in ("*",):
                continue
            if key not in bib_keys:
                # map line back to origin
                file, line = None, item.get("line")
                if line and 0 < line <= len(self.origins):
                    file, line = self.origins[line - 1]
                self.add("error", "missing_citation",
                         "Citation key '%s' has no entry in the bibliography." % key,
                         file=file, line=line,
                         fix="Add the real entry to the .bib file, fix the key, or remove the citation.")

    def _resolve_file(self, name, ext, offset):
        candidates = [name]
        if ext and not name.lower().endswith(ext):
            candidates.append(name + ext)
        search_dirs = [self.root_dir]
        file, _line = self.locate(offset) if offset is not None else (None, None)
        if file:
            rel_dir = os.path.dirname(file)
            search_dirs.insert(0, os.path.join(self.root_dir, rel_dir) if rel_dir else self.root_dir)
        for cand in candidates:
            for base in search_dirs:
                path = cand if os.path.isabs(cand) else os.path.join(base, cand)
                if os.path.isfile(path):
                    return path
        return None

    def check_tables(self):
        env_pattern = re.compile(
            r"\\begin\{(tabular\*?|tabularx|longtable|array)\}(.*?)\\end\{\1\}",
            re.S,
        )
        for m in env_pattern.finditer(self.analysis):
            env = m.group(1)
            body_start = m.start(2)
            body = m.group(2)
            pos = 0
            # skip optional position
            while pos < len(body) and body[pos] in " \t\n":
                pos += 1
            _, pos2 = parse_optional(body, pos)
            if pos2 != pos:
                pos = pos2
                while pos < len(body) and body[pos] in " \t\n":
                    pos += 1
            if env in ("tabular*", "tabularx"):
                _width, pos2 = parse_braced(body, pos)
                if _width is None:
                    continue
                pos = pos2
                while pos < len(body) and body[pos] in " \t\n":
                    pos += 1
            colspec, pos2 = parse_braced(body, pos)
            if colspec is None:
                self.add("error", "table_colspec",
                         "Cannot parse the column specification of %s." % env,
                         offset=body_start + pos,
                         fix="Use a valid column spec such as {lcr} or {p{3cm}rr}.")
                continue
            ncols = count_columns(colspec)
            if ncols <= 0:
                continue
            content = body[pos2:]
            for row in split_table_rows(content):
                text = row["text"]
                stripped = re.sub(r"\\(?:toprule|midrule|bottomrule|hline|addlinespace|"
                                  r"cmidrule(?:\([^)]*\))?\s*(?:\[[^\]]*\])?\s*\{[^}]*\}|"
                                  r"cline\s*\{[^}]*\})", "", text).strip()
                stripped = re.sub(r"^\[[^\]]*\]\s*", "", stripped)  # \\[2pt] spacing
                if not stripped:
                    continue
                cells = count_cells(stripped)
                if cells != ncols:
                    self.add("warning", "table_column_mismatch",
                             "%s row has %d cell(s) but the column spec declares %d." %
                             (env, cells, ncols),
                             offset=body_start + row["start"],
                             evidence=stripped[:160],
                             fix="Add/remove '&' or use \\multicolumn{n}{...} for merged cells; "
                                 "for wide tables prefer tabularx/longtable over \\resizebox.")

    def check_math(self):
        # \left / \right balance per math segment
        segments = []
        for pattern in (r"\\\[(.*?)\\\]", r"\\\((.*?)\\\)"):
            for m in re.finditer(pattern, self.analysis, re.S):
                segments.append((m.start(1), m.group(1)))
        for m in re.finditer(r"\$\$(.*?)\$\$", self.analysis, re.S):
            segments.append((m.start(1), m.group(1)))
        for m in re.finditer(r"(?<!\$)\$(?!\$)(.*?)(?<!\$)\$(?!\$)", self.analysis, re.S):
            segments.append((m.start(1), m.group(1)))
        envs = ("equation", "equation*", "align", "align*", "gather", "gather*",
                "multline", "multline*", "eqnarray", "eqnarray*", "flalign",
                "flalign*", "alignat", "alignat*")
        for env in envs:
            for m in re.finditer(r"\\begin\{%s\}(.*?)\\end\{%s\}" %
                                 (re.escape(env), re.escape(env)), self.analysis, re.S):
                segments.append((m.start(1), m.group(1)))
                self._check_alignment(env, m.start(1), m.group(1))
        for start, body in segments:
            left = len(re.findall(r"\\left(?![A-Za-z])", body))
            right = len(re.findall(r"\\right(?![A-Za-z])", body))
            if left != right:
                self.add("error", "math_left_right",
                         "Math segment has %d \\left and %d \\right." % (left, right),
                         offset=start,
                         fix="Pair every \\left with a \\right (use \\right. for an invisible delimiter).")

    def _check_alignment(self, env, start, body):
        if env.startswith("equation") or env.startswith("gather") or env.startswith("multline"):
            if "&" in body:
                self.add("warning", "math_alignment",
                         "%s does not support '&' alignment; use align/align* instead." % env,
                         offset=start)
            return
        if env.startswith("alignat"):
            return
        rows = [r for r in re.split(r"\\\\", body) if r.strip() and not r.strip().startswith("%")]
        counts = [r.count("&") for r in rows]
        if len(set(counts)) > 1:
            self.add("warning", "math_alignment",
                     "%s rows use inconsistent '&' counts: %s." % (env, counts[:12]),
                     offset=start,
                     fix="Give every row the same alignment structure, or split the block.")

    def check_preamble(self):
        begin = re.search(r"\\begin\s*\{document\}", self.analysis)
        end = re.search(r"\\end\s*\{document\}", self.analysis)
        if not begin:
            self.add("error", "missing_document_env", "No \\begin{document} found.")
        if not end:
            self.add("error", "missing_document_env", "No \\end{document} found.")
        if begin and end and end.start() < begin.start():
            self.add("error", "document_order", "\\end{document} appears before \\begin{document}.",
                     offset=end.start())
        if begin:
            for m in re.finditer(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", self.analysis):
                if m.start() > begin.start():
                    self.add("error", "package_after_begin",
                             "\\usepackage is used after \\begin{document}; it must be in the preamble.",
                             offset=m.start(),
                             fix="Move the \\usepackage line before \\begin{document}.")
            for m in re.finditer(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}", self.analysis):
                if m.start() > begin.start():
                    self.add("error", "documentclass_after_begin",
                             "\\documentclass is used after \\begin{document}.", offset=m.start())

        if not re.search(r"\\documentclass(?:\[[^\]]*\])?\{", self.analysis):
            self.add("error", "missing_documentclass", "No \\documentclass found in the root project.")

        packages = []
        for m in re.finditer(r"\\usepackage\s*(?:\[([^\]]*)\])?\s*\{([^}]+)\}", self.analysis):
            opts = m.group(1) or ""
            for name in m.group(2).split(","):
                packages.append((name.strip(), opts, m.start()))
        seen = {}
        for name, _opts, start in packages:
            if name in seen:
                self.add("warning", "duplicate_package",
                         "Package '%s' is loaded more than once." % name,
                         offset=start,
                         fix="Load it once with the union of required options.")
            else:
                seen[name] = start
        names = [p[0] for p in packages]
        if "fontspec" in names and "inputenc" in names:
            self.add("warning", "engine_conflict",
                     "fontspec and inputenc are both loaded; inputenc should be omitted under XeLaTeX/LuaLaTeX.")
        if "fontspec" in names and "ctex" in names:
            self.add("warning", "engine_conflict",
                     "Both fontspec and ctex are loaded; ctex already configures fonts. Load only one.")
        if "unicode-math" in names and "amsmath" in names:
            self.add("info", "package_order",
                     "unicode-math and amsmath are both loaded; load unicode-math after amsmath.")
        if "hyperref" in names:
            hidx = names.index("hyperref")
            after = [n for n in names[hidx + 1:] if n not in ("cleveref", "bookmark", "xurl")]
            if after:
                self.add("warning", "package_order",
                         "hyperref should be loaded near the end, but these packages follow it: %s." %
                         ", ".join(after[:8]),
                         fix="Move hyperref later (cleveref/bookmark may stay after it).")

    def check_template_fields(self):
        for command in ("title", "author"):
            for args, start, _end in command_args(self.analysis, command, max_args=1):
                if not args[0].strip():
                    self.add("warning", "empty_%s" % command,
                             "\\%s{} is empty." % command, offset=start,
                             fix="Fill the template-required field or remove it if the template does not need it.")
        m = re.search(r"\\begin\s*\{abstract\}(.*?)\\end\s*\{abstract\}", self.analysis, re.S)
        if m and not m.group(1).strip():
            self.add("warning", "empty_abstract", "The abstract environment is empty.", offset=m.start())
        if re.search(r"\\title\s*\{[^}]", self.analysis) and not re.search(r"\\maketitle", self.analysis):
            self.add("info", "missing_maketitle",
                     "A title is declared but \\maketitle is never called.",
                     fix="Call \\maketitle after \\begin{document}, or remove the title if the template handles it.")

    def check_placeholders(self):
        patterns = [
            (r"\bTODO\b", "TODO"), (r"\bFIXME\b", "FIXME"), (r"\bXXX\b", "XXX"),
            (r"\bTBD\b", "TBD"), (r"待补", "待补"),
            (r"\?\?", "??"), (r"\\todo\b", "\\todo"),
        ]
        for pattern, label in patterns:
            for m in re.finditer(pattern, self.analysis):
                self.add("warning", "placeholder",
                         "Unresolved placeholder '%s' remains in the source." % label,
                         offset=m.start(),
                         fix="Resolve it, or mark it explicitly as a limitation in result.json.")
        for m in re.finditer(r"待确认|需人工确认|HUMAN CHECK", self.analysis):
            self.add("info", "uncertainty_marker",
                     "Text is marked for human confirmation; make sure it is also listed "
                     "in result.json uncertainties.",
                     offset=m.start())

    def check_files(self):
        graphics_dirs = [self.root_dir]
        for args, _start, _end in command_args(self.analysis, "graphicspath", max_args=1):
            for part in re.findall(r"\{([^}]*)\}", args[0]):
                graphics_dirs.append(os.path.join(self.root_dir, part))
        for m in re.finditer(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}", self.analysis):
            name = m.group(1).strip()
            if name.startswith(("http://", "https://")):
                self.add("warning", "remote_graphic",
                         "External graphic '%s' will not be available offline." % name,
                         offset=m.start())
                continue
            if not self._find_graphic(name, graphics_dirs):
                self.add("error", "missing_graphic",
                         "Graphics file not found: %s" % name,
                         offset=m.start(),
                         fix="Put the real figure under the project, fix the path/case, or add \\graphicspath.")

    def _find_graphic(self, name, dirs):
        exts = ("", ".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg")
        for base in dirs:
            for ext in exts:
                path = name if os.path.isabs(name) else os.path.join(base, name + ext)
                if os.path.isfile(path):
                    return path
        return None

    def check_privacy_and_paths(self):
        for pattern, label in (
            (r"[A-Za-z]:[\\/]", "Windows absolute path"),
            (r"/home/[^/\s]+/", "POSIX home path"),
            (r"/Users/[^/\s]+/", "macOS home path"),
            (r"file://", "file:// URL"),
        ):
            for m in re.finditer(pattern, self.analysis):
                self.add("warning", "absolute_path",
                         "%s found; this hurts reproducibility." % label,
                         offset=m.start(),
                         evidence=self.analysis[m.start():m.start() + 80],
                         fix="Use a path relative to the project root.")
        # obvious secrets
        for pattern, label in (
            (r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}", "credential-like string"),
        ):
            for m in re.finditer(pattern, self.analysis):
                self.add("error", "possible_secret",
                         "%s found in the source: never submit credentials." % label,
                         offset=m.start(),
                         fix="Remove the value and load it from the environment if truly needed.")

    def check_engine_hints(self):
        non_ascii = any(ord(ch) > 127 for ch in self.analysis)
        has_cjk = any(
            "\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf"
            or "\u3040" <= ch <= "\u30ff" or "\uac00" <= ch <= "\ud7af"
            for ch in self.analysis
        )
        names = set(re.findall(r"\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", self.analysis))
        flat = set()
        for item in names:
            for name in item.split(","):
                flat.add(name.strip())
        cjk_ready = any(name in flat for name in ("fontspec", "ctex", "xeCJK"))
        if has_cjk and not cjk_ready:
            self.add("warning", "encoding_hint",
                     "CJK characters are present but no fontspec/ctex/xeCJK setup was found.",
                     fix="Use XeLaTeX/LuaLaTeX with fontspec/ctex, or ensure the template already handles CJK.")
        elif non_ascii and not cjk_ready and "inputenc" not in flat:
            self.add("warning", "encoding_hint",
                     "Non-ASCII characters are present but no fontspec/ctex/inputenc setup was found.",
                     fix="Use XeLaTeX/LuaLaTeX with fontspec, or declare \\usepackage[utf8]{inputenc} for Latin accents.")
        if "fontspec" in flat or "unicode-math" in flat or "xeCJK" in flat:
            self.add("info", "engine_hint",
                     "fontspec/unicode-math/xeCJK require XeLaTeX or LuaLaTeX.",
                     fix="Compile with xelatex or lualatex; pdflatex will fail.")

    # ------------------------------------------------------------------ run
    def run(self):
        self.check_includes()
        self.check_balance()
        self.check_environments()
        self.check_labels_and_refs()
        self.check_citations()
        self.check_tables()
        self.check_math()
        self.check_preamble()
        self.check_template_fields()
        self.check_placeholders()
        self.check_files()
        self.check_privacy_and_paths()
        self.check_engine_hints()
        errors = sum(1 for i in self.issues if i["severity"] == "error")
        warnings = sum(1 for i in self.issues if i["severity"] == "warning")
        infos = sum(1 for i in self.issues if i["severity"] == "info")
        return {
            "schema": "latex-audit/v1",
            "root": self.root,
            "root_dir": self.root_dir,
            "summary": {"errors": errors, "warnings": warnings, "info": infos,
                        "total": len(self.issues), "truncated": len(self.issues) >= MAX_ISSUES},
            "status": "error" if errors else ("warning" if warnings else "ok"),
            "issues": self.issues,
        }


def _escaped_at(text, index):
    n = 0
    j = index - 1
    while j >= 0 and text[j] == "\\":
        n += 1
        j -= 1
    return n % 2 == 1


def mask_verbatim(text):
    """Blank out verbatim-like regions while preserving offsets/newlines."""
    out = list(text)
    patterns = [
        r"\\begin\{verbatim\}.*?\\end\{verbatim\}",
        r"\\begin\{Verbatim\}.*?\\end\{Verbatim\}",
        r"\\begin\{lstlisting\}.*?\\end\{lstlisting\}",
        r"\\begin\{minted\}(?:\[[^\]]*\])?\{[^}]*\}.*?\\end\{minted\}",
    ]
    spans = []
    for pat in patterns:
        for m in re.finditer(pat, text, re.S):
            spans.append((m.start(), m.end()))
    for m in re.finditer(r"\\verb\*?([^A-Za-z\s])(.*?)\1", text, re.S):
        spans.append((m.start(), m.end()))
    for start, end in spans:
        for i in range(start, min(end, len(out))):
            if out[i] != "\n":
                out[i] = " "
    return "".join(out)


def count_columns(spec):
    n = 0
    i = 0
    while i < len(spec):
        ch = spec[i]
        if ch in "lcrXS":
            n += 1
            i += 1
        elif ch in "pmbPMB":
            n += 1
            _content, end = parse_braced(spec, i + 1)
            i = end if _content is not None else i + 1
        elif ch == "*":
            num, end = parse_braced(spec, i + 1)
            inner, end2 = parse_braced(spec, end) if num is not None else (None, end)
            if num is not None and inner is not None:
                try:
                    n += max(0, int(num.strip())) * count_columns(inner)
                except ValueError:
                    n += count_columns(inner)
                i = end2
            else:
                i += 1
        elif ch in "@!><":
            # @{...}, !{...}, >{...}, <{...}: does not add a column
            j = i + 1
            while j < len(spec) and spec[j] in " \t":
                j += 1
            _content, end = parse_braced(spec, j)
            i = end if _content is not None else j + 1
        else:
            i += 1
    return n


def split_table_rows(body):
    rows = []
    depth = 0
    start = 0
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "{" and not _escaped_at(body, i):
            depth += 1
        elif ch == "}" and not _escaped_at(body, i):
            depth = max(0, depth - 1)
        elif ch == "\\" and i + 1 < len(body) and body[i + 1] == "\\" and depth == 0:
            rows.append({"text": body[start:i], "start": start})
            i += 2
            start = i
            continue
        i += 1
    if body[start:].strip():
        rows.append({"text": body[start:], "start": start})
    return rows


def count_cells(row):
    # Count alignment tabs; \multicolumn{n} consumes n columns.
    if row.count("&") == 0 and "\\multicolumn" not in row:
        return 1
    cells = row.count("&") + 1
    for m in re.finditer(r"\\multicolumn\s*\{(\d+)\}", row):
        try:
            cells += max(0, int(m.group(1)) - 1)
        except ValueError:
            pass
    return cells


def print_human(report):
    s = report["summary"]
    print("LaTeX audit: %s (errors=%d warnings=%d info=%d)" %
          (report["status"], s["errors"], s["warnings"], s["info"]))
    print("root: %s" % report["root"])
    for issue in report["issues"][:60]:
        loc = ""
        if issue.get("file"):
            loc = " [%s:%s]" % (issue["file"], issue.get("line") or "?")
        print("  %-7s %-28s %s%s" % (issue["severity"], issue["code"],
                                     issue["message"], loc))
        if issue.get("fix"):
            print("          fix: %s" % issue["fix"])
    if len(report["issues"]) > 60:
        print("  ... %d more issues (see JSON report)" % (len(report["issues"]) - 60))


def main():
    parser = argparse.ArgumentParser(description="Static audit of a LaTeX project.")
    parser.add_argument("--root", default=".", help="Root .tex file or project directory.")
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--strict", action="store_true", help="Exit 1 on warnings too.")
    args = parser.parse_args()

    root = find_root_tex(args.root)
    if not root:
        print("ERROR: no .tex file with \\documentclass found under %s" % args.root,
              file=sys.stderr)
        report = {"schema": "latex-audit/v1", "root": os.path.abspath(args.root),
                  "status": "error", "summary": {"errors": 1, "warnings": 0,
                                                 "info": 0, "total": 1, "truncated": False},
                  "issues": [{"severity": "error", "code": "no_root",
                              "message": "No root .tex with \\documentclass found.",
                              "file": None, "line": None,
                              "fix": "Pass --root path/to/main.tex."}]}
    else:
        report = Auditor(root).run()

    print_human(report)
    if args.json_out:
        write_json(args.json_out, report)
        print("wrote: %s" % args.json_out)
    if report["summary"]["errors"]:
        return 1
    if args.strict and report["summary"]["warnings"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
