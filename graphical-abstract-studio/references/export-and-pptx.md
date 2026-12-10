# 导出、PPTX 与复核

## 1. 标准产物

| 文件 | 内容 | 核验方式 |
|---|---|---|
| `graphical_abstract.svg` | 8 个命名图层、可编辑文字和矢量图元 | XML 解析；无内嵌位图；稳定 ID |
| `graphical_abstract.png` | 从上述 SVG 实际渲染的预览，默认 300 dpi | PNG 文件头、实际像素尺寸、SHA256 |
| `graphical_abstract.pdf` | 从同一 SVG 实际导出的单页 PDF | 页数、页面尺寸、可用时 `pdffonts` |
| `graphical_abstract.pptx` | 可编辑学术 PPT；deck 模式含总览、面板和图表页，原生形状、连接线和图表图元 | ZIP/XML、原生形状数、真实渲染预览 |
| `speaker_notes.md` | 与 PPT 备注一致的讲稿和逐元素证据映射 | 元素 ID、文件、页/节/图/记录、短引文 |
| `slides.pdf` / `slides.png` | 由 LibreOffice 实际打开 PPTX 后导出的预览 | 实际文件和校验器检查 |
| `plan.json` | 结构化科学内容与布局事实源 | 逐字段 schema、来源、CSV 核对 |
| `render_report.json` | 后端、字体发现、尺寸、哈希、溢出和限制 | 不使用文字自述替代文件检查 |
| `check_report.json` | 机械校验结果 | `verdict=PASS`，警告有处置 |
| `source_edit_report.json` | 来源保持编辑时的操作和哈希 | 仅编辑模式必需 |
| `result.json` | 案例结构化结果和 output_contract 字段 | JSON 解析、字段完整性、真实文件哈希 |

任务指定其他文件名时，统一修改 `--basename`，不要交付两份内容相同而名字不同的图。

## 2. 新建或重绘（一键）

```bash
python3 "$SKILL_DIR/scripts/run_all.py" /app/work/plan.json \
  --out-dir /app/output --case /input/case.json --mode deck --dpi 300
```

`run_all.py` 依次执行 `layout.py`（补几何、从 CSV 取值）→ `render.py` → `pptx_export.py`
（deck 模式）→ LibreOffice/pdftoppm 真实预览 → `validate.py --determinism` → `finalize.py`。
需要分步调试时，单步命令与下方一致：

```bash
python3 "$SKILL_DIR/scripts/layout.py" /app/work/plan.json --out /app/output/plan.json
python3 "$SKILL_DIR/scripts/render.py" /app/output/plan.json \
  --out-dir /app/output --basename graphical_abstract --dpi 300
python3 "$SKILL_DIR/scripts/pptx_export.py" /app/output/plan.json \
  --out /app/output/graphical_abstract.pptx \
  --notes /app/output/speaker_notes.md --mode deck
```

SVG 仅需 Python 3 标准库。PNG/PDF 后端依次尝试 CairoSVG、`rsvg-convert`、Inkscape；PDF 可回退 LibreOffice，PNG 可由真实 PDF 经 `pdftoppm` 生成，最后回退 ImageMagick。实际采用的后端和失败原因写入 `render_report.json`，不得声称所有后端都可用。

PPTX 生成仅需 Python 标准库，不依赖 `python-pptx`。图表是原生可编辑形状，不是工作簿驱动的 Office Chart，也不是位图。需要 PowerPoint 中再次编辑数据时，修改 `plan.json` 并重跑，或在 PPT 中修改相应形状；不要伪称存在内嵌数据工作簿。

`--mode deck` 生成多页学术 deck：第 1 页为完整图形摘要；随后每个面板一页（该面板实体与面板内关系放大、图表保留）；最后每个图表一页（放大到可读尺寸）。每页备注页含该页元素的来源映射与不确定性；`speaker_notes.md` 与备注一致。

