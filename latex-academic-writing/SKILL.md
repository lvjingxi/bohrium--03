---
name: latex-academic-writing
description: "LaTeX academic writing and compilation skill for fixed-source tasks: read case.json/task.md and actual materials, build a source-backed fact ledger, write or repair editable .tex/.bib deliverables, compile with a real TeX engine and triage errors by root cause, verify formulas/tables/citations/template fields, then emit result.json with evidence, change records, uncertainty and honest status. Use for academic writing, revision, formatting, citation, bilingual or structured LaTeX deliverables."
version: 2.0.0
license: MIT
tags: [latex, academic-writing, compilation, compile-repair, citation, bilingual, reproducibility]
---

# LaTeX 学术写作与编译 Skill

## 0. 何时使用

当任务满足以下任一条件时加载本 Skill：

- 依据固定科研材料生成、改写、校对学术稿件（摘要、引言、方法、结果、讨论、图注、表格说明）。
- 修复 LaTeX 工程的编译错误、公式、表格、交叉引用、参考文献或模板适配问题。
- 把已有稿件迁入期刊/会议/学位论文模板，并保持版式与必填项合规。
- 做中英双语、术语一致、结构化写作产物，并要求逐条回溯来源。
- 需要交付“可编辑源码 + 可编译产物 + 来源映射 + 修改记录”，而不是一段无法编译的片段或截图。

不适用：纯图片生成、与固定材料无关的自由创作、需要外部联网检索且题面未提供来源的写作。

## 1. 输入、工作区与交付

平台在运行时提供：

| 路径 | 用途 |
|---|---|
| `/input/case.json` | 案例标识、任务说明、材料清单、约束、`output_contract` |
| `/input/task.md` | 题面与交付要求 |
| `/input/**` | 实际科研材料（PDF、数据、模板、`.tex`、`.bib`、图片等） |

你必须在：

- `/app/work/` 下工作：解包、草稿、编译中间文件、证据台账。
- `/app/output/` 下交付：最终可编辑产物、编译产物、`result.json`、证据与修改记录。

**硬性要求**

1. **先读实际文件，再写作。** 不根据文件名、领域标签或常识补造数据。
2. **每个数字、术语、引用、图表和关键论断都要能回到来源。** 来源写到文件 + 定位（页码/章节/表号/行号）+ 原文短引。
3. **编译是硬门槛。** 声称“可编译”必须有真实引擎、真实日志和真实 PDF；没有引擎就如实报告 `no_engine`，不得伪造。
4. **交付可编辑源码。** `.tex`、`.bib`、图片源文件、必要的类/样式文件；PDF 是产物，不是唯一交付物。
5. **状态诚实。** 完成不了就交 `partial` 或 `failed`，写明缺口、冲突和需人工确认项。
6. **不提交预制答案。** 本 Skill 只提供流程、脚本和检查器；正式案例内容由平台提供。

## 2. 快速路径（推荐，先跑这个）

Skill 安装在 `/skills/weekly-skill`。一次运行只处理一个案例：`/input/case.json`、`/input/task.md` 与 `/input/**` 材料。下面的命令在 `/app` 下执行；若环境没有 `python3`，把命令里的 `python3` 换成 `python`。

### 2.1 先跑机械管线（只准备与诊断，不改内容）

```bash
export SKILL_DIR=/skills/weekly-skill
python3 "$SKILL_DIR/scripts/pipeline.py" pre \
  --input /input --work /app/work --case /input/case.json --task /input/task.md
```

它一次完成：

1. 把 `/input` 复制到 `/app/work/tex`（**不修改 `/input`**），保留相对路径，解包压缩材料；
2. 找到含 `\documentclass` 的根 `.tex`，没有就明确报告 `no_root_tex`；
3. `tex_audit.py` 静态审计；
4. `repair_latex.py --apply` 真实编译 → 分类第一条根因 → 只做安全的最小修复 → 重编译（最多 3 轮）；每一处自动改动都带 before/after/原因/日志行；
5. `build_latex.py` 再编译一次，留下完整 `build_report.json`；
6. `fact_check.py` 核对数字与引用。

