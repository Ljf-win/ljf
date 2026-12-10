---
name: apparatus-route-diagram
description: 科研绘图工作台：把实验装置、工艺步骤、材料流向、技术路线或图表数据解析为可溯源的结构化图稿计划，生成可编辑分层 SVG 与真实 PNG/PDF 预览，支持已有 SVG 的源保留定点编辑，并完成溯源核对、机械校验与诚实交付。Use when the task asks to draw, redraw or edit apparatus schematics, process flowcharts, technical-route diagrams or data charts from papers, methods sections, equipment lists, datasets or existing figures, and deliver editable sources plus rendered previews with per-element evidence. Do not use for data analysis, numerical fitting, or decorative illustration that does not need to be traceable to source material.
---

# 装置图与技术路线图工作台

将实际材料转为「科学关系可核对、图面可编辑、预览可复跑」的科研图。配套资源：
`references/diagram-spec.md`（IR）、`references/verification-checklist.md`（语义复核）、
`references/failure-playbook.md`（异常）、`references/export-spec.md`（导出）、
`references/example-walkthrough.md`（合成示例）、`scripts/svgdiagram.py`（统一画布渲染）、
`scripts/check_diagram.py`（图面审计）、`scripts/case_contract.py`（合同兜底）、
`scripts/edit_svg.py`（源保留编辑）、`scripts/svg_to_pptx.py`（可选）。

## 0. 不可违反的规则

1. **每个实体、连接、步骤、数值都来自实际材料**，有文件+页/行+原文摘录或图页/bbox。
   不凭相邻位置补连接，不凭领域常识补部件；必要推断标 `uncertain` 并写明依据。
2. **术语、数量和数值照原文**；不换名、不合并同类多个部件、不擅自舍入或改单位。
3. **方向由材料动词决定**（流入/通入/泵至/返回/排出/循环）。recycle 只画返回方向，
   不自动画成双向；无来源箭头不画。
4. **真实交付**：不编造输入、文件、工具状态、测试或成绩。失败与限制写入 status/limits。
5. **先保存再完善**：启动即写 partial result.json，每完成一个阶段立即更新 /app/output。
6. **可复跑**：重构图以 plan.json 为事实源；已有 SVG 编辑以原 SVG+edits 为事实源。
   不声称“直接手改 SVG 后还能从旧 plan 无损复跑”。

## 1. 运行合同与资源定位

- 读 `/input/case.json`、`/input/task.md` 及其中实际材料，不根据文件名或领域标签猜内容。
- 中间文件在 `/app/work`；最终结果、可编辑源、预览和 result.json 在 `/app/output`。
- result.json 含精确 `case_id` 与原 `output_contract` 的**全部输出字段**；不能只套通用模板。
- 预算：64 次模型请求、900 秒、单响应 16384 tokens。本流程最多 22 次模型请求。
- 定位脚本：优先加载器提供的路径；否则：

```bash
SKILL_DIR="$(dirname "$(dirname "$(find /skills /app -path '*/scripts/svgdiagram.py' -print -quit)")")"
mkdir -p /app/work /app/output
```

## 2. 五阶段与预算硬上限

| 阶段 | 工作 | 请求上限 |
|---|---|---:|
| P0 发现 | 读案例/任务，初始化合同，盘点材料，选择编辑或重建通道 | 3 |
| P1 读材 | 提取文本/数据、渲染目标页、记录来源与版本 | 6 |
| P2 构图 | 写 plan.json；或写已有 SVG 的 edits 规范 | 3 |
| P3 渲染 | 导出三件套、布局/数据/合同审计，保存真实预览 | 3 |
| P4 复核 | 对照材料检查实体/方向/顺序/数值，修订后复渲 | 4 |
| P5 交付 | 写 result.json、finalizer 核验、保存复跑材料 | 3 |

到达阶段上限即带现有产物进入 P5，不能为追求完美耗尽预算。脚本运行不占模型请求；
只有读材料、看图复核和修订计划消耗请求。一个局部错误最多修两轮，仍失败则保存 partial。

## 3. P0 发现与提前交付

```bash
python3 "$SKILL_DIR/scripts/case_contract.py" init \
  --case /input/case.json --out-dir /app/output
```

随后读 case/task，登记材料路径、类型、大小与 SHA-256，抄录合同字段和 Task 指定的图号。
选择图类：`apparatus`（装置/接口）、`process`（步骤/流向）、`route`（阶段/里程碑）、
`chart`（实际数据图）。多图任务按 output_contract 逐个生成，不把多个要求挤成一张图。

选择通道：

- **源保留编辑**：任务要求修改已提供的可编辑 SVG，优先保留原节点/ID，仅做指定修改。
  可用工具包括 `pdftocairo` 得到的真实矢量页，但必须先检查文本/元素是否仍可编辑。
- **重建**：只有方法段、图注、PDF 页面、位图或数据时，按 P2 建立 plan.json。
  PDF/位图重建要明确写“重构图”，不能声称保留原始矢量节点。

