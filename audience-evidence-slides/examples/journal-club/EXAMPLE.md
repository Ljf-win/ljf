# 组会示例说明（合成，非正式案例）

`source.md` 与 `plan.json` 是完全合成的示例：论文文本、数字（0.91、3.2、2.1 等）、图表与结论均非真实研究，不得引用。用途：

1. **质量锚点**：正式运行时，先浏览本计划的页级结构（页角色、标题绑定、take-home、notes 三段、证据强度、覆盖矩阵、叙事候选、问答），再写真实计划。目标是达到同等的完整度与绑定严格度，而不是照抄页面顺序。
2. **接口验证**：`plan.json` 已通过本管线 `validate-plan`（0 错误 0 警告）。可以 `build` 验证生成路径，但必须用真实模板覆盖占位符路径：

```bash
python3 "$SKILL_DIR/scripts/deck_pipeline.py" build \
  --plan "$SKILL_DIR/examples/journal-club/plan.json" \
  --template /path/to/actual-template.pptx \
  --work /tmp/journal-club-work --output /tmp/journal-club-output
```

3. **差异说明**：示例不包含 `exhibits`，因为示例仓库不能携带二进制图件。真实任务从论文图件实际提取 PNG 后，按 `references/plan-schema.md` 的 Exhibit 字段绑定证据与来源。

本示例不是任何正式案例的预写答案；正式案例的计划必须基于实际输入材料重新建立。
