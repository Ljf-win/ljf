# plan.json 规范

`plan.json` 是新建图稿的唯一事实源。渲染器、PPTX 导出器和校验器读取同一份文件；不要把另一套数值或标签写进后处理脚本。

## 1. 顶层结构

```json
{
  "meta": {},
  "narrative": {},
  "panels": [],
  "entities": [],
  "relations": [],
  "charts": [],
  "texts": [],
  "legend": [],
  "uncertainty": []
}
```

所有 ID 使用稳定、简短、无空格的字符串，且全局唯一。坐标、宽和高均为有限数。SVG 坐标单位为 px；默认 6.6667 px/mm。默认画布 `canvas_px=[1600,900]`、`canvas_mm=[240,135]`，或严格采用任务指定尺寸。`viewBox` 始终为 `0 0 W H`，不要把毫米坐标和像素坐标混用。

**新建图的几何可以省略**：面板/实体/图表的 `rect`、关系的 `waypoints` 由 `layout.py` 确定性补齐。结果面板权重更高；四要素正文自动进入面板底部；图表与实体占用不同区域；同列关系直连，遇中间实体时绕行。显式坐标始终保留不改动。

**重绘已有图时不使用自动几何替代原图**：根据真实页图填写显式 `rect` 与必要的 `waypoints`，保持可见拓扑、相对位置和层级。原图无对应四面板时，可用小型辅助面板承载四要素，但不能因此改写机制结构。

## 2. meta 与 narrative

`meta` 必填：

- `case_id`：来自实际 `case.json`，不要用材料文件名猜测。
- `kind`：`graphical_abstract`、`mechanism`、`process`、`chart` 或任务指定类型。
- `operation`：`create`、`redraw` 或 `source_edit`。
- `canvas_px`：`[W,H]`；`canvas_mm` 可选。
- `title`、`version`：版本随实质修改递增。
- `require_four_part`：新建图形摘要默认 `true`；仅当任务明确不是四要素摘要时为 `false`。
- `allow_overflow`：默认 `false`。只有无法消除且已登记不确定性的溢出才可设为 `true`。
- `human_confirmation`：没有真实人工确认时填 `not_performed`。

新建四要素摘要的 `narrative` 含 `question`、`method`、`results`、`conclusion`，每项为 `{"text":"...","source":{...}}`。`text` 是忠实压缩，不得引入原文没有的因果、显著性或适用范围。面板 `stage` 与这四项对应；辅助面板用 `other`。

## 3. source 证据锚点

科学元素必须有：

```json
{
  "file": "/input/actual-source.pdf",
  "page": 6,
  "section": "Results / Figure 3",
  "figure": "Figure 3",
  "record": "optional row/cell/element id",
  "quote": "actual short source wording"
}
```

- `file` 必须指向真实可读文件；页码、章节、图号、记录定位至少一项。
- 文本、实体、关系和结论应有短原文 `quote`；只来自原图的箭头或图元使用 `mode:"figure"`、真实 `figure`、`page` 和 `observation:"实际可见内容"`，不虚构 PDF 引文。figure-only 证据若另附 quote，仍会被逐字回查。
- CSV 用 `record` 写明行、列或单元格；`quote` 可为对应真实单元格文本。
- 纯装饰元素可设 `decorative=true`，但不能借装饰名义省去科学内容的来源。
- 推断内容必须 `uncertain=true` 并在 `uncertainty` 登记问题与处置；优先不画无法确认的推断。
- `source.quote` 分级：文本来源的实体、关系和 narrative 必须带 4–500 字原文摘录（缺失或回查不符 FAIL）；符合上述字段的 figure-only 来源以 `observation` 替代 quote。面板与独立文字可暂缺摘录（WARN），但文件与定位符始终必填。
- 图面预算：实体 ≤12、关系 ≤14、文本摘录 ≤60 字、图表系列 ≤4；单页摘要只保留主线。

## 4. 面板、实体、关系与文字

面板：

