# LaTeX Academic Writing & Compilation Skill

`latex-academic-writing` 是一个可被 Agent 调用的 LaTeX 学术写作与编译 Skill。它把“读材料 → 建事实台账 → 写作/修复 → 静态审计 → 真实编译 → 自动修复 → 溯源核验 → 交付自检”固化为一套可复核流程，并附带 10 个仅依赖 Python 标准库的脚本与一个可复现的编译修复基准。

- 适用：学术写作、改写、校对、公式/表格/引用修复、模板适配、中英双语、结构化 LaTeX 产物。
- 不适用：与固定材料无关的自由创作、需要外部联网检索的写作、纯图片生成。
- 核心承诺：**不新增材料外事实、不伪造编译结果、交付可编辑源码与可回溯证据。**

## 1. 目录

```text
submission/
├── SKILL.md                     # Agent 入口：触发条件、快速路径、异常处理、最小示例
├── README.md                    # 本文件
├── VALIDATION.md                # 本地真实验证记录（非正式成绩）
├── scripts/
│   ├── pipeline.py              # 一键 pre/post：staging→审计→编译修复→交付→自检
│   ├── stage_input.py           # 复制 /input、解包、定位根 .tex、记录哈希
│   ├── init_workspace.py        # 清点 /input，生成工作区与 result 草稿
│   ├── tex_audit.py             # 静态审计：引用/表格/括号/模板项/占位符
│   ├── build_latex.py           # 真实编译：latexmk/xelatex/lualatex/pdflatex/tectonic
│   ├── repair_latex.py          # 编译-修复-重编译闭环（缺宏包/列数/缺图/引擎）
│   ├── fact_check.py            # 数字与引用溯源核验
│   ├── finalize_result.py       # 从实际产物生成完整、诚实的 result.json
│   ├── make_result.py           # 旧版草稿合并（兼容保留）
│   ├── verify_outputs.py        # 交付前门禁
│   ├── verify_submission.py     # 提交包卫生检查（文件数/类型/大小/密钥）
│   └── latex_common.py          # 共享解析工具
├── references/
│   ├── workflow.md              # 详细流程图与决策树
│   ├── compile_repair_playbook.md # 20 条编译错误 → 最小修复处方
│   ├── error_taxonomy.md        # 编译错误分类与修复表
│   ├── writing_fidelity.md      # 学术写作/双语/引用保真规则
│   ├── output_contract.md       # result.json schema 与案例契约映射
│   ├── result_schema.json       # result.json 的机器可读 JSON Schema
│   ├── template_checklist.md    # 模板必填项清单
│   └── verification_checklist.md# 最终验收清单
├── benchmark/
│   ├── cases/                   # 4 个自建坏工程（非官方案例）
│   ├── cases.json               # 基准说明与期望修复类别
│   ├── run_benchmark.py         # baseline vs skill 的真实编译对照
│   └── RESULTS.md               # 本机真实结果（非正式成绩）
└── examples/minimal/            # 玩具示例（EXAMPLE ONLY，不是正式案例）
```

## 2. 依赖与环境

| 依赖 | 要求 | 说明 |
|---|---|---|
| Python | ≥ 3.8 | 仅标准库；无 `pip install` |
| TeX 发行版 | TeX Live / MiKTeX | 推荐 `latexmk`；或 `xelatex`/`lualatex`/`pdflatex`/`tectonic` 任一 |
| BibTeX/Biber | 与模板匹配 | 有引用时需要；`build_latex.py` 自动检测 |
| 网络 | 不需要 | 不下载数据、不调用外部 API |
| 字体 | 模板所需字体 | 缺字体时脚本报告并建议替代；不伪造 |

平台镜像已声明 `latex-compiler`、`pdf-text-tool`、`pdf-render-tool`、`font-discovery` 等工具；本 Skill 不假设它们的具体路径，只用 PATH 中的引擎与标准 Python。

## 3. 安装

把整个 `submission/` 目录放到 Agent 的 skills 根目录，例如：

```bash
cp -r submission /skills/weekly-skill
# 或 Claude Code: cp -r submission ~/.claude/skills/latex-academic-writing
```

`SKILL.md` 的 YAML frontmatter 提供 `name` 与 `description`，Agent 据此触发。脚本按相对路径调用，不依赖安装位置。

## 4. 使用

### 4.1 平台运行时（推荐）

```bash
export SKILL_DIR=/skills/weekly-skill

# 1) 机械准备与诊断：staging、审计、真实编译、自动修复、事实核验
python3 "$SKILL_DIR/scripts/pipeline.py" pre \
  --input /input --work /app/work --case /input/case.json --task /input/task.md

# 2) 读 /app/work/stage_report.json 与材料，建立 facts.json，在 /app/work/tex/ 下写作
#    写完再跑一次 pre，让审计/编译/事实核验针对最终稿重跑

# 3) 交付、生成 result.json、跑交付门禁
python3 "$SKILL_DIR/scripts/pipeline.py" post \
  --case /input/case.json --work /app/work --output /app/output
```

`post` 内部调用 `finalize_result.py`（从真实产物生成 `result.json`）与 `verify_outputs.py`。需要单步控制时，按 `SKILL.md` 第 2.4 节逐条执行。

