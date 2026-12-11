# 模板、原生对象与真实渲染规则

## 1. 模板是真继承关系，不是背景截图

先用 `inspect-pptx` 记录：slide size、每个 master/layout 的 name、partname、placeholder `idx/type/geometry`、现有页关系链、notes、原生表格/图表、master/layout/theme 部件哈希，以及从 master/layout 关系图可达的媒体、图表和工作簿哈希。示例页独有且将删除的素材不要求保留，模板继承链引用资源不得被替换。

`from_template` 优先以实际模板 PPTX 为 `Presentation(template)` 的底稿，删除模板示例页但保留母版与版式，通过 `slides.add_slide(actual_layout)` 新建页面。无 `python-pptx` 时，标准库后端直接以实际模板 ZIP/OPC 包为底稿，删除示例页的展示引用并注册新 slide，写入真实 layout placeholder；须比对 master/layout/theme 及继承链资源的字节哈希。任何后端都不得新建空白默认 Presentation 后复制主题色，也不得把模板渲染图铺成背景。

`adapt_start_deck` 同时保留两个来源的证据：目标模板哈希和起始 deck 哈希。每页 `source_slide` 指向真实源页。编译器将原生图片、表格、图表、组合、连接符、OLE/媒体及其关系复制到目标页，图表数据与关联工作簿随 OPC 关系图保存；文本由审阅后的目标占位符承接，避免旧文本与新文本重叠。迁移报告逐对象记录保留或排除原因，不用“形状总数相近”代替图表类别、系列顺序和工作簿检查。

跨包关系不能直接附着源 Part。编译器递归克隆内部关系、重映射各部件的 `r:*` ID，并给冲突的 media/chart/workbook 分配唯一 partname；保存前后均检查 partname/ZIP 条目无重复。`source_shape` 必须存在、被 migration 选中，且与目标图片/表格/图表签名一致；未迁移对象不得以“expected”记录交付。删除示例页时也清理失效 section 成员和 custom-show 引用，保留实际 master/layout。

## 2. 选择 layout 和缺失占位符

优先精确选择任务指定的 master/layout；名称相同时也须位于正确 master。用 `layout_index` 前先读检查报告，不能猜索引。允许替代时，只在实际模板 master 中按标题、正文、图片、表格/图表需求排序，并在 build report 记录。

- 所需占位符存在：写入真实 `idx/type`，保留继承位置，避免无依据覆盖母版样式。
- 可选占位符缺失：省略次要内容，不挤占标题区。
- 必需占位符缺失：先选同 master 的其他真实 layout。
- 只能使用普通文本框/图片时：保留所选 master/layout 和主题，几何来自真正的正文/对象占位符或明确安全版心，不借用日期/页码框；无标题占位符使用独立标题区。记录 `ordinary_*_for_missing_placeholder`。fallback 同样执行角色字号下限与容量检查，不能写成“占位符已填充”。
- 任务指定不可替代的 layout/placeholder 缺失：该要求失败，状态 partial，说明缺失对象。

正文不得借助把页面截图化获得“可编辑”外观；正常文字、数据表和重绘图表须保留为 PPT 文本、`<a:tbl>` 和原生 chart。只有论文原图、复杂原图局部和明确不可重建的源对象使用位图。

## 3. 字体、溢出与批量一致性

字体与颜色优先继承模板主题。改变字体前读取 `fc-list`、模板字体和任务要求；中英文字体只使用运行环境实际存在或有明确回退的字体。导出后检查 `pdffonts` 和页面图像，字体替换、缺字、CJK 方框、乱码均不能视为通过。

溢出处理顺序：

1. 删除重复句、把解释移入讲稿；
2. 调整信息层级或改成两栏/图文布局；
3. 按固定页数约束重排其他页面；
4. 在任务允许且版心不足时调整已声明的字号阶梯，但不低于角色下限；
5. 仍不足则报告具体页的未解决溢出，不无限缩字或裁掉文本。

脚本的几何估高只用于构建前防错，CJK 按全宽字符估算；真实渲染优先。调整正文区时先完整物化继承后的 left/top/width/height，再修改所需边界，避免 python-pptx 占位符几何被局部写坏。整册检查同 layout 的标题锚点、正文起点、页边距、页脚、页码、引用位置、标题/正文/图注字号层级与主题强调色。不要只修封面和前几页。

正文与默认图片/表格/图表共享同一 body 容器时，正文和对象区分开，多个对象列成网格；显式坐标或显式占位符优先。迁移对象保留原始相对位置。分区用于消除默认重叠，不会自动判断图表的阅读顺序、母版对象的遮挡或科学图注的最佳位置。

