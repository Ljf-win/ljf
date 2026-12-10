# 异常处理手册（failure-playbook）

原则：**先如实记录，再降级交付；不编造、不静默跳过。** 每条异常都要进入
result.json 的 uncertainty / limits / change_record 之一，并尽量给出部分交付。

## 1. 材料或参数缺失

- 现象：装置清单缺部件、工艺描述缺参数、数据文件缺失。
- 处置：能由上下文确定的（如「置于磁力搅拌器上」推断有搅拌器）→ 画入但标
  `uncertain=true` + uncertainty 登记「由……推断」；无法确定的 → 不画，在
  result.json `limits` 写「材料未提供 X，未绘制」。**禁止**用常识补一个看似合理的值。

## 2. 工艺描述歧义 / 接口冲突

- 现象：两处描述流向相反、编号错位、图与正文不一致。
- 处置：以正文方法节为准（或任务要求指定的基准）；把两处原文都写进 source.excerpt，
  在 uncertainty 记录冲突与裁决依据；图面按裁决画。

## 3. 字体缺失（中文渲染方框）

- 检查：运行 `fc-list :lang=zh family`；svgdiagram.py 会在 render_report.json 的
  `fonts`/`font_override` 报告字体候选与显式选择；若候选为空或预览出现方框：
  1. `python3 svgdiagram.py plan.json --out-dir ... --font "Noto Sans CJK SC"` 逐个尝试
     fc-list 列出的 family；
  2. 仍失败：保留 SVG（文本元素仍在，用户可自装字体），在 result.json 记录
     「CJK 字体缺失，PNG/PDF 预览文字可能异常」，不阻塞其他交付。

## 4. 导出失败

- PNG/PDF 失败但 SVG 成功：交付 SVG + plan.json + 渲染脚本，在 result.json 说明
  「PNG/PDF 未生成，原因：…」，状态标 partial。matplotlib 是统一画布的必需依赖，
  若 import 失败则三种格式都不能声称已生成，按运行失败记录并保存合法 partial。
- SVG 失败：检查 plan.json 是否符合 diagram-spec（id 重复、from/to 引用不存在、
  kind 非法是常见原因）；修复后重跑。
- 文件写不进去：换 /app/output 相对路径重试；仍失败则按 §7 提前保存。

## 5. 画布溢出 / 元素重叠

- 现象：check_diagram 报越界，或 PNG 预览文字重叠。
- 处置：调大 canvas_mm、加大 cell_mm、重排 grid cell；重叠时改用显式 xy_mm 或
  waypoints；必要时拆成两张图并在图题标注「(a)/(b)」，但实体/连接完整性优先。

## 6. 输入解析失败（PDF 无法提取文本）

- 处置：换 `pdftotext -layout` → 仍无文本则 `pdftoppm -png -r 150` 渲染页，
  看图提取（若环境支持读图）；两者都失败 → 状态 failed，result.json 记录
  「无法解析输入，原因…」，不编造图稿。

## 7. 预算不足（请求数/时间快耗尽）

- 每完成一个 Phase 立即保存产物（plan.json、半成品 SVG、临时 result.json 到 /app/output）。
- 剩余预算不足完成全部时：优先保证 plan.json + diagram.svg + 最小 result.json
  （case_id、status=partial、artifacts、sources、limits），放弃可选步骤（PPTX、二次渲染）。

## 8. 任务要求不清晰

- 案例要求与材料冲突或未指定图类：按「先装置/流程结构，后路线/数据图」的优先级
  选择能覆盖材料主线的图类；在 result.json 记录该选择及理由；**不要**停下来等人工。

## 9. 重复运行差异

- 重跑产出不同结果：检查 plan.json 是否被改动、字体环境是否变化（render_report.json
  可对比）；记录到 change_record。渲染器本身设计为确定性输出。