若任务要求重绘某图，每个可见部件/标注/箭头都要入 IR；未要求修改的内容保持原义，
每处变化写 change_record。

## 4. P1 读材与保存来源

- PDF：`pdftotext -layout INPUT /app/work/materials/NAME.txt`。若文本几乎没有 CJK 或关键段落
  只剩拉丁字符/数字，不能据此猜中文：`pdftoppm -png -r 180 INPUT /app/work/materials/page`，
  逐页读图；有 `tesseract` 且中文包可用时先 OCR，再与残片和页面交叉核对。
- 指定 figure03/图3：先读图注、图邻近段、方法节；图注编号与正文名称逐项对应。
- 原始 PNG 图：`pdftoppm -f N -l N -singlefile -png -r 200 INPUT /app/output/source_figure`
  保存来源页/图证据。已有 SVG/PDF 源则复制为 source_figure.svg/.pdf，不改原文件。
- CSV/文本直接读。记录列名、完整行数、单位和缺失值；数值不得由模型手工估算。
- 在 `/app/work/materials/manifest.txt` 写真实路径、SHA-256、解析命令、页数/行数和解析失败项。

### 常见案例形态

| 形态 | 提取重点 | 不可出错 |
|---|---|---|
| 装置/装配 | 部件、数量、接口、编号、规格 | 同类多泵/多阀分开；材料未说明的接口不补 |
| 生物机理/通路 | 分子、细胞、激活/抑制/转化 | 箭头与 T 形含义分开；不发明机制 |
| 工艺/流程 | 主序、并行、决策、回流、终止 | steps 从1连续，编号实际显示在图面 |
| 技术路线 | 阶段、输入输出、方法、里程碑 | phases.entities 正确归属，阶段不是并列罗列 |
| 数据图 | 系列、实际行列、单位、图型 | 用源文件逐点绘制，不从旧截图估数 |

## 5. P2A 重建：写 plan.json

按 `references/diagram-spec.md` 写 `/app/work/plan.json`。核心骨架：

```json
{"meta":{"case_id":"…","title":"…","kind":"apparatus","canvas_mm":[180,130]},
 "provenance":"依据: <文件>:<页/节>",
 "entities":[{"id":"e1","label":"<材料原文>","shape":"box","cell":[0,0],
   "source":{"file":"…","page":1,"excerpt":"<原文≤60字>","mode":"text"}}],
 "relations":[{"id":"r1","from":"e1","to":"e2","kind":"pipe","label":"<流向>",
   "color":"#1f77b4","source":{"file":"…","page":1,"excerpt":"…","mode":"text"}}],
 "legend":[{"key":"material","label":"物料","color":"#1f77b4","style":"solid","marker":"arrow"}],
 "uncertainty":[]}
```

- 布局优先 cell；不加 cell 时渲染器自动无重叠布局。显式 cell/xy_mm 后必须跑布局审计。
- `waypoints` 只写**中间点**，脚本自动连接起止端口；不要在首尾重复端口。
- process 另加 `steps:[{"n":1,"entity":"e1","label":"…","source":{…}}]`；编号和步骤文字会实际绘制。
- route 用 `phases:[{"id":"p1","title":"…","entities":["e1"],"milestones":[…],"source":{…}}]`；
  `entity.phase` 仅作兼容别名。每个里程碑有来源，未单列时可 inherit 阶段来源。
- chart 用 `chart:{"csv":"绝对路径或相对plan路径","type":"line|scatter|bar",
  "series":[{"name":"…","x":"列","y":"列","type":"line","color":"#1f77b4"}]}`。
  渲染器自动生成 `data_encoding.json`，保留每行原始字符串与数值，无需模型手抄数据。
- 所有 `uncertain:true` 的元素逐一登记 `uncertainty[].element/issue/disposition`。

## 6. P2B 源保留：写 SVG edits

复制原 SVG 到 `/app/output/source_figure.svg`，读取实际元素 ID，不猜 ID。
`/app/work/edits.json` 结构：

```json
{"source_asset":{"sha256":"<sha256sum实测>"},
 "edits":[{"target_id":"实际元素ID","operation":"set_text","value":"修正文本",
   "reason":"材料依据","source":{"file":"…","page":1,"excerpt":"…","mode":"text"}}]}
```

支持 `set_text`、`set_attribute`、`remove_attribute`、`set_style`。执行：

```bash
python3 "$SKILL_DIR/scripts/edit_svg.py" /app/output/source_figure.svg \
  /app/work/edits.json --out-dir /app/output --render
```

检查 `edit_report.json`：input_unchanged=true、unchanged_nodes_verified=true，逐项 before/after
均有来源。渲染后端缺失可保留 SVG 并标 partial，不用截图冒充可编辑源。此通道不运行
`check_diagram.py`，但必须另存真实 PNG/PDF 预览（可用 `--render`）并检查源图差异。

