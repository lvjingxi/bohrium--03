# 编译修复处方（20 条）

本文件是 `repair_latex.py` 的规则说明，也是人工兜底时的检查表。原则：**先复现，再定位第一条根因，只做最小修复，重编译验证**。不要删内容来消灭错误，不要用 `\resizebox`/`\sloppy` 掩盖版式问题。

## 通用闭环

```text
build_report.json / .log
  → 第一条 error 的 file:line + category
  → 只改这一处（或补一个宏包/列定义）
  → 重新 tex_audit + build
  → 最多 3 轮；仍失败就记录根因、交 partial，转人工
```

日志里同时出现多条错误时，**后面的错误常常是第一条的级联**。先修第一条，不要同时改五处。

## 1. `File 'x.cls' not found` / `File 'x.sty' not found`

- 识别：`! LaTeX Error: File 'journal.cls' not found.`
- 最小修复：在 `/input`、模板目录、`TEXINPUTS` 里找同名文件；找到就复制到根 `.tex` 同目录，或在导言区加 `\makeatletter\def\input@path{{template/}}\makeatother`。找不到就报告缺文件。
- 禁止：用 `article` 冒充期刊模板；删掉模板必填结构。

## 2. `Package x Error: ... not installed` / `x.sty not found`

- 识别：`! LaTeX Error: File 'booktabs.sty' not found.`
- 最小修复：`kpsewhich booktabs.sty` 确认；能安装就 `tlmgr install booktabs`；不能联网时改用等价标准写法（如手写 `\hline`），并在 `changes.json` 记录。
- 禁止：为了编译通过删掉整个表格/公式。

## 3. `Undefined control sequence`

- 识别：`! Undefined control sequence.` 下一行 `l.42 \toprule`
- 最小修复：查该命令属于哪个宏包（`\toprule`→booktabs，`\multirow`→multirow，`\SI`→siunitx，`\cref`→cleveref，`\includegraphics`→graphicx），在导言区加一次 `\usepackage`。
- 禁止：把命令替换成看起来相似但语义不同的命令而不记录。

## 4. `Option clash for package x`

- 识别：`! LaTeX Error: Option clash for package xcolor.`
- 最小修复：全篇只保留一次 `\usepackage[options]{x}`，把选项合并到第一次加载；删除后面的重复加载。
- 禁止：反复改选项试错。

## 5. `Extra alignment tab has been changed to \cr`

- 识别：表格某行 `&` 数量大于列定义。
- 最小修复：数表头与每行的 `&`；把列定义补到最大列数（`\begin{tabular}{lccc}`），或用 `\multicolumn{n}{c}{...}` 合并；宽表改 `tabularx`/`longtable`。
- 禁止：`\resizebox{\textwidth}{!}{...}` 把字缩到不可读。

## 6. `Misplaced \noalign`

- 识别：`\toprule`/`\midrule`/`\hline` 出现在行内或 `\multicolumn` 之后。
- 最小修复：把 booktabs 规则移到行首、`\\` 之后；确认 `\toprule` 在第一个数据行之前。
- 禁止：删掉所有横线来绕过。

## 7. `Missing $ inserted`

- 识别：正文里出现 `_`、`^`、`\alpha`、`%` 等数学符号。
- 最小修复：把符号包进 `$...$` 或 `\(...\)`；检查未配对的 `$`；百分号写成 `\%`。
- 禁止：全局删除下标/上标。

## 8. `Runaway argument`

- 识别：某个 `{` 或 `\newcommand` 没有闭合，TeX 吞掉了后文。
- 最小修复：看 `l.N` 前后 20 行，配平花括号与 `\end{...}`；用编辑器括号匹配，不要凭感觉。
- 禁止：在文件末尾补一堆 `}` 碰运气。

## 9. `Citation 'x' on page ... undefined`

- 识别：`.aux` 中没有该 key，或 `.bib` 没有条目。
- 最小修复：核对 key 拼写；运行 `bibtex`/`biber`；再编译 2 遍；key 确实不存在就删引用或标 `missing`。
- 禁止：手写假 `.bbl` 或凭记忆补 DOI/卷期。

## 10. `Reference 'x' on page ... undefined`

