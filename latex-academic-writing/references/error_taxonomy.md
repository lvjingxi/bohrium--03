# LaTeX 编译错误分类与修复表

`build_latex.py` 会把日志归入下列类别。先看 `first_error` 的 `category` 与 `root_cause`，再看完整日志；不要只修第一条表面错误。

## 1. 文件/宏包/类

| 日志信号 | 类别 | 根因 | 最小修复 | 不要做 |
|---|---|---|---|---|
| `File 'x.cls' not found` | missing_package_or_class | 模板类不在 TeX 搜索路径 | 在 `/input`、模板目录查找；设 `TEXINPUTS` 或复制到工程根 | 用 `article` 冒充目标模板 |
| `File 'x.sty' not found` | missing_package_or_class | 宏包未安装/路径不对 | `kpsewhich x.sty`；`tlmgr install`；或改用等价标准宏包并记录 | 删掉依赖该宏包的内容 |
| `I can't find file 'fig.png'` | missing_file | 图片/输入文件路径错误 | 修相对路径/大小写/扩展名；`\graphicspath` | 用占位图冒充真实图 |
| `File 'refs.bib' not found` | missing_file | bib 路径错误 | 放对位置；`\bibliography{...}` 用相对路径 | 手写假文献 |

## 2. 语法与环境

| 日志信号 | 类别 | 根因 | 最小修复 |
|---|---|---|---|
| `Undefined control sequence` | undefined_command | 命令拼错或宏包缺失 | 查第一个未定义命令；补 `\usepackage` 或改拼写 |
| `Runaway argument?` | runaway_argument | 花括号/环境参数未闭合 | 从报错行向上找未闭合的 `{`/`\begin` |
| `Missing $ inserted` | math_mode | 数学符号在文本模式，或 `$` 不配对 | 包 `$...$` 或修不配对的 `$` |
| `Missing } inserted` / `Extra }` | brace | 花括号不平衡 | 用编辑器括号匹配；检查表格与 `\newcommand` |
| `\begin{...} ended by \end{...}` | env_mismatch | 环境嵌套错误 | 按栈修复 `\begin`/`\end` |
| `Emergency stop` | fatal | 前面有更早的根因 | 看 `Emergency stop` 上方的第一条错误 |

## 3. 表格与浮动体

| 日志信号 | 类别 | 根因 | 最小修复 |
|---|---|---|---|
| `Extra alignment tab has been changed to \cr` | table_alignment | 行内 `&` 多于列定义 | 数列定义；合并单元格用 `\multicolumn{n}{...}` |
| `Misplaced \noalign` | table_alignment | `\toprule`/`\midrule` 放在行内或位置错误 | 规则命令放在行间，紧跟 `\\` 之后 |
| `LaTeX Error: Float(s) lost` | float | 浮动体在错误位置或过多 | 调整 `[htbp]`；宽表用 `longtable` |
| `Overfull \hbox (xxpt too wide)` | layout_warning | 表格/公式过宽 | 调列宽、`tabularx`、换行、缩字号；不要默认 `\resizebox` |

宽表策略优先级：

1. `tabularx` + `X` 列；
2. `longtable` 跨页；
3. 缩短表头/合并列；
4. 最后才考虑 `\small`/`\footnotesize`；
5. `\resizebox` 只作为最后手段，且记录原因（它会改变字号，影响可读性）。

## 4. 引用与参考文献

| 日志信号 | 类别 | 根因 | 最小修复 |
|---|---|---|---|
| `Citation 'x' undefined` | undefined_citation_or_reference | key 不在 `.bib`/`.bbl`，或 bib 未运行 | 对账 key；运行 bibtex/biber；再编译两遍 |
| `Reference 'x' undefined` | undefined_citation_or_reference | label 未写进 `.aux`，或 key 拼错 | 补 `\label`；再编译两遍 |
| `There were undefined references` | undefined_citation_or_reference | 多遍未收敛 | 检查 `.aux`/`.bbl` 是否在输出目录；bib 后端是否匹配 |
| `I found no \citation commands` | bib | 正文没有 cite 或 aux 未生成 | 确认 `\cite`；先跑一遍引擎再跑 bibtex |
| `biblatex: Please rerun LaTeX` | bib | biblatex 需要更多轮次 | 再跑 1–2 遍；确认 `biber` 而非 `bibtex` |