## 7. P3 统一渲染与机械审计（重建通道）

```bash
python3 "$SKILL_DIR/scripts/svgdiagram.py" /app/work/plan.json \
  --out-dir /app/output --dpi 200
python3 "$SKILL_DIR/scripts/check_diagram.py" /app/work/plan.json \
  --out-dir /app/output --determinism
```

三件套来自**同一 Matplotlib 画布**；SVG 后处理只重建图层，不改几何。render_report.json
绑定 plan 哈希与实际文件哈希，旧 PNG/PDF 不能冒充本次输出。结构性 FAIL（重叠、越界、
未知端点、数据映射错误、文件缺失等）先修复；WARN（来源/图例不完整）优先补全。
每次修订 plan 后必须重新渲染，不能直接覆盖预览。查看 diagram.png 的可读性、中文、
箭头、编号和重叠；若图密，调大 canvas 或减少显式 cell，不靠压小到不可读字号解决。

## 8. P4 语义复核

按 `references/verification-checklist.md` 对照材料原文复核，不把机械 PASS 当科学正确：

1. 实体名称、类别、数量、规格与原文逐项一致；图注编号不丢。
2. 每条连接的 from/to 与原文动词一致；recycle 只有返回箭头；无凭空连接或断头线。
3. 步骤与正文顺序一致；并行/分支/回流/终止可见；阶段与里程碑归属正确。
4. 图例覆盖实际颜色/线型，不使用无意义颜色。
5. chart 逐点来自 data_encoding.json，x/y 配对、系列、单位与源文件一致。
6. SVG 的文本可编辑、实体/关系有命名分组；PNG/PDF 与 SVG 同画布且可读。

发现偏差：修改事实源 → 重渲染 → 复核。最多两轮；不能确认的标 uncertain，
记录于 `/app/work/verification_notes.md` 与 result.json，不猜过。

## 9. P5 合同交付

重建通道复制事实源和复跑脚本：

```bash
cp /app/work/plan.json /app/output/plan.json
mkdir -p /app/output/scripts
cp "$SKILL_DIR/scripts/svgdiagram.py" "$SKILL_DIR/scripts/check_diagram.py" /app/output/scripts/
```

源保留通道复制 edits.json 与 edit_svg.py，并保存原始 source_figure.svg。随后写 result.json：

```json
{"case_id":"<精确case_id>","status":"success|partial|failed",
 "task_summary":"…","diagram_kind":"apparatus|process|route|chart",
 "artifacts":[{"path":"diagram.svg","role":"editable_layered_source"},
              {"path":"diagram.png","role":"raster_preview"},
              {"path":"diagram.pdf","role":"vector_preview"},
              {"path":"plan.json","role":"structured_IR"}],
 "sources":[{"element":"…","file":"…","page":1,"excerpt":"…","mode":"text"}],
 "verification":{"mechanical":"<check/edit报告结论>","judged":[{"item":"…","result":"…","basis":"…"}],
                  "export_checks":{"dpi":200,"same_canvas":true,"svg_editable":true}},
 "uncertainty":[{"element":"…","issue":"…","disposition":"…"}],
 "change_record":[{"at":"UTC","what":"…","why":"…"}],
 "limits":null,"reproduce":"python3 scripts/svgdiagram.py plan.json --out-dir ."}
```

合同字段与本模板合并；缺值写 null 并在 limits 说明，不删字段。`sources` 覆盖全部关键元素，
完整逐元素锚点保留在 plan/edits 中，不能为凑数量重复。除图面事实外，记录输入版本、
实际导出检查、人工/模型确认、失败原因和修改记录。最后执行：

```bash
python3 "$SKILL_DIR/scripts/case_contract.py" finalize \
  --case /input/case.json --out-dir /app/output
python3 "$SKILL_DIR/scripts/case_contract.py" validate \
  --case /input/case.json --out-dir /app/output
```

finalizer 计算真实哈希、检查合同字段和必需文件；图面 FAIL 或缺文件时不能写 success。
合法的 partial 也必须注明 limits。不要为得到 success 删除错误记录。

## 10. 异常与交付前自查

异常按 `references/failure-playbook.md`：材料缺失/歧义/接口冲突分别记录；字体缺失用
`--font` 选择 render_report 中实际候选；PNG/PDF 失败保留 SVG+plan+脚本并标 partial；
输入无法解析则 failed；预算不足优先保证可编辑源、真实预览和合法 result.json。

- [ ] case_id 与 output_contract 全字段通过 case_contract 核验；
- [ ] 实际可编辑 SVG、同源 PNG/PDF 非空且已查看；中文字体无方框；
- [ ] 无实体重叠、越界、错误箭头、漏编号、错数据映射；
- [ ] 全部关键图面元素可溯源；uncertainty/change_record/limits 与图面一致；
- [ ] 源编辑保留未修改节点，重建不冒充原生编辑；
- [ ] 第三方可按复跑命令重建；无编造的文件、数值、成绩或日志。
