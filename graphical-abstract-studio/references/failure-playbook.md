# 异常处置与降级

原则：保留真实部分产物，区分“材料缺失”“无法判断”“运行失败”。不伪造文件、软件状态、科学数据、人工确认、日志或分数。

| 异常 | 识别 | 处置与交付状态 |
|---|---|---|
| `case.json` / `task.md` 不可读 | 文件不存在、JSON 解析失败 | 写实际错误；无法确认案例标识时 `failed`，不猜合同 |
| `output_contract` 缺失 | case 中无该字段 | 使用本 Skill 的 result.json 通用字段，limits 标明合同未提供 |
| output_contract 字段无法映射 | finalize 列出 missing fields | 字段保留为 null，`partial`，不得删键或用示例值填充 |
| PDF 无文本层 | `pdftotext` 为空或乱码 | 渲染实际页并读图；可用 OCR 则记录 OCR 不确定；关键内容仍不可读则不画相关断言 |
| 指定 figure03 找不到 | 图号、图注和页码均不匹配 | 盘点全部实际材料并报告；不能凭“生物领域”标签补一张机制图 |
| 原图关系没有文字原句 | 关系仅可由真实页图辨认 | 用 `mode=figure + figure + page + observation`；不得虚构 quote 或把目测关系写成文本事实 |
| 自动连线穿过中间实体 | 查看真实 PNG/PPTX 预览 | 先重跑最新布局器（直线遮挡会自动绕行）；仍有交叉时显式调整 rect/waypoints，重绘任务须保持原图拓扑 |
| 关键数值缺失 | 正文/数据均无该值 | 省略数字及相应编码，保留定性结论（若有依据），登记 uncertainty/limits |
| 数值冲突 | 正文、图、CSV 不一致 | 按任务指定事实源；未指定时以实际原始数据为主并同时记录冲突位置，不静默选择 |
| 实体或关系歧义 | 一名多物、方向不明、图面不可辨 | 不猜方向；能确认的部分先画，歧义元素省略或标 `uncertain` |
| 只有位图/PDF，任务要求编辑 | 无可编辑源 | 走 redraw；说明不是 source-preserving edit，保留原图页码和图号 |
| SVG 目标 ID 不存在 | edit_svg 返回错误 | 检查真实 XML ID；不得重画整张图后仍声称保留未改元素 |
| 文字溢出 | render_report.overflow 非空 | 先缩短文字（不改科学含义）、增大区域、减少非关键元素，再重渲染；仍未解决则 FAIL 或登记明确限制 |
| 中文方框/字体替换 | 预览可见或 pdffonts 异常 | 用 `fc-list` 选择实际字体并 `--font` 重跑；保留真实预览，报告未嵌入或替代情况 |
| 画布越界 | validate plan/geometry FAIL | 修 rect/waypoints；不通过截断科学内容掩盖 |
| PNG/PDF 后端缺失 | render_report exports.status=missing | SVG 保留，状态 `partial`；尝试文档内其他真实后端，不生成空文件占位 |
| PPTX 转换失败 | LibreOffice 非零退出或无 PDF | 保留可编辑 PPTX 和 notes，缺失 slides 预览写入 limits |
| PPTX 可打开但布局异常 | slides.png 与 SVG 语义或位置不一致 | 优先减少密集标签、调整 plan 后同时重跑 SVG/PPTX；不能只修预览图 |
| 校验 FAIL | check_report 列出具体检查 | 修复根因后重跑；不得以人工自述覆盖 FAIL |
| 时间或请求预算将尽 | 中间产物已有但无法完整复核 | 优先 plan、SVG、真实已有预览、最小 result.json；状态 `partial`，列出未做检查 |

## 最小保存顺序

1. `/app/work/plan.json` 与材料盘点。
2. `/app/output/plan.json`、`graphical_abstract.svg`。
3. 真实已成功的 PNG/PDF/PPTX，而不是预期文件清单。
4. `render_report.json`、`check_report.json`、`source_edit_report.json`（如适用）。
5. `result.json`：只列实际存在文件，状态与限制一致。

## 重试边界

同一转换策略连续失败两次后停止重复，切换有依据的后端或降级。LibreOffice 单次超时 90 秒；不要在 900 秒案例预算内反复重启同一进程。所有重试记录实际错误摘要，不把第二次相同尝试写成“已解决”。