产物：`/app/work/stage_report.json`、`audit.json`、`build_report.json`、`repair_report.json`、`fact_check.json`。先读这些报告，再决定写什么；**不要跳过编译报告直接声称成功**。

### 2.2 读材料、写内容

1. 读 `stage_report.json` 的 `root_tex` 与 `input_inventory`；逐个打开实际材料，不按文件名猜内容。
2. 把数字、单位、引用、术语写入 `/app/work/facts.json`（来源必须到文件 + 页码/章节/表号 + 原文短引）。
3. 在 `/app/work/tex/<root>.tex` 写作或修复；每条改动写入 `/app/work/changes.json`（`file`、`locator`、`before`、`after`、`reason`、`source_id`）。
4. 写完再跑一次 `pipeline.py pre`，让审计、编译与事实核验针对最终稿重跑。

### 2.3 交付与自检（必跑）

```bash
python3 "$SKILL_DIR/scripts/pipeline.py" post \
  --case /input/case.json --work /app/work --output /app/output
```

`post` 会：复制可编辑工程与**本次真实构建**的 PDF 到 `/app/output`；把 `facts/changes/audit/build/repair/fact_check` 复制到 `output/evidence/`；由 `finalize_result.py` 从实际产物生成 `result.json`（自动补齐 `output_contract` 字段、写入真实状态与哈希）；最后跑 `verify_outputs.py`。退出码非 0 时，按 `output/evidence/verification.json` 的 `errors` 逐项修复后重跑，不要跳过。

### 2.4 手工模式（需要单步控制时）

```bash
python3 "$SKILL_DIR/scripts/stage_input.py" --input /input --work /app/work
python3 "$SKILL_DIR/scripts/init_workspace.py" --case /input/case.json --task /input/task.md --work /app/work
python3 "$SKILL_DIR/scripts/tex_audit.py" --root /app/work/tex/main.tex --json-out /app/work/audit.json
python3 "$SKILL_DIR/scripts/repair_latex.py" --root /app/work/tex/main.tex --outdir /app/work/build --json-out /app/work/repair_report.json --apply
python3 "$SKILL_DIR/scripts/build_latex.py" --root /app/work/tex/main.tex --outdir /app/work/build --json-out /app/work/build_report.json
python3 "$SKILL_DIR/scripts/fact_check.py" --tex /app/work/tex/main.tex --facts /app/work/facts.json --json-out /app/work/fact_check.json
python3 "$SKILL_DIR/scripts/finalize_result.py" --case /input/case.json --work /app/work --output /app/output
python3 "$SKILL_DIR/scripts/verify_outputs.py" --case /input/case.json --output /app/output --result /app/output/result.json
```

### 2.5 三种常见案例的最短路径

| 案例形态 | 先做什么 | 再做什么 | 交付证据 |
|---|---|---|---|
| 编译错误/模板迁移 | `pipeline.py pre`，读 `repair_report.json` | 按 `file:line` 做剩余最小修复，重跑 `pre` | 修复前后日志、`changes.json`、PDF |
| 依据材料写作/改写 | `stage_input.py` + 读材料 + 建 `facts.json` | 写 `.tex`，跑 `pre`，再 `post` | 事实映射、before/after、PDF |
| 引用/表格/公式/双语 | `pre` 的审计与事实核验 | 只改报告点名的 key/label/列数/术语，重跑 | 对账表、术语表、未解析项 |

**交付硬门槛**：`result.json` 的 `case_id` 与案例一致；`output_contract` 字段齐全；可编辑 `.tex` 存在；声称编译成功时 PDF 必须来自本次真实构建；每个数字/引用有来源或明确标为不确定。

## 3. 标准流程（S0–S8）

### S0 读取与清点（必做）

1. 完整读取 `/input/task.md` 与 `/input/case.json`。
2. 运行 `init_workspace.py`，它会：
   - 列出 `/input` 下所有文件的大小与 SHA-256；
   - 提取 `case_id`、`output_contract`、约束、模板与期望产物；
   - 生成 `/app/work/case_summary.json`、`facts.json`、`result_draft.json`。
