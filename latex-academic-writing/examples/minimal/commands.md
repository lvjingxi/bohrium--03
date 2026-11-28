# 最小调用示例（EXAMPLE ONLY）

本目录是玩具示例，用来演示接口；**不是正式案例，不得把示例内容当作答案提交**。

## 1. 结构

```text
examples/minimal/
├── case.json                     # 玩具案例契约
├── main.tex                      # 玩具稿件（含公式、三线表、引用）
├── refs.bib                      # 虚构文献条目（明确标注 EXAMPLE）
├── facts.example.json            # 玩具事实台账
├── expected_result.example.json  # 示意输出（不是正式答案）
└── commands.md                   # 本文件
```

## 2. 调用

在 `/app` 下，把示例复制到工作区（或直接用示例目录做演示）：

```bash
export SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output

python3 "$SKILL_DIR/scripts/init_workspace.py" \
  --case "$SKILL_DIR/examples/minimal/case.json" \
  --task "$SKILL_DIR/examples/minimal/commands.md" \
  --input "$SKILL_DIR/examples/minimal" \
  --work /app/work

cp "$SKILL_DIR/examples/minimal/main.tex" /app/work/tex/main.tex
cp "$SKILL_DIR/examples/minimal/refs.bib" /app/work/tex/refs.bib
cp "$SKILL_DIR/examples/minimal/facts.example.json" /app/work/facts.json

python3 "$SKILL_DIR/scripts/tex_audit.py" \
  --root /app/work/tex/main.tex --json-out /app/work/audit.json

python3 "$SKILL_DIR/scripts/build_latex.py" \
  --root /app/work/tex/main.tex --outdir /app/work/build \
  --json-out /app/work/build_report.json

python3 "$SKILL_DIR/scripts/fact_check.py" \
  --tex /app/work/tex/main.tex --facts /app/work/facts.json \
  --json-out /app/work/fact_check.json
```

若环境没有 TeX 引擎，`build_latex.py` 会返回 `status: no_engine`、退出码 2；这是**预期结果**，不要伪造 PDF。

## 3. 示意输出

`expected_result.example.json` 展示：

- `status: partial`：源码与审计完成，但没有引擎所以没有 PDF；
- `revised_tex`、`compiled_pdf`、`change_log`、`citations_used` 四个契约字段；
- `facts`、`changes`、`uncertainties`、`verification` 的证据结构。

真实案例中，若引擎可用且编译成功，`status` 可为 `success`，`compiled_pdf` 指向真实 PDF，`verification.compile.status` 为 `success`。

## 4. 预期审计结果

玩具稿是干净的：`tex_audit.py` 应报告 0 个 error；可能有 `unused_label`/`missing_maketitle` 等 info/warning。若出现 error，先修示例工程本身，再用于演示。

## 5. 注意

- 示例文献是虚构的，仅用于演示 `.bib` 对账；不要引用到真实稿件。
- 示例 facts 的来源指向示例文件自身；真实任务必须指向 `/input` 中的实际材料。
- 示例没有正式评分含义。
