# 导出规范（export-spec）

## 交付物清单（每个案例）

| 文件 | 角色 | 要求 |
|---|---|---|
| `diagram.svg` | 可编辑分层源文件 | 文本可编辑、图层分组(background/entities/connections/labels/legend/annotations)、无位图嵌入 |
| `diagram.png` | 栅格预览 | ≥150 dpi（默认 200），白底，内容与 SVG 同源同布局 |
| `diagram.pdf` | 矢量预览 | 可缩放、字体正常、可打印 |
| `plan.json` | 结构化中间表示 | 实体/关系/步骤/数据映射/来源锚点齐全（diagram-spec） |
| `build_plan.py` 或等价渲染命令 | 复跑脚本 | 第三方可一键重跑出同一张图 |
| `render_report.json` | 渲染记录 | 字体、文件尺寸、告警（渲染器自动产出） |
| `check_report.json` | 机械校验记录 | PASS/FAIL 与告警（校验器自动产出） |
| `result.json` | 结构化结果 | 见 SKILL.md Phase 5 |
| `diagram.pptx`（可选） | 汇报用 | python-pptx 可用时生成；失败不阻塞，记入 limits |

## 尺寸与分辨率

- 画布：默认 180×130 mm（约 7×5 英寸），复杂图调大至 ≤300×220 mm；保持可打印。
- PNG：200 dpi；字体小到 6 pt 时提高 dpi 至 300 以保证可读。
- PDF：矢量，页面即画布尺寸；不压缩文字。

## 字体

- 中文：运行时用 `fc-list :lang=zh family` / matplotlib 字体管理器发现，优先
  Noto Sans CJK SC / Source Han Sans SC / 文泉驿；SVG 中写入完整回退栈。
- 英文/数字：与中文同族；单位与数值用直排（1×10³ 写法不强行）。
- 检查：PNG/PDF 预览不得出现方框（tofu）；异常按 failure-playbook §3 处理。

## 颜色

- 语义色：物料 `#1f77b4`，能量/加热 `#d62728`，信号/检测 `#2ca02c`，
  废料/排放 `#7f7f7f`，实体底 `#eef3fb`，阶段底 `#f5f7fa`，标注 `#111111/#555555`。
- 可改：所有颜色在 plan.json 与 SVG 中都是明文 hex，可整体替换。

## 可编辑性

- SVG 文本用 `<text>` 元素（非路径化）；图层用 `inkscape:groupmode='layer'` 分组。
- 所有元素 id 稳定且有含义（`layer-entities`、`ar1`…），便于他人定位修改。
- 修改途径两条：直接改 SVG（Inkscape/Illustrator）或改 plan.json 重跑（保溯源）。

## 可复现

- 渲染器确定性输出（无时间戳/随机数）；校验：`python3 check_diagram.py plan.json
  --out-dir DIR --determinism`。
- 复跑命令写进 result.json 的 `reproduce` 字段，路径不含机器私有绝对路径
  （用案例目录相对路径）。