3. 若 `case.json` 含多个材料文件，逐个打开确认实际内容；PDF 用平台提供的文本/渲染工具读取，**不要假设 PDF 有预抽取答案层**。
4. 记录：任务类型、目标读者、体裁、语言、格式/模板、必须保留的原文事实、禁止新增的内容、输出路径与字段。

### S1 任务分类与路由

按 `case.json` 的 `task_type`/`deliverable`/`constraints` 选择主路径；字段缺失时按题面判断。不要只看标题。

| 任务形态 | 主路径 | 必交证据 |
|---|---|---|
| 从材料生成章节/全文 | 事实台账 → 提纲 → 写作 → 编译 | 事实映射、引用映射、编译日志 |
| 改写/润色/压缩/扩写 | 差异清单 → 逐段改写 → 原意核对 | before/after、原意保持说明 |
| 校对（语言/时态/术语） | 错误清单 → 最小改动 → 复核 | 每条改动的原因与位置 |
| 公式/表格/交叉引用修复 | 复现错误 → 根因 → 最小修复 → 重编译 | 错误前后日志、修复差异 |
| 参考文献/.bib 同步 | 正文 key ↔ bib 条目对账 → 补/删/改 → 多遍编译 | 对账表、未解析项 |
| 模板适配/迁移 | 模板必填项清单 → 内容映射 → 版式检查 | 模板清单、必填项状态 |
| 双语/术语一致 | 术语表 → 段落对齐 → 回译核验 | 术语表、对齐表、回译问题 |
| 结构化写作产物 | 读 `output_contract` → 按 schema 填充 → 校验 | 字段覆盖表、来源映射 |
| 编译错误诊断 | 复现 → 日志分类 → 根因 → 修复 → 验证 | 原始日志、分类、修复命令 |

### S2 建立事实台账（写作前）

在 `/app/work/facts.json` 中逐条记录。格式见 `references/output_contract.md`，最小结构：

```json
{
  "case_id": "CASE_ID",
  "facts": [
    {
      "id": "F001",
      "claim": "该句要表达的事实",
      "value": "3.2",
      "unit": "%",
      "source": {"file": "input/paper.pdf", "locator": "p.4 Table 2", "quote": "3.2%"},
      "status": "verified"
    }
  ],
  "citations": [
    {"key": "smith2020", "source": "input/refs.bib", "locator": "entry smith2020", "quote": "作者/年份/标题"}
  ],
  "conflicts": [],
  "gaps": []
}
```

规则：

- 数字、单位、样本量、p 值、年份、公式系数、表内数值都要有 `source`。
- 引用只使用材料中真实存在的文献；不要凭记忆补 DOI、卷期或页码。
- 材料冲突时保留两个值，标 `status: "conflict"`，在正文用限定语或列入 `uncertainties`，不要擅自选一个。
- 材料不足时标 `status: "gap"`，在交付中明确“材料未提供”，不要补造。
- 术语表单独放 `facts.json` 的 `terms` 字段（源术语、目标术语、来源、适用范围）。

### S3 写作或修复

1. 在 `/app/work/tex/` 下建立工程；主文件建议 `main.tex`。
2. 保留模板/原文的类文件、样式、宏包与命令；不要为了“能编译”而删掉模板必填结构。
3. 每个改动写入 `/app/work/changes.json`：`file`、`locator`、`before`、`after`、`reason`、`source_id`。
4. 写作时优先保证：
   - 事实与来源一致（S2 台账）；
   - 公式符号、编号、单位、正斜体与原文一致；
   - 表格数值、列数、对齐、列宽与表头一致；
   - `\cite`/`\ref`/`\label` 可解析；
   - 模板必填项齐全。
5. 不确定处用明确标记（如 `\textbf{[待确认: ...]}`）并在 `uncertainties` 中登记；不要用模糊措辞掩盖缺口。

### S4 静态审计

```bash
python3 "$SKILL_DIR/scripts/tex_audit.py" --root /app/work/tex/main.tex \
  --json-out /app/work/audit.json
```

检查：环境/花括号/数学定界符平衡、未定义引用与文献、重复 label、表格列数与 `&` 不匹配、图片/`.bib` 文件缺失、模板必填项为空、占位符、编码与引擎不匹配、常见过时命令。

