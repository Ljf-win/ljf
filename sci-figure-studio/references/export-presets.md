# 导出预设与合规检查（export-presets.md）

机器可读预设：`symbols/export_presets.json`（generic / nature / cell / plos /
ieee）。案例 constraints 指定期刊时选对应 preset 并在 model.json 写
`export_preset`；未指定用 generic。

## 预设参数（节选）

| preset | 格式 | dpi | 物理宽度 | 备注 |
|-|-|-|-|-|
| generic | svg + png + pdf | 300 | 自动 | 通用投稿 |
| nature | svg + png + pdf | 300 | 89 mm | 单栏宽 |
| cell | svg + png + pdf | 300 | 85 mm | 单栏宽 |
| plos | svg + png + pdf | 300 | 自动 | |
| ieee | svg + png + pdf | 600 | 88 mm | 高分辨率、衬线字体 |

## 导出链（export_svg.py，每级失败都记录、绝不静默跳过）

- **PNG**：cairosvg → rsvg-convert → inkscape → Chromium/Chrome/Edge
  headless → 模型重渲（PIL）。有 --model 时 PIL 重渲兜底必成功
  （与 SVG 同几何、同数据）。
- **PDF**：cairosvg → inkscape → 浏览器 print-to-pdf → matplotlib 矢量重渲
  （字体嵌入）→ PIL 光栅 PDF（300dpi PNG 嵌入）。降级如实记录。
- **EPS**：cairosvg/inkscape 可用时顺带出。

## 合规检查（每件产物的 report）

- PNG：可读；无 alpha（RGB）；四角白底；目标分辨率（±5%）。
- PDF：`%PDF` 头；MediaBox 页宽高比与 SVG 一致（±3%）；含 /Font 或 /Image
  （矢量带字体嵌入，光栅如实标注）。
- 每件产物记录：格式、dpi、后端、字节数、检查明细；失败链完整记录在
  export_report.json。

## 字体

- 拉丁：Helvetica/Arial/DejaVu Sans 栈；CJK：Noto Sans CJK（运行时用
  font-discovery 找，PIL/matplotlib 兜底加载）。
- 容器缺 CJK 字体时：SVG 主源不受影响（字体栈声明），PNG/PDF 用 DejaVu
  兜底并记 warn；不因字体缺失败、也不声称字体嵌入成功。
