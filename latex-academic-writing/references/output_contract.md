# `result.json` 契约与字段说明

## 1. 优先级

1. `case.json` 的 `output_contract`（或 `outputs` / `deliverables` / `expected_outputs`）中声明的字段：**原样保留字段名与层级**。
2. 本文件的规范字段：用于补足案例契约没有覆盖的证据、状态与限制。
3. 两者冲突时，以案例为准；把案例字段值写进 `result.json`，不要改名。

`make_result.py` 会把契约字段缺失项写成 `null` 并列出；`verify_outputs.py` 会把缺失项判为 error。

## 2. 目录约定

```text
/app/output/
├── result.json              # 必需
├── main.tex                 # 可编辑主稿（文件名以案例为准）
├── refs.bib                 # 如使用 BibTeX
├── main.pdf                 # 仅在真实编译成功时提供
├── figures/                 # 图片源文件（如需要）
└── evidence/
    ├── facts.json           # 事实台账
    ├── changes.json         # 修改记录
    ├── audit.json           # 静态审计报告
    ├── build.log            # 真实编译日志
    ├── build_report.json    # 编译报告
    ├── fact_check.json      # 事实核验报告
    └── verification.json    # 交付自检报告
```

- 所有路径用相对 `/app/output` 的相对路径，不要写作者本机绝对路径。
- PDF 必须是本次真实构建的产物；没有编译就写 `status: partial`，不要伪造。
- 可编辑 Office/幻灯片/图表产物（`.docx`/`.pptx` 等）要同时提供真实渲染的 PDF/PNG 预览。

## 3. 状态

| 值 | 含义 | 使用条件 |
|---|---|---|
| `success` | 任务要求的主产物已完成并通过真实核验 | 编译成功（如要求）、契约字段齐全、事实有来源 |
| `partial` | 有可用主产物，但存在明确缺口 | 编译失败/缺材料/部分字段未确认；缺口写在 `limitations`/`uncertainties` |
| `failed` | 主产物不可用 | 无法写作/修复、输出目录不可写、关键材料缺失 |
| `stuck` | 需要外部决策 | 材料冲突无法裁决、缺模板/字体且无法安装 |

不要用 `success` 掩盖未编译、未核验或材料缺口。

## 4. 规范字段

```json
{
  "case_id": "案例 id（必填，与 case.json 一致）",
  "status": "success | partial | failed | stuck",
  "summary": "一句话：完成了什么、还有什么缺口",
  "deliverables": [
    {
      "path": "main.tex",
      "type": "latex_source | bib | pdf | data | structured | other",
      "editable": true,
      "description": "修订后的主稿",
      "compiled": false,
      "bytes": 12345,
      "sha256": "..."
    }
  ],
  "facts": [
    {
      "claim": "正文中的事实陈述",
      "value": "82",
      "unit": "%",
      "source": {"file": "input/paper.pdf", "locator": "p.5 Table 2", "quote": "82%"},
      "used_in": "main.tex:Results",
      "status": "verified"
    }
  ],
  "citations": [
    {"key": "smith2020", "used_in": "main.tex:Introduction",
     "source": "input/refs.bib", "status": "resolved"}
  ],
  "changes": [
    {"file": "main.tex", "locator": "line 42",
     "before": "\\ref{fig:1}", "after": "\\ref{fig:setup}",
     "reason": "label 拼写错误，编译报 undefined reference",
     "source_id": null}
  ],
  "uncertainties": [
    {"item": "...", "reason": "...", "needs_human": true, "impact": "..."}
  ],
  "limitations": ["未安装某字体，PDF 使用替代字体；需作者确认"],
  "verification": {
    "compile": {"status": "success | failed | no_engine | timeout",
                "engine": "xelatex", "passes": 3,
                "pdf": "main.pdf", "log": "evidence/build.log"},
    "audit": {"errors": 0, "warnings": 2, "report": "evidence/audit.json"},
    "fact_check": {"unsourced": 0, "report": "evidence/fact_check.json"},
    "output_contract": {"checked": true, "missing": [], "fields": ["..."]}
  }
}
```

### 字段规则

- `deliverables[].path` 必须真实存在；`editable: true` 的文件必须是源码/文本，不是截图。
- `facts[].source.file` 与 `source.locator` 都不能为空；`quote` 尽量保留原文。
- `citations[].key` 必须在 `.bib` 或 `\bibitem` 中存在；`status` 用 `resolved`/`missing`。
- `changes[]` 用于改写/修复类任务；每条有 `reason`，能对应到 source id 更好。
- `uncertainties[]` 与 `limitations[]` 即使为空也要有 key。
- `verification.compile.status` 必须与 `build_report.json` 一致；`no_engine` 不等于 `success`。

## 5. 案例契约映射示例

若 `case.json` 为：

```json
{
  "case_id": "case-001",
  "output_contract": {
    "revised_tex": "path to the revised .tex",
    "compiled_pdf": "path to the PDF",
    "change_log": "list of {location, before, after, reason}",
    "citations_used": "list of citation keys"
  }
}
```

则 `result.json` 必须同时包含：

```json
{
  "case_id": "case-001",
  "status": "partial",
  "revised_tex": "main.tex",
  "compiled_pdf": "main.pdf",
  "change_log": [{"location": "...", "before": "...", "after": "...", "reason": "..."}],
  "citations_used": ["smith2020"],
  "deliverables": [...],
  "facts": [...],
  "verification": {...}
}
```

案例字段的值可以是路径、列表或对象；保持案例要求的类型。

## 6. 常见失败

| 失败 | 后果 | 修正 |
|---|---|---|
| 只交 PDF，不交 `.tex` | “交得可用”扣分 | 同时交可编辑源码与 `\bib` |
| `status: success` 但没编译 | 可信度扣分 | 改 `partial`，在 limitations 写 `no_engine` |
| 事实没有 locator | 无法回溯 | 补页码/表号/行号与 quote |
| 引用 key 不在 bib | 编译 undefined | 补真实条目或删引用 |
| 输出路径是 `C:\path\to\project\...` 这类本机绝对路径 | 他人无法复现 | 改成相对路径 |
| 契约字段缺失 | 直接判不完整 | `make_result.py` + `verify_outputs.py` 逐项补 |