- `severity: error` 必须修复后重跑。
- `severity: warning` 逐条判断；不要为了清零而破坏原文语义。
- 审计是启发式静态检查，不替代真实编译。

### S5 编译闭环（核心）

```bash
python3 "$SKILL_DIR/scripts/build_latex.py" --root /app/work/tex/main.tex \
  --outdir /app/work/build --json-out /app/work/build_report.json
```

脚本行为：

1. 自动发现 `latexmk`、`xelatex`、`lualatex`、`pdflatex`、`tectonic`、`bibtex`、`biber`。
2. 优先 `latexmk`（自动多遍与 bib），否则按引擎多遍编译；输出目录与源码目录分离，避免污染。
3. 用 `-file-line-error -interaction=nonstopmode` 收集完整错误，不只停在第一条。
4. 解析 `.log`，输出 `errors[]`、`warnings[]`、`first_error`、`root_cause`、`suggested_fix`、`log_path`、`pdf_path`。
5. 退出码：`0` 成功；`1` 编译失败；`2` 无引擎/无法运行；`3` 超时。

修复循环（最多 3 轮，避免无限试错）：

```text
读取 build_report.json
  → 取 first_error + root_cause + file:line
  → 只做最小修复（补宏包/改命令/修表格列数/补 label/换引擎）
  → 重新 tex_audit + build
  → 直到 success，或明确记录无法修复的根因
```

错误分类与处置见 `references/error_taxonomy.md`。关键原则：

- **不要删除内容来消除错误**，除非题面允许且已记录。
- **不要用 `\resizebox` 掩盖宽表溢出**；优先 `tabularx`/`longtable`/调整列定义。
- **不要用 `\textwidth` 强制缩放图片** 来掩盖缺图；缺图要报告。
- 缺宏包时先查 `kpsewhich` 与 `tlmgr`；不能联网安装时，改用等价标准宏包或明确报告。
- 缺字体时优先 `fontspec`+可用字体，或切到 `xelatex/lualatex`；不要伪造字体。
- 多遍不收敛（引用/目录仍 `??`）时，检查 `.aux`/`.bbl` 是否在输出目录、bib 后端是否匹配。

### S6 事实与引用核验

```bash
python3 "$SKILL_DIR/scripts/fact_check.py" --tex /app/work/tex/main.tex \
  --facts /app/work/facts.json --json-out /app/work/fact_check.json
```

- `unsourced` 中的每个数字都要处理：补来源、改为定性表述，或列入 `uncertainties`。
- `missing_citations` 中的每个 key 都要在 `.bib` 中找到真实条目；找不到就删引用或标缺口。
- 不要把“没有来源”写成“众所周知”。

### S7 交付打包

1. 把最终可编辑源码复制到 `/app/output/`（保留相对目录结构）。
2. 若编译成功，把 PDF 与构建日志放到 `/app/output/`；PDF 必须来自本次真实构建。
3. 把 `facts.json`、`changes.json`、审计/编译/核验报告放到 `/app/output/evidence/`。
4. 生成 `result.json`：

```bash
python3 "$SKILL_DIR/scripts/make_result.py" \
  --case /input/case.json --draft /app/work/result_draft.json \
  --out /app/output/result.json
```

5. `result.json` 必须包含：
   - 原始 `output_contract` 的全部字段（字段名不改）；
   - `case_id`；
   - `status`（`success` / `partial` / `failed` / `stuck`）；
   - `deliverables`、`facts`、`citations`、`changes`、`uncertainties`、`limitations`、`verification`。
6. 若 `output_contract` 要求特定文件路径/命名，逐项对照；不要只交 `result.json`。

### S8 最终自检

```bash
python3 "$SKILL_DIR/scripts/verify_outputs.py" \
  --case /input/case.json --output /app/output \
  --result /app/output/result.json
```

逐项确认：

- [ ] `result.json` 是合法 JSON，`case_id` 与案例一致。
- [ ] `output_contract` 字段无缺失；缺失项如实标 `null` 并说明。
- [ ] 交付的 `.tex` 可继续编辑；没有 `TODO/XXX/??` 遗留。
- [ ] 若声称编译成功：PDF 存在、非空、来自本次 `build_report.json` 的 `pdf_path`。
- [ ] 每个数字/术语/引用有来源或明确标为不确定。
- [ ] 修改有 before/after 与原因。
- [ ] `status` 与实际情况一致；失败时写明错误与定位。
- [ ] 没有引用作者本机绝对路径、令牌、密码或未说明的个人文件。