## 3. PPTX 真实预览

为避免覆盖 SVG 的同名 PDF，在临时目录转换：

```bash
mkdir -p /app/work/pptx-preview
libreoffice --headless --convert-to pdf \
  --outdir /app/work/pptx-preview /app/output/graphical_abstract.pptx
mv /app/work/pptx-preview/graphical_abstract.pdf /app/output/slides.pdf
pdftoppm -png -r 150 -singlefile \
  /app/output/slides.pdf /app/output/slides
```

若 `soffice` 而非 `libreoffice` 可用，可替换命令名。两者都不可用或转换失败时，保留 PPTX 和 notes，`status=partial`，在 limits 写明没有真实 PPTX 预览；不能用 SVG 的 PNG 冒充 PPT 渲染。

## 4. 来源保持编辑

仅对已有 SVG 使用：

```bash
python3 "$SKILL_DIR/scripts/run_all.py" /app/work/plan.json \
  --out-dir /app/output --case /input/case.json --basename graphical_abstract --dpi 300 \
  --edit-source /input/original.svg --edit-operations /app/work/edit_operations.json
```

该入口依次调用 `edit_svg.py`、`validate.py --edit-report` 和 `finalize.py`，所以编辑案例
同样得到真实预览与完整 `result.json`。需要单独调试底层操作时，可直接运行
`edit_svg.py SOURCE OPERATIONS --plan PLAN --out-dir OUT --basename NAME --dpi 300`。

操作文件含非空 `operations`，支持 `set_text`、`set_attribute`、`set_style`、`remove`。每项有目标 `id` 和科学 `source`。同一 ID 只操作一次；不允许改 ID 或 xmlns；含 tspan 的文字会在目标 text 内合并为单一可编辑文本节点，并计入该目标子树的变更。示例见 `examples/edit_operations.json`。

编辑器重解析实际输出，并比较所有未定向 ID 子树的规范化哈希。父容器和新增空标准图层单独记录。无 ID 的元素不能独立保证；输入是位图或 PDF 时不能声称进行了来源保持编辑，应走 `redraw` 并说明限制。编辑模式不重跑 `render.py` 覆盖结果，也不把 `--determinism` 当作编辑验证。

## 5. 机械校验

```bash
python3 "$SKILL_DIR/scripts/validate.py" /app/work/plan.json \
  --out-dir /app/output --basename graphical_abstract --determinism \
  --pptx /app/output/graphical_abstract.pptx \
  --pptx-preview /app/output/slides.pdf /app/output/slides.png
```

编辑模式追加 `--edit-report /app/output/source_edit_report.json`，去掉 `--determinism`。若只要求 SVG，使用 `--only svg`；部分交付必须如实记录缺失导出件。

校验器覆盖：schema 与全局 ID、四要素、逐元素来源、CSV 行列值和哈希、SVG 图层和可编辑文本、PNG/PDF 实物、输出哈希、未解决溢出、同计划 SVG 重渲染一致性、PPTX/备注/预览、来源保持编辑和不确定性。

## 6. 字体、颜色和版面限制

- 优先 `--font "Noto Sans CJK SC"`；未指定时从系统发现中文字体并写入回退栈。SVG 不嵌入字体，只有实际 PDF 工具报告支持时才声明字体嵌入情况。
- 推荐色板：`#0072B2`、`#D55E00`、`#009E73`、`#CC79A7`、`#E69F00`、`#56B4E9`。语义色必须与图例一致，并辅以文字或线型。
- 默认阅读顺序为问题→方法→结果→结论。结果区应容纳最强证据，结论只保留材料支持的边界。
- 文本测量是确定性的字符宽度估计，不是字体光栅度量。密集关系标签仍可能重叠；必须查看真实 PNG 和 slides.png。
- PPTX 已用 OOXML 结构检查和 LibreOffice 渲染验证，但这不等同于 Microsoft PowerPoint 人工验收。