多遍顺序（手动引擎）：

```text
xelatex main.tex
biber main        # 或 bibtex main
xelatex main.tex
xelatex main.tex
```

`latexmk` 会自动处理；若手动跑，务必让 `.aux`/`.bbl` 与主文件在同一输出目录。

## 5. 字体与编码

| 日志信号 | 类别 | 根因 | 最小修复 |
|---|---|---|---|
| `Font ... not found` | font_or_encoding | 字体未安装/引擎不匹配 | 换 `xelatex`/`lualatex`；用系统已有字体；记录字体名 |
| `Font shape ... undefined` | font_or_encoding | 缺字重/字形 | 用 `\textbf` 的替代字形；或换字体 |
| `Unicode character ... not set up` | font_or_encoding | pdfLaTeX 遇到非 ASCII | 换 XeLaTeX/LuaLaTeX + `fontspec`/`ctex`；或转义 |
| `inputenc Error: Unicode char` | font_or_encoding | 编码声明不匹配 | 统一 UTF-8；Xe/Lua 下移除 `inputenc` |
| `Package fontspec Error: ... requires XeTeX or LuaTeX` | font_or_encoding | 引擎错误 | 用 `xelatex`/`lualatex` |

中文字体策略：

- 有 `ctex` 文档类/宏包时优先用它；
- 没有时用 `fontspec` + 系统字体（如 Noto Serif CJK SC / Fandol）；
- 不要静默把中文替换成拼音或图片。

## 6. 宏包冲突与顺序

| 日志信号 | 类别 | 根因 | 最小修复 |
|---|---|---|---|
| `Option clash for package x` | package_conflict | 同一宏包用不同选项加载两次 | 只加载一次，合并选项 |
| `Command \x already defined` | package_conflict | 两个宏包定义同一命令 | 用 `\providecommand`/`\renewcommand` 前先查；调整加载顺序 |
| `hyperref` 相关重复定义 | package_conflict | hyperref 加载过早 | 把 hyperref 放导言区靠后；cleveref 在其后 |

常见顺序：`amsmath` → `unicode-math`（如用）→ `graphicx`/`booktabs`/`tabularx` → `hyperref` → `cleveref`。

## 7. 容量、超时与外部命令

| 日志信号 | 类别 | 根因 | 最小修复 |
|---|---|---|---|
| `TeX capacity exceeded` | capacity | 宏递归/巨大表格/内存 | 拆分表格；减少递归；简化宏 |
| `No room for a new \write` | capacity | 宏包/浮动体过多 | 减少 `\write` 使用；合并文件 |
| `restricted \write18 enabled` | shell_escape | 需要外部命令 | 预生成外部文件；或按环境允许开启 `--shell-escape` 并记录 |
| 构建超过 180s | timeout | 大图/慢宏包/死循环 | 缩小范围、禁用慢宏包、提高超时重试一次 |

## 8. 诊断方法

1. **最小复现**：把报错环境复制到最小 `.tex`，确认是否独立报错。
2. **二分注释**：注释掉后半段，逐步缩小；不要一次改十处。
3. **看 `.log` 而不是只看终端**：`-file-line-error` 给出 `file:line: message`。
4. **区分 error 与 warning**：`Overfull`/`Underfull` 通常是 warning；`!` 开头是 error。
5. **一次只修一个根因**：修完重编译，保留日志；否则无法判断哪次改动生效。
6. **记录引擎与版本**：`xelatex --version`、`kpsewhich x.sty`、字体名；复现性评分需要这些。

## 9. 不可修复时的诚实交付

- 缺模板类/字体/宏包且无法安装：交付可编辑源码 + 静态审计 + 明确 `status: partial`，在 `limitations` 写清缺什么、尝试过什么。
- 材料本身矛盾：保留两个值，标 `conflict`，不要替作者选。
- 编译环境完全缺失：`verification.compile.status = "no_engine"`，不要写 `success`，不要伪造 PDF。