- 识别：`\ref`/`\eqref` 的 label 未写入 `.aux`。
- 最小修复：检查 `\label` 拼写与位置（放在 `\caption` 之后）；再编译 2 遍；确认 `\label` 不在被注释掉的分支里。
- 禁止：把 `\ref` 改成手写数字。

## 11. `Rerun to get cross-references right`

- 识别：最后一轮仍有 rerun 提示。
- 最小修复：再跑 1–2 轮；确认 `.aux`/`.bbl` 与主文件在同一输出目录；`latexmk` 通常会自动处理。
- 禁止：把警告当成功；PDF 里出现 `??` 就是没收敛。

## 12. `Font ... not found` / `Font shape ... undefined`

- 识别：`! Font \TU... not loadable` 或 `Font shape ... undefined`.
- 最小修复：切 `xelatex`/`lualatex` + `fontspec`；用 `fc-list` 找已安装字体；在 `\setmainfont{...}` 写真实字体名；记录替代字体。
- 禁止：伪造字体文件或静默换成别的字形。

## 13. `Unicode character ... not set up`

- 识别：pdflatex 遇到中文、希腊字母、特殊符号。
- 最小修复：切 XeLaTeX/LuaLaTeX + `ctex`/`fontspec`；或把字符转义/替换为数学命令；记录引擎变化。
- 禁止：把中文删成拼音来“通过编译”。

## 14. `File 'fig.png' not found`

- 识别：`\includegraphics{fig}` 的相对路径不对。
- 最小修复：在 `/input` 里按 basename 找图，改成真实相对路径；或用 `\graphicspath{{figures/}}`；确认扩展名（`.pdf`/`.png`）。
- 禁止：用空白图或截图占位冒充原图。

## 15. `Overfull \hbox`

- 识别：警告，通常不致命；只有当内容被裁切或压到页边时才处理。
- 最小修复：调整列宽（`tabularx` 的 `X`）、允许断词、改写长公式、缩小图片到合理宽度。
- 禁止：全局 `\sloppy` 或 `\resizebox` 掩盖所有溢出。

## 16. `Too many unprocessed floats`

- 识别：图/表太多，LaTeX 的浮动体队列满。
- 最小修复：调整 `\begin{figure}[htbp]` 位置；用 `\clearpage` 分段；必要时 `\usepackage{placeins}` + `\FloatBarrier`。
- 禁止：把图全改成 `[H]` 造成大片空白。

## 17. `TeX capacity exceeded`

- 识别：超大表格、递归宏、深嵌套。
- 最小修复：拆表、减少递归、用 `longtable` 分页；不要盲目调大内存。
- 禁止：删掉半个文档。

## 18. `restricted \write18` / `shell escape`

- 识别：minted、svg、某些绘图宏包需要 `--shell-escape`。
- 最小修复：预生成外部文件；或仅在环境允许时开 `--shell-escape` 并记录；否则改用不依赖 shell 的等价方案。
- 禁止：默认开启 shell escape 跑未知代码。

## 19. biblatex/biber 与 bibtex 混用

- 识别：`.bcf` 存在但仍跑 bibtex；或 `\bibliography` 与 `\addbibresource` 混用。
- 最小修复：biblatex → `biber` + `\addbibresource{refs.bib}` + `\printbibliography`；传统 BibTeX → `\bibliography{refs}` + `\bibliographystyle{...}`。只选一种。
- 禁止：同时保留两套参考文献系统。

## 20. 引擎/模板不匹配

- 识别：模板要求 XeLaTeX（`fontspec`/`ctex`），却用 pdflatex；或模板要求 `lualatex`。
- 最小修复：读模板 README/`.cls` 注释，按模板指定引擎；在 `result.json.verification.compile.engine` 记录实际引擎与版本。
- 禁止：声称“可编译”但没有真实引擎日志。

## 什么时候停

- 3 轮仍失败：在 `result.json` 写 `partial`，`limitations` 写明 `file:line`、根因、已尝试的修复、需要人工确认的点。
- 缺 `.cls`/字体/宏包且无法安装：同样 `partial`，不要用替代模板冒充。
- 编译成功但仍有 `??`/undefined citation：不能标 `success`；先修引用，或如实标 `partial`。
