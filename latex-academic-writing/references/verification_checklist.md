# 最终验收清单

在调用 `verify_outputs.py` 之前逐项自查；`verify_outputs.py` 通过后仍要人工看一眼。

## A. 交付物

- [ ] `/app/output/result.json` 存在且是合法 JSON。
- [ ] `case_id` 与 `case.json` 一致。
- [ ] `status` 与真实情况一致（`success` 不掩盖失败）。
- [ ] 主产物是**可编辑源码**（`.tex`/`.bib`/`.md`/`.csv`/结构化数据），不是只有截图/PDF。
- [ ] 若案例要求 PDF：PDF 存在、非空、以 `%PDF-` 开头、来自本次构建。
- [ ] 契约要求的每个文件/字段都存在；缺项写 `null` 并说明，不静默删除。

## B. 编译

- [ ] `verification.compile.status` 与 `build_report.json` 一致。
- [ ] 记录引擎、轮次、命令、版本。
- [ ] `evidence/build.log` 是真实日志，不是手写摘要。
- [ ] 没有未解决的 `!` error；warning 已判断。
- [ ] 多遍后 `\ref`/`\cite` 不再显示 `??`。
- [ ] 没有用删内容/改模板来“消除”错误。

## C. 事实与引用

- [ ] 每个数字/单位/年份/样本量能回到 `facts[].source`。
- [ ] 每个 `\cite` key 在 `.bib`/`\bibitem` 中存在。
- [ ] 没有新增材料外文献、作者、DOI、页码。
- [ ] 没有把“相关”写成“导致”，没有丢 `in vitro`/`in mice`/`up to` 等限定。
- [ ] 表格数值与正文一致；公式系数/上下标与原文一致。
- [ ] 材料冲突/缺口已写入 `uncertainties`/`limitations`。

## D. 改写/修复

- [ ] 每条改动有 before/after/reason。
- [ ] 没有为了编译通过而删掉题面要求的内容。
- [ ] 原意、限定、否定、比较对象未被改变。
- [ ] 修改后的文件可继续编辑（无乱码、无二进制粘贴）。

## E. 卫生

- [ ] 没有 `TODO`/`FIXME`/`待补`/`??` 遗留（除非明确标为 limitation）。
- [ ] 没有令牌、密码、API key、个人绝对路径。
- [ ] 没有软链接；文件大小与数量符合平台限制。
- [ ] 文件名与相对路径可移植（无空格/中文路径导致的编译问题）。

## F. 诚实性

- [ ] 没有编造测试成绩、运行日志、PDF 或“已验证”结论。
- [ ] 失败时写了真实错误、文件、行号、根因。
- [ ] `partial` 的缺口具体、可操作，不是“时间不够”。
- [ ] 示例输出明确标注“示例”，不冒充正式案例结果。

## G. 一键检查

```bash
python3 "$SKILL_DIR/scripts/verify_outputs.py" \
  --case /input/case.json --output /app/output \
  --result /app/output/result.json --json-out /app/output/evidence/verification.json
```

退出码 0 且 `status` 为 `ok` 才算通过；`warning` 要逐条判断，`error` 必须修复。