普通正文默认下限 16 pt、标题下限 22 pt 只是脚本保守默认，任务或模板要求更大时从其要求。图注/来源可以更小，但必须实际渲染可读；不要用默认例外覆盖任务指定的最小字号。

## 4. 图表与容器

`fit: contain` 为默认策略，锁定可见宽高比，在容器内居中留白；`fill` 只允许真实 picture placeholder 的明确裁切，并在 build report 保存 crop。检查裁切后的可见图像比例，而非只检查原文件比例。多图并排共用对齐边、图注层级和可比尺寸，不能为等大而拉伸。

原生表格统一表头、数值对齐、单位和有效数字；原生图表保留类别顺序、系列顺序、轴标题、单位、图例和数据工作簿。迁移后比较源/目标的 shape ledger、chart 系列/类别和嵌入工作簿关系；发现顺序交换或缺图必须返工。

原生 `kind: scatter` 使用真正的 XY chart 与数值 X 轴。每个系列必须有独立、等长且有限的 `x_values` 和 `values`，例如：

```json
{"kind": "scatter", "series": [{"name": "Observed",
  "x_values": [1.0, 2.0], "values": [12.5, 14.0]}],
 "evidence_ids": ["E-XY"], "category_axis_title": "X units",
 "value_axis_title": "Y units", "caption": "Recreated from Table 2; paired X/Y observations."}
```

X、Y、标题和图注中的每个数值都参与证据锁。不能用文本 `categories` 代替 X 坐标，也不能根据两点连线推断因果或额外趋势。起始 deck 中的原生 XY chart 迁移在保存后也比对 X/Y 数值缓存和嵌入工作簿。

图片、表格和图表的 `caption` 是可见页面内容，不得仅留在 plan、备注或 evidence_map。优先使用显式 `caption_placeholder` 所引用的真实占位符；没有时使用对象区域内预留的可编辑文本框，图片区在剩余区域按 `contain` 放置。图注容量不足或剩余对象区过小时编译失败，须缩短图注、重排或扩大对象区域。`source_shape` 迁移对象仍保留原相对位置，需可见图注时使用实际占位符或在源页—目标页对照中给出明确的排版安排。

## 5. 真实渲染和逐页复核

`audit` 使用独立 LibreOffice profile 将最终保存的 PPTX 转为 PDF，再由 Poppler 将 PDF 每页转为 PNG。它记录命令、返回码、PPTX/PDF/PNG 哈希、页数、空白页候选、字体输出和联系表。不得用计划文本生成假 PNG 替代 Office 渲染。

在联系表之外，至少放大检查：文字最多页、图最多页、包含原生表格/图表页、迁移页及任何检测异常页，并检查 layout/master 上继承对象与新内容的关系。记录本页问题、修改内容、重新渲染结果。如果 PPTX 可编辑但真实渲染不可用，保留 PPTX 和明确 `render.status=unavailable/failed`，最终状态不能写 complete。

PDF 导出的阅读顺序可能把图表标签穿插在换行标题之间，`exported_text_contains` 按标题字符顺序和完整性匹配，仍须结合页面图像判断。大面积内容重叠、空白页候选和标题缺失阻断 complete；Agent 看过真实页面后可在绑定 deck 的 review record 中用具体 kind/slide/reason 解决已确认误报。

技术检查永远不写成“科学质量已认证”。`scientific_review.status` 默认是 `required`。只有 Agent 已对源文与实际导出逐页检查后，才在 review record 中填 `reviewer/reviewed_at/scientific_review/visual_review/pages`，每页写具体证据与渲染 note。`finalize` 对该记录及 PPTX/PDF/PNG 新鲜度逐项检查，缺页或旧 deck 哈希不能 complete；review 仍不是外部同行评议。

## 6. 版本与复跑

至少保留：输入清单与哈希、模板检查、页面计划、证据校验、build report、最终 evidence_map、QA report、渲染 manifest、最终 delivery manifest 和 result.json。把上一轮可用 PPTX/报告复制到 `/app/work/checkpoints/`，新版本通过 round-trip 和渲染后再替换 `/app/output` 的成果。

修改记录写具体对象和原因，例如“S06：删去重复背景句，正文保持 20 pt；根据 preview/slide-06.png 复查换行”，不要写无法复核的“全面优化”。效率增益只能记录实际耗时、实际返工页数或可复用步骤，不能预设优于基础 Agent。