## 4. `result.json` 字段约定

完整 schema 与示例见 `references/output_contract.md`。若案例的 `output_contract` 与下列字段冲突，**以案例为准**，并把案例字段原样保留。

```json
{
  "case_id": "CASE_ID",
  "status": "partial",
  "summary": "一句话说明完成了什么、还有什么缺口",
  "deliverables": [
    {"path": "main.tex", "type": "latex_source", "editable": true,
     "description": "修订后的稿件", "compiled": false}
  ],
  "facts": [
    {"claim": "...", "value": "3.2", "unit": "%",
     "source": {"file": "input/paper.pdf", "locator": "p.4 Table 2", "quote": "3.2%"},
     "used_in": "main.tex:Results"}
  ],
  "citations": [
    {"key": "smith2020", "used_in": "main.tex:Introduction",
     "source": "input/refs.bib", "status": "resolved"}
  ],
  "changes": [
    {"file": "main.tex", "locator": "line 42", "before": "...", "after": "...",
     "reason": "...", "source_id": "F001"}
  ],
  "uncertainties": [
    {"item": "...", "reason": "...", "needs_human": true, "impact": "..."}
  ],
  "limitations": ["..."],
  "verification": {
    "compile": {"status": "success", "engine": "xelatex", "passes": 3,
                "pdf": "main.pdf", "log": "evidence/build.log"},
    "audit": {"errors": 0, "warnings": 2, "report": "evidence/audit.json"},
    "fact_check": {"unsourced": 0, "report": "evidence/fact_check.json"},
    "output_contract": {"checked": true, "missing": []}
  }
}
```

## 5. 异常处理

| 情况 | 识别 | 处置 | 禁止 |
|---|---|---|---|
| 无 TeX 引擎 | `build_latex.py` 返回 `no_engine` | 报告环境缺失；交付源码与静态审计；`status: partial` | 伪造 PDF/日志 |
| 缺 `.cls`/`.sty` | 日志 `File 'x.cls' not found` | 在 `/input`、模板目录、`TEXINPUTS` 查找；找到则设路径；找不到报告缺文件 | 用 `article` 冒充目标模板 |
| 缺宏包 | `File 'x.sty' not found` | `kpsewhich` 确认；能装则装；不能装用等价标准宏包并记录 | 删除功能来绕过 |
| 缺字体 | `Font ... not found` | 切 `xelatex/lualatex`；用系统可用字体；记录字体名 | 伪造字体或静默替换字形 |
| 编码错误 | `Unicode character ... not set up` | 用 XeLaTeX/LuaLaTeX + `fontspec`/`ctex`；或转义 | 把中文删成拼音 |
| 表格列数不匹配 | `Extra alignment tab` | 按表头修列定义或行内 `&`；宽表用 `tabularx/longtable` | `\resizebox` 掩盖 |
| 引用/文献不收敛 | `Citation ... undefined` | 检查 `.bib` key、bib 后端、多遍编译、输出目录 | 手写假参考文献 |
| 编译超时 | `build_latex.py` 返回 `timeout` | 缩小范围、禁用慢宏包、提高超时重试一次；报告 | 声称成功 |
| PDF 加密/不可读 | 文本工具报错 | 用渲染/OCR 工具；仍失败则标材料缺口 | 猜测内容 |
| `case.json` 缺字段 | `init_workspace.py` 报 `missing` | 从 `task.md` 与材料推断；在 `limitations` 说明 | 编造契约 |
| 材料冲突 | 两个来源数值不同 | 保留双方、标 `conflict`、正文限定、列入 `uncertainties` | 擅自选一个 |
| 输出目录不可写 | 权限错误 | 切到 `/app/work` 完成，报告权限问题；尝试 `/app/output` 子目录 | 静默丢文件 |

## 6. 预算与优先级

平台预算：64 次模型请求、900 秒、每次响应 16384 tokens（含推理）。建议：

