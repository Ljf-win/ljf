# 变更记录

版本按发布日期递增；公开仓库与正式提交以平台记录的提交为准，本文件只记录作者声明的变更。

## v1.2.0 — 2026-12-10

- 新增 `examples/journal-club/`（合成论文 + 8 页完整计划 + 说明）：作为正式案例运行前的质量锚点，展示页角色、标题绑定、take-home、备注三段、证据强度、覆盖矩阵、叙事候选与问答的完整度；已通过 `validate-plan`（0 错误 0 警告）。
- 新增 `references/narrative-patterns.md`：按组会/答辩/评审/跨学科场景的叙事模式、页级金标准自检与常见降级处置。
- `deck_pipeline.py`：新增 `assemble` 命令（init-result + build + render 一次调用），减少固定案例运行中的工具往返。
- `deck_pipeline.py`：`finalize-result` 按字段名关键词把原合同中的路径、来源与证据映射字段填为实际产物，无法推导的字段写入不确定项而不是留空。
- `SKILL.md`：预算路径改为 `assemble` 单命令；写计划前先浏览质量锚点示例。
- 未改变输出 Schema 与页级证据映射机制。

## v1.1.0 — 2026-12-10

- `deck_pipeline.py`：引文匹配在空白归一化之外增加去空白回退，并在失败时给出源文本邻近片段，减少执行 Agent 的修复往返。
- `deck_pipeline.py`：新增 `finalize-result` 命令，按实际审计、PPTX、PDF 与视觉记录哈希设置状态；门禁不全自动保持 `partial`。
- `deck_pipeline.py`：`probe` 增加 `manifest_files` 与 `workorder_files` 枚举，便于发现 material.json、slide-workorder.json 等任务清单。
- `SKILL.md`：按需读取参考文档；`validate-plan` 标记为可选（build 自动校验）；给出 64 请求预算内的步骤分配；时间不足时的诚实视觉复核范围。
- `SKILL.md`：补充 generate/adapt/scoped_edit 的任务措辞判定规则。
- 新增 `references/design-and-innovation.md`，说明问题、机制、边界与验证方式。
- 未改变输出 Schema、交付清单和评分所需的页级证据映射机制。

## v1.0.0 — 2026-12-09

- 首版：`SKILL.md`、`USAGE.md`、`references/method.md`、`references/plan-schema.md`、`scripts/deck_pipeline.py`、合成最小示例与 MIT 许可。
- 支持 generate/adapt/scoped_edit、页级 claim/evidence、讲稿备注、问答准备、真实 PDF/PNG 渲染、非目标页守卫、合同初始化和终审。