```json
{"id":"method","title":"2  METHOD","stage":"method",
 "rect":[420,120,350,650],"fill":"#EAF6F1","stroke":"#90A4AE","source":{}}
```

实体：

```json
{"id":"cell-a","panel":"method","label":"Cell A","shape":"cell",
 "rect":[480,280,220,150],"fill":"#E8F3FA","stroke":"#0072B2",
 "text_color":"#17202A","font_size":24,"note":"optional condition",
 "uncertain":false,"source":{}}
```

支持形状：`rect`、`roundrect`、`ellipse`、`circle`、`diamond`、`hexagon`、`cylinder`、`cell`、`particle`、`document`。形状只表达材料支持的类别，不能用细胞外形暗示材料未说明的亚型。

关系：

```json
{"id":"activates-1","from":"cell-a","to":"cell-b","kind":"arrow",
 "label":"activates","color":"#0072B2","width":3,
 "waypoints":[[720,350],[780,350]],"source":{}}
```

支持 `arrow`、`inhibition`、`bidirectional`、`dashed`、`binding`、`recycle`。`from→to` 必须对应原文作用方向；抑制用 `inhibition`，不能用普通箭头替代。`binding` 无箭头。显式 `waypoints` 包含端点，省略时渲染器连接最近边界。

独立文字：

```json
{"id":"takeaway","xy":[800,830],"content":"source-bounded conclusion",
 "role":"takeaway","font_size":24,"color":"#004D40",
 "align":"center","width":1400,"height":40,"source":{}}
```

`role` 为 `title`、`takeaway`、`caption`、`label`、`unit`。比例尺、样本量、统计标记和单位仅在材料明确给出时添加。可选 `height` 限定文本框，便于把面板正文与其他元素分区；SVG 与 PPTX 共用该高度。四要素对应的 `narrative-question/method/results/conclusion` 文本由布局器自动生成，勿重复添加。

## 5. charts 与真实数据

```json
{
  "id":"response-chart","type":"bar","rect":[850,405,280,290],
  "title":"Response","x":["Control","Treatment"],
  "series":[{"name":"Response","values":[2.0,5.0],
             "color":"#D55E00","column":"response"}],
  "x_label":"Group","y_label":"Response (example units)",
  "unit":"example units","show_values":true,
  "csv":"/input/actual.csv","x_column":"group","panel":"results",
  "data_sha256":"actual 64-character SHA256",
  "source":{"file":"/input/actual.csv","record":"rows 2-3","quote":"actual cells"}
}
```

- 类型为 `bar`（分组柱状）、`line`、`scatter`；每个系列的 `values` 与 `x` 等长。可选 `panel` 指定图表所属面板；缺省为 results 面板。
- `scatter` 的 `x` 必须为数值；柱/线图的 `x` 可为类别。
- 提供 `csv`、`x_column` 和系列 `column` 时，可以省略 `x` 与 `values`：`layout.py` 按列顺序从实际 CSV 逐单元格读入并计算 `data_sha256`。显式给出的值与 CSV 不符会被拒绝；校验器同样逐行核对类别、列名、数值和数据 SHA256——不是“数值在文件中出现过”就算通过。
- 保留原始有效数字和单位；计算值只有在任务要求时才计算，并记录公式与输入单元格。
- 负值、零值和常量区间由渲染器处理；不要手动补造使图形更好看的点。

## 6. 图例与不确定性

`legend` 项为 `{"label":"...","color":"#0072B2","kind":"arrow|inhibition|dashed|swatch"}`。颜色不是唯一编码：同时使用文字、线型、形状或直接标签。灰度打印后仍须能区分。

`uncertainty` 项为：

```json
{"element":"activates-1","issue":"what cannot be resolved from the material",
 "disposition":"omitted / dashed and marked / retained with explicit scope"}
```

## 7. 可复用起点

`examples/minimal_plan.json` 是完整可运行的**合成接口示例**，不是正式案例答案。复制其结构后必须替换全部科学内容、来源、数据和 `case_id`，不得保留示例数值。
