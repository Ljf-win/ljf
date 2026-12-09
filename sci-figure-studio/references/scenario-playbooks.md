# 场景手册：生成 / 编辑 / 图表 / 混合材料

SKILL.md 内联了红线与硬 case 速查；本文件是展开版，只在需要深挖某一场景时
读。判据与速查规则一致：先按 SKILL.md 走骨架，再按需来此取细节。

## 0. 三场景通用硬规则

1. 引文逐字（从 parse_sources 文本复制，只修 PDF 换行），locator =
   文件 + 页/节/行；没有定位的引文不算证据。
2. 方向不猜：材料没说就 `direction: "unknown"`（虚线 + ?）；说了就按语句
   语义定 from/to。被动语态、否定句、部分恢复句按 references/scientific-review.md
   的 R2 表逐条核对。
3. 数值保真：原样进 label，带原单位；四舍五入、补单位 = 编造。
4. 包含 = 嵌套组框（groups + contains），绝不画成边或并列；无交互并列
   共现用 parallels。
5. 判断留痕：同义词合并、冲突取舍、砍掉的关系都进 uncertainty / review.md，
   附双方引文——评审能复核每个决定。
6. 脚本绝对路径（/skills/weekly-skill/scripts/…）；工作进 /app/work，
   产物进 /app/output。

## 1. 生成场景（材料 → 新示意图）

判据：案例给材料（论文 PDF / 文本 / 数据表）要求画机制图、通路链、流程图
或结构包含图。走 SKILL.md Step 1–7 全链。

- 材料是 PDF：必须先 parse_sources 再抽取；直接读原始 PDF 会把换行/表格
  错读（实测失败点）。引文带页码定位。
- 材料含数据表：图例项、配色、标记形状与表列逐项对应（分类数目必须一致）；
  数值逐字保真。数据更新 = 改 model.json / data.json 重跑渲染-核对链。
- 材料给图面约束（尺寸/字号/色彩/期刊）：进 canvas_width、physical_width_mm、
  export_preset 等字段；内容放不下 → canvas_expanded 警告如实带出，绝不裁剪。
- 材料含公式/化学式：作为 label 或边标签保留原样（Unicode），不做 LaTeX。

完成标准：verify exit 0（fail=0）+ 抽查 3 条 data-evidence-quote 逐字命中
材料 + 图例覆盖每个画出的关系类型 + review.md 每条关系六问答完。

## 2. 编辑场景（改已有 SVG / 图表）

判据：案例给一个 SVG（本 Skill 风格或外来图）要求改。先判定改动类型：

| 改动类型 | 判别 | 处置 |
|-|-|-|
| 局部（改标签/颜色/标题、删无依赖元素、补证据标注） | 语义结构不变 | `edit_svg.py` + edits.json（每个 op 带 reason）；报告里 `preserved.unchanged_elements` 证明未动元素逐属性不变；重导出 |
| 结构（加删实体/关系、翻转方向、重组包含） | 语义结构变了 | 从 SVG 的 data-* 属性重建 model.json → 改模型 → 重渲染 → 重核对（edit_svg 的 retag_edge 会重算箭头几何，但加删节点必须重建模型） |
| 外来 SVG（无 data 属性） | 无法寻址 | 用 `add_data` op 逐元素补 data-evidence-*（引文来自源材料）→ 同步重建 model.json → 重核对；重建后按本 Skill 风格重渲染也是可选项，记 change_records |

防篡改语义：改完必须重跑 verify——几何方向检查会抓住任何 data 属性与实际
几何不符的手改。**绝不手补 SVG 骗过检查**（图例/箭头/包含都可能被回读抓住）。

完成标准：局部改 → preserved 证明 + 重导出成功；结构改 → verify exit 0；
change_records 讲清改了什么、为什么、没动什么。

## 3. 图表场景（材料 → 数据图）

判据：案例给数据表/带图论文要求画 bar / grouped bar / line / scatter 等。

- 走 Step 1–2 解析材料 → 人工转录 data.json（见 output-schema.md §4）→
  `make_chart.py` → `verify_svg.py`（回读柱高反算数值）→ 导出。
- 本课题**不做统计计算与方法选择**：材料给什么数值画什么数值；需要新统计
  量（如 t 检验）时按材料已有结论标注，不自行计算、不选方法；做不到的字段
  null + null_reasons + status partial。
- 负值/对数轴/归一化：data.json 里 y.min/max 显式声明；图面标注单位与归一化
  方式，材料没说就 uncertainty。

## 4. 混合 / 困难场景

- 多来源（论文 + 补充材料 + 案例文本）：每条 evidence 带 source id（DOI/
  文件名）；冲突 → 保更具体/更晚出的引文，双方引文 + 冲突说明进 uncertainty。
- 扫描件：文字极少 → 记 uncertainty，容器有 ocr-tool 就 OCR 后重跑解析
  （先渲染页为 PNG 再 OCR/视觉读）；不可行就只按可读部分画 + 声明缺口。
- 材料缺失/路径不对：按存在的材料继续，保底优先于完美；result.json 写清
  缺口文件与原因。
- 密集图（>40 关系）：拆子图（嵌套 groups）或加宽画布；长边不可避免时
  布局报告如实记录。
- 无契约 case：用 output-schema.md §5 默认契约兜底。

## 5. 失效模式对照（评分视角的自检）

| 评分视角的失效 | 本 Skill 防线 |
|-|-|
| 抑制画成激活 | 符号语义库（钝端杠=抑制、三角=激活）+ verify marker_semantics |
| 上下游颠倒 | from/to 编码语句语义 + 科学判读协议 R2 表 + verify marker_geometry（尖端必须落在语义目标一侧） |
| 否定句画成肯定 | R2 否定句规则：不画，砍掉记 uncertainty |
| 包含画成并列 | 嵌套组框 + verify containment（组框真包住成员） |
| 图里出现材料没有的实体/数值 | 无引文关系拒画（error）；实体无引文 warn 如实上报；回读覆盖检查（篡改检测） |
| 图例与数据对不上 | 图例自动从模型/数据生成 + legend_coverage / legend_mapping 检查；数值逐字保真 |
| 柱高与数据不符 | verify 回读柱高反算数值，逐 bar 比对 |
| 只交付位图 | SVG 主源（元素 id + data-evidence-*）+ 300dpi PNG + 矢量 PDF + 导出合规检查 |
| 改一个标签整图重画 | edit_svg 源保留编辑 + preserved 证明 |
| 导出不合规 | export_svg 降级链逐失败记录 + PNG 分辨率/白底 + PDF 头/页尺寸/字体嵌入检查 |