### 4.2 编译修复基准（本地，非官方）

```bash
python3 benchmark/run_benchmark.py
```

4 个自建坏工程分别覆盖缺宏包、表格列数、引擎/字体、重复宏包；报告 baseline 与 skill 的真实编译结果、修复轮次与自动改动。结果写入 `benchmark/RESULTS.json` / `RESULTS.md`。**这不是平台隐藏案例，也不是正式成绩。**

### 4.3 本地示例

见 `examples/minimal/commands.md`。示例明确标注 `EXAMPLE ONLY`，不是正式案例答案。

## 5. 输入与输出

输入：`/input/case.json`、`/input/task.md`、`/input/**` 实际材料。

输出：

- 可编辑 `.tex`/`.bib`/图片/结构化文件；
- 真实编译得到的 PDF（仅在成功时）与 `evidence/build.log`；
- `evidence/` 下的审计、编译、溯源、自检报告；
- `result.json`：案例 `output_contract` 全字段 + `case_id` + 状态/证据/修改/不确定性。

## 6. 脚本行为摘要

| 脚本 | 关键行为 | 退出码 |
|---|---|---|
| `pipeline.py` | 一键 pre/post；汇总各步骤；失败步骤非零 | 0 全部成功；1 有失败步骤 |
| `stage_input.py` | 复制 `/input`、解包、定位根 `.tex`、记录哈希 | 0；2 输入缺失 |
| `init_workspace.py` | 清点输入、生成 `case_summary.json`/`facts.json`/`result_draft.json` | 0 |
| `tex_audit.py` | 启发式静态检查；不执行 TeX | 0 无 error；1 有 error；2 无根文件 |
| `build_latex.py` | 真实编译；日志分类；不修改源码 | 0 成功；1 失败；2 无引擎；3 超时 |
| `repair_latex.py` | 编译→分类→最小修复→重编译；每步有 before/after | 0 修复并编译成功；1 仍需人工；2 无根文件 |
| `fact_check.py` | 数字/引用溯源；布局数字已屏蔽 | 0 通过；1 有 invalid facts/缺引用；2 无法读取 |
| `finalize_result.py` | 从实际产物生成 `result.json`；补齐契约字段；诚实降级 | 0 success/partial；1 failed |
| `make_result.py` | 合并契约字段；缺项置 null 并报告 | 0；`--strict` 有缺项时 1 |
| `verify_outputs.py` | 契约/交付/PDF/证据/占位符/密钥门禁 | 0 通过；1 有 error |
| `verify_submission.py` | 提交包文件数/大小/类型/UTF-8/frontmatter/密钥 | 0 通过；1 有 error |

## 7. 限制

- 静态审计是**启发式**，不是完整 TeX 解析器；复杂宏、动态表格、`\input` 拼接可能漏报或误报。
- 编译修复最多建议 3 轮；缺模板/字体/宏包且无法安装时，只能诚实交付源码与 `partial`。
- 不校验科学结论本身的真伪；只校验“是否与给定材料一致、是否可回溯”。
- 不自动 OCR 扫描件；使用平台提供的 PDF/OCR 工具，仍失败则标材料缺口。
- 不生成正式案例答案、不预测分数、不伪造日志。
- `tectonic` 可能需要网络拉取 bundle；离线环境优先 TeX Live + `latexmk`。

## 8. 失败处理

| 失败 | 行为 |
|---|---|
| 无 TeX 引擎 | `build_latex.py` 返回 `no_engine`；交付源码 + 审计；`status: partial` |
| 缺宏包/类/字体 | 报告日志定位与缺失名；尝试等价方案；不静默替换模板 |
| 编译超时 | 返回 `timeout`；建议缩小范围/提高超时；不声称成功 |
| `output_contract` 缺失 | 使用规范字段并在 `limitations` 说明 |
| 材料冲突 | 保留双值、标 `conflict`、列入 `uncertainties` |
| 输出目录不可写 | 在工作区完成，报告权限问题 |

## 9. 维护与扩展

- 版本：`2.0.0`；改脚本时同步更新 `SKILL.md` 与 `README.md`。
- 新增检查：在 `tex_audit.py` 加 `check_*` 并在 `run()` 注册；保持只读、确定性、可解释。
- 新增错误类别：在 `latex_common.classify_error` 加规则，补 `compile_repair_playbook.md`；若可安全自动修复，在 `repair_latex.py` 加 `fix_*` 并补一个 `benchmark/cases/` 回归案例。
- 回归测试：`python3 benchmark/run_benchmark.py`；再跑 `examples/minimal/` 全流程。无引擎时确认 `no_engine` 路径与退出码。
- 提交前：`python3 scripts/verify_submission.py`，确认 ≤50 个 UTF-8 文本文件、单文件 ≤500KB、总计 ≤2MB、无软链接、无 `.log/.xml/.jsonl/.pyc/__pycache__`。

## 10. 来源与许可

- 规则来自公开的 LaTeX 编译实践、TeX Live 文档与常见学术写作规范；未复制受限内容。
- 示例文献为虚构，仅用于演示；示例明确标注 `EXAMPLE ONLY`。
- 许可：MIT。使用时保留本说明与 `SKILL.md` 的版本信息。