1. **先保底**：S0–S2 + 可编辑源码 + 诚实的 `result.json`（即使未编译）先落盘。
2. **再提分**：编译通过 → 引用/表格/公式正确 → 模板必填项 → 证据完整。
3. **不要**在单个宏包/字体上无限试错；3 轮未解决就记录根因并转交人工。
4. 大文件先抽取相关页/段，不要反复全文读取。
5. 每完成一个阶段就更新 `result_draft.json`，避免最后超时丢结果。

## 7. 最小调用示例（示例，非正式案例）

见 `examples/minimal/`：

- `case.json`：一个玩具案例（明确标注 `EXAMPLE`）。
- `main.tex` + `refs.bib`：含一个公式、一个三线表、两个引用。
- `commands.md`：从输入到 `result.json` 的完整命令。
- `expected_result.example.json`：**示意输出**，不是正式案例答案。

示例仅用于说明接口与流程；正式案例由平台提供，禁止把示例内容当作答案提交。

## 8. 资源清单

| 路径 | 作用 |
|---|---|
| `scripts/pipeline.py` | **一键** pre/post：staging → 审计 → 编译修复 → 事实核验 → 交付 → 自检 |
| `scripts/stage_input.py` | 复制 `/input` 到工作区、解包、定位根 `.tex`、记录哈希 |
| `scripts/init_workspace.py` | 清点输入、生成工作区/草稿 |
| `scripts/tex_audit.py` | 静态审计（引用/表格/括号/模板项） |
| `scripts/build_latex.py` | 真实编译与日志分类 |
| `scripts/repair_latex.py` | 编译-修复-重编译闭环：缺宏包、表格列数、重复宏包、缺图路径、引擎切换 |
| `scripts/fact_check.py` | 数字与引用溯源核验 |
| `scripts/finalize_result.py` | 从实际产物生成完整、诚实的 `result.json`（含契约字段映射） |
| `scripts/make_result.py` | 旧版草稿合并（保留兼容） |
| `scripts/verify_outputs.py` | 交付前自检 |
| `scripts/latex_common.py` | 共享解析工具（被上述脚本导入） |
| `benchmark/run_benchmark.py` | 可复现的编译修复基准（baseline vs skill） |
| `benchmark/RESULTS.md` | 本机真实基准结果（非官方评分） |
| `references/workflow.md` | 详细流程与决策树 |
| `references/compile_repair_playbook.md` | 常见编译错误 → 最小修复处方 |
| `references/error_taxonomy.md` | 编译错误分类与修复表 |
| `references/writing_fidelity.md` | 学术写作/双语/引用保真规则 |
| `references/output_contract.md` | `result.json` schema 与映射 |
| `references/result_schema.json` | `result.json` 的机器可读 JSON Schema |
| `references/template_checklist.md` | 模板适配必填项清单 |
| `references/verification_checklist.md` | 最终验收清单 |
| `README.md` | 安装、依赖、用法、限制、维护 |

依赖：Python ≥ 3.8（仅标准库）；TeX 发行版（TeX Live/MiKTeX/TinyTeX）含 `latexmk` 或任一引擎；无需联网、无需第三方 Python 包。

## 9. 提交包卫生

平台对 Skill 资源有硬限制，提交前逐项检查：

- 顶层必须有 `SKILL.md`，YAML frontmatter 含合法的 `name` 与 `description`。
- 最多 50 个 UTF-8 文本文件，单文件 ≤ 500KB，总计 ≤ 2MB；不要软链接。
- **不要**包含 `.log`、`.xml`、`.jsonl`、`.pyc`、`__pycache__`、`.aux`、`.out`、`.synctex.gz` 等运行中间产物。需要展示日志时，把关键行写进 `.md` 或 `.json` 报告。
- 不要包含预制答案、正式案例输出、Token、密码、本机绝对路径。
- 若题面要求 GitHub 公开链接，把链接放在提交根目录 `GITHUB_URL.txt` 第一行；链接必须能在未登录窗口打开并看到本作品。没有可验证链接时不要编造。
- 运行 `python3 "$SKILL_DIR/scripts/verify_submission.py"` 做最后一遍卫生检查。
