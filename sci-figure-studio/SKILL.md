---
name: sci-figure-studio
description: Generate or edit scientific figures - mechanism diagrams, pathway chains, experimental workflows, structural containment schematics, and data-driven charts (bar/line/scatter) - as traceable, layered, editable SVG with verified relation semantics, plus 300-dpi PNG and vector PDF exports with compliance checks. Parses source materials into a locator-indexed inventory, extracts an evidence-quoted entity/relation (or chart-data) model by agent scientific judgment, renders, then reads the drawing back to verify every relation type, the geometric direction of each arrow, containment, legend mapping and bar/point data values. Handles source-preserving edits of existing SVGs with preservation proof. Use for any "draw a mechanism/workflow/relationship figure or data chart from this paper or case material" task where scientific correctness of entities, arrows, hierarchy, units and legend-data mapping matters. Not for statistical computation or method choice, poster/cover layout, artistic illustration, or writing paper text.
---

# 科研示意图工作台：实体关系抽取 → 科学判读 → 建模 → 渲染 → 回读核对 → 导出

目标：从来源材料产出**科学正确性可被审稿人核验**的图稿——实体、箭头方向、
层级、数值单位逐项可溯源，同时交付可编辑 SVG 主源与合规导出件
（300 dpi PNG + PDF）。科学判断（实体识别、关系类型、方向、取舍）由执行
Agent 亲自完成；脚本只做解析、校验、渲染、回读、导出。全程在 `/app/work`
工作，最终产物进 `/app/output`。先读 `/input/case.json` 与 task.md，
**以真实文件为准，不要按记忆或标签假设材料内容**。

## 预算意识（评测环境：64 次模型请求 / 900 秒 / 每次回复 ≤16384 tokens）

- 每个 Step 标注预计请求数；全链约 8–14 次请求，留足余量给修复迭代。
- 尽早落盘：Step 1 的保底 result.json 是本 Skill 的"保命动作"；任何一步
  之后都可安全中断，产出仍是诚实的部分结果。
- 大材料先 grep/截读索引再精读相关页；不要把整篇 PDF 灌进一次回复。
- 脚本一律绝对路径调用 `/skills/weekly-skill/scripts/...`（评测容器 CWD
  不可控，相对路径会丢分）。

进度自检清单（走一步勾一步）：

```
- [ ] Step 1 读输入 + 亲笔保底 result.json
- [ ] Step 2 解析材料（脚本）
- [ ] Step 3 判读 + 实体关系表 / 数据表（Agent 亲自）
- [ ] Step 4 model.json / data.json + 画前校验
- [ ] Step 5 渲染分层 SVG
- [ ] Step 6 回读核对 + 导出
- [ ] Step 7 契约输出 + 校验
```

## 红线（脚本强制，非自律）

1. **关系表先行**：无逐字引文的关系拒画（`model_check` error
   `relation_no_evidence`）。引不出来 = 画不出来，这是特性不是失败。
2. **from/to 编码语句语义而非布局**："A inhibits B" ⇒ from: A, to: B；
   几何由渲染器决定，回读核对检查箭头尖端真的落在语义目标一侧。
3. **方向未明画成未明**：`direction: "unknown"`（虚线 + `?`），绝不靠
   合理性猜；否定句（"does not activate"）不画边、记 uncertainty。
4. **包含 = 嵌套组框**，不是边、不是并列；时序 = `precedes` 带步骤标。
5. **图上不得出现 model.json / data.json 之外的实体与数值**：回读核对
   逐项覆盖；手改 SVG 骗不过几何方向检查（篡改必被抓）。
6. **图表数值逐字保真**：柱高/点位与数据表一致（回读反算），图例与
   分类逐项对应，error bar 类型（SD/SEM/CI）材料写了才写。

## Step 1 — 读输入，亲笔保底（1 次请求）

1. **先 `ls -R /input` 看真实文件**，再读 `/input/case.json` 与 task.md
   （有 `environment/resources.yaml` 也扫一眼工具清单）。确认：`case_id`、
   材料路径（PDF/文本/已有 SVG/数据表）、图面约束（格式/尺寸/风格/期刊）、
   `output_contract`（dict、list（字符串或 `{name}` 对象）、可能不存在）。
   材料路径以实际文件为准，不按示例名假设。
2. **立刻亲笔写** `/app/output/result.json` 保底版：case_id + 契约全部字段
   （有契约逐字段镜像；无契约用 references/output-schema.md §5 默认契约）+
   每字段 `null` + `null_reasons` + `status: "running"`。之后每个 Step 只
   增强、不删除已填字段。（`scripts/init_result.py --case /input/case.json
   --work /app/work --output /app/output` 可一键生成同款脚手架；跑不了就
   亲笔写，保底不等脚本。）
3. 判定案例形态（task.md + 材料内容）：**生成示意图 / 生成图表 / 编辑已有
   SVG / 混合**。形态决定 Step 3–6 走哪条链。
4. 可选环境探针（0 请求，约 10 秒）：`python /skills/weekly-skill/scripts/
   selftest.py --work /app/work/selftest` 渲染最小示意图+图表并报告可用
   后端（cairosvg/PIL/matplotlib/字体等）。第一次进新容器跑一下，后面不猜。

**异常处置**：case.json 读不了 → result.json 写 `status: "failed_input"` +
原因；材料路径不存在 → 记入 `uncertainty`，按存在的材料继续
（保底优先于完美）。

## Step 2 — 解析材料（脚本，0 次请求）

```bash
python /skills/weekly-skill/scripts/parse_sources.py \
  --input <材料文件或目录> --out /app/work/materials_index.json
```

读回 `materials_index.json`：各文件 sha256 与状态、章节/页文本、
figures_tables（图表清单与页码）、SVG 元素清单（编辑案例用）、CSV 表。
**引文从解析文本逐字复制**（只修 PDF 换行），定位（文件 + 页/节/行）随之
确定——没有定位的引文不算证据。

**异常处置**：PDF 文字极少（扫描件）→ 记 `uncertainty`，容器有 ocr-tool 就
先渲染页为 PNG 再 OCR 后重跑解析；某文件 `status: "error"` → 不编造其内容，
缺口进 `uncertainty`。

## Step 3 — 科学判读 + 实体关系表 / 数据表（Agent 亲自，3–6 次请求）

这是 agent-in-the-loop 的核心步骤——**不要交给脚本**。

**判读门（硬步骤）**：基于 Step 2 索引逐句过材料，写
`/app/work/review.md`，每条关系回答六问（R1 引文逐字？R2 方向语义——
被动语态/否定句/部分恢复逐项查表？R3 因果层级？R4 数值单位保真？R5 矛盾
证据？R6 每个元素都有出处？）。句式→编码对照表、图表判读补充见
`references/scientific-review.md`。**写不完 review.md 不许渲染。** 六问
每条一行即可（`r3: 引文✓ 方向被动→B_to_A 层级间接 数值- 矛盾无`），不要
写长段落。

同一步把发现记进两个 JSON（脚本会原样带进 result.json，不要交给 Step 7
再补）：`/app/work/uncertainty.json`（字符串数组）与
`/app/work/change_records.json`（`[{"step","change","why"}]` 数组）。

**覆盖度自检（review.md 末段必写）**：材料相关段落里还有哪些候选陈述/
实体/数值没进表？逐条列出并写原因（太含糊/缺方向/重复）。目标是
「材料里有明确引文支撑的关系都进表」——**不多也不少**：有引文的漏画是
完整性缺口，没引文的硬凑是正确性硬伤。图表案例：材料图表里每一列数值
都必须出现在 data.json，一个都不许漏；材料没写的数值一个都不许补。

然后写 `/app/work/relation_table.json`（实体表 + 关系表 + 组，形状见
`references/output-schema.md` §2）：

- **实体表**：每个科学角色一条——label（源文印刷名）+ type（功能角色副标）+
  逐字引文 + 定位 + source id（DOI/文件名）。
- **关系表**：每条陈述的相互作用一条——from/to（语义主体/客体）+ type
  （9 种：activates/inhibits/binds/modifies/transports/indirect/precedes/
  contains/parallels）+ direction（A_to_B/B_to_A/bidirectional/unknown）+
  逐字引文 + 定位 + source id + review 摘要。
- 硬 case 规则照做：同义词合并记 uncertainty；被动语态方向按语义翻转；
  "A suppresses the effect of B on C" 作用对象是边；"required for" 是依赖
  不是激活；"correlates with" 不画因果边；间接证据拆链或 indirect 虚线；
  数值/单位/浓度进 label 逐字保真；包含句进 groups + contains；时序进
  precedes 带步骤标；无引文关系不进表。

**图表案例**：改写 `/app/work/data.json`（形状见 output-schema.md §4）——
分类、系列、数值、error bar 逐项从材料转录，逐字保真；材料没写的
（error bar 类型、归一化、对数轴）不写，进 uncertainty。

**生物机制图的布局提示（强烈推荐）**：实体可加 `rank`（纵向层：配体 0 →
受体 1 → 胞质 2–3 → 核 4）与 `lane`（同层列序）；组可加
`kind: "compartment"`（细胞外/膜/胞质/核，画浅底虚线区室框）。给了 rank
就走全局网格布局，区室与未分组节点自由交错；不给则自动带状布局。只写
材料支持的区室归属，拿不准的区室不进 groups、进 uncertainty。细节见
references/model-schema.md「布局提示」。

深挖抽取判据与场景时读 `references/scenario-playbooks.md`。

## Step 4 — model.json / data.json + 画前校验（脚本）

示意图：把两表 + 组装进 `/app/work/model.json`（结构按
`references/model-schema.md`——实体/关系/组 + evidence；关系 evidence.quote
必填）。图表：直接用 data.json。

```bash
python /skills/weekly-skill/scripts/model_check.py /app/work/model.json
```

写 model.json / data.json 时不必拘泥字段名：`model_check` 与两个渲染器会
**自动归一化**常见变体（nodes/edges/links、from/source、to/target、quote/
text、type 同义词如 phosphorylates→modifies、A→B 方向写法、数值字符串等），
修复动作记录在输出的 `normalized` 字段里（只改形不改义，绝不替你编证据）。
exit 0 = 干净（警告允许）。错误必须修（渲染器拒收）；警告
（entity_no_evidence、direction_uncertain、cycle_in_rank_graph、
canvas_expanded）是合法的科学状态：保留并带进 result.json，不许靠编造
"修复"。

## Step 5 — 渲染分层 SVG（脚本）

```bash
python /skills/weekly-skill/scripts/make_schematic.py /app/work/model.json \
  -o /app/work/figure.svg --report /app/work/layout.json
# 图表案例：
python /skills/weekly-skill/scripts/make_chart.py /app/work/data.json \
  -o /app/work/figure.svg --report /app/work/layout.json
```

产物：node-*/edge-*/group-*/legend 分组（图表为 bar-*/point-*/legend），
每个元素带 data-evidence-quote/-locator/-source（图表带 data-series/
data-category/data-value）。布局自动（最长路径分层，A_to_B 边向下）；内容
超宽时画布自动加宽 + `canvas_expanded` 警告，**绝不裁剪**。符号语义（实线
直接/虚线间接、三角箭头激活、钝端杠抑制、嵌套框包含、虚线+?未明）统一从
`symbols/symbols.json` 读取，约定见 `references/symbol-conventions.md`。

## Step 6 — 回读核对 + 导出（脚本，修复迭代 0–2 次请求）

```bash
python /skills/weekly-skill/scripts/verify_svg.py /app/work/model.json \
  /app/work/figure.svg --out /app/work/verify.json
```

核心防失效门，逐项产出 pass/fail/warn 行：

| 检查 | 抓什么 |
|-|-|
| entity / relation_coverage | 模型的实体/关系都画了且属性一致；图上没有模型外元素（篡改检测） |
| marker_semantics | 钝端杠=抑制、三角=激活、虚线=间接/未明、双箭头=双向，按符号库核对 |
| marker_geometry | **箭头尖端几何上必须落在语义目标一侧**——手改方向、渲染反向都 fail |
| containment | 组框真包住成员；非成员不被误包；contains 必有组 |
| text_fit / legend_coverage | 标签不溢出；每个画出的关系类型都在图例里 |
| legend_mapping / data_mapping | 图表：图例名=系列名；柱高/点位反算数值= data.json 值 |
| error_bars / chart_geometry | 误差棒存在性与类型声明；坐标基线可定位 |

失败处置：修**模型** → 重渲染 → 重核对（两轮迭代正常）；**绝不手补 SVG
骗过检查**。材料自相矛盾 → 保引文更强/更具体的那版图，双方引文进
`uncertainty`。核对通过后导出：

```bash
python /skills/weekly-skill/scripts/export_svg.py /app/work/figure.svg \
  -o /app/output --pdf --tiff --eps --dpi 300 --model /app/work/model.json
```

写 `<name>_300dpi.png` + `<name>.pdf`（+ `<name>_300dpi.tiff` 与
`<name>.eps`，覆盖题面 PDF/EPS/SVG/TIFF/PNG 全格式），后端降级链 cairosvg →
rsvg/inkscape → 浏览器 headless → 模型重渲（PIL/matplotlib），**每次后端失败都记入报告**
（含 PNG 分辨率/白底检查、PDF 头/页面宽高比/字体嵌入检查；细节见
references/export-presets.md）。把 figure.svg 和 model.json/data.json 拷进
/app/output 作为可编辑主源；导出的 PNG 即渲染预览。

## Step 7 — 契约输出与复核（脚本自动装配，≤1 次请求）

1. **不要手写 result.json 终稿**。确认 `/app/work/uncertainty.json`
   （字符串数组：实体歧义、unknown 方向、材料冲突、缺口）与
   `/app/work/change_records.json`（对象数组：step/change/why）已落盘，
   然后自动装配：

```bash
python /skills/weekly-skill/scripts/assemble_result.py \
  --case /input/case.json --work /app/work --output /app/output
```

   脚本从真实产物装配，**关键内容全量嵌入 result.json**（评审不开文件即可
   复核）：`content_map`（实体/关系/组全表 + 逐字引文 + 定位）、
   `compliance_checks`（逐条三元组 {item, template_value, applied, match}：
   关系语义、实体名、数据映射、导出检查逐项）、`gates`（每阶段闸门状态
   enforced/skipped_not_provided/not_found，没跑≠通过）、`render_evidence`
   （导出证据逐字行）、外加 `editable_source`/`exported_artifacts`/
   `rendered_preview`/`entity_relation_table`/`verification_report`/`sources`
   /`uncertainty`(+`exceptions`)/`change_records`/`execution_log`；任何缺失
   字段保持 null + null_reasons。status 由脚本按
   事实判定：verify fail=0 且导出全成且有 PNG → `complete`；有输出但不齐 →
   `partial`（附 status_reason）；只有保底 → `failed_render`。装配后校验：

```bash
python /skills/weekly-skill/scripts/check_result.py \
  --result /app/output/result.json --case /input/case.json
```

   直到退出码 0。

2. 完成前三问：每条画出的关系都能在材料里找到逐字引文吗（抽查 3 条
   data-evidence-quote）？箭头方向语义与几何都对吗？未答字段全部 null +
   原因了吗？任何一问答"否" → 回对应 Step 修复。

## 预算协议（评测：64 次模型请求 / 900 秒，超了直接丢分）

- 各步请求上限：Step 1≤1、Step 3≤5、Step 6 修复≤2、Step 7≤1；其余步骤
  全是脚本调用（0 请求）。全链控制在 **12 次请求以内**，剩下的是修复与
  意外余量，不要主动用满。
- 材料长时先读 materials_index.json 的章节/页清单再定向精读；单次回复
  只读你要回答的问题需要的那几段，不整篇灌入。
- **已用 ≥25 次请求 = 进入最小模式**：跳过 review.md 扩充与 legend_extra，
  只保证 relation_table/data.json 有引文 + 渲染 + 核对 + 导出 + 装配；
  所有妥协记入 change_records。
- 任何一步之后都允许中断：保底 result.json 已在 Step 1 落盘，中断不产生
  空结果。异常先记 uncertainty 再继续，不在一个问题上反复读材料。

## 编辑已有 SVG（source-preserving）案例

案例给的是改图而不是画图时：

1. 读 SVG（先跑 parse_sources 拿元素清单），定位 node-*/edge-*/group-*
   分组和 data-* 属性（本 Skill 产出的图完全自描述）。
2. **局部改动**（改标签/颜色/边类型/标题、移动元素、加标注文字、删无依赖
   元素、补证据标注）→ 写 edits JSON 跑：

```bash
python /skills/weekly-skill/scripts/edit_svg.py figure.svg edits.json \
  -o figure_edited.svg --report edits_report.json
```

   支持的 op：`set_text`（改文字并同步 data-label）、`set_fill`/`set_stroke`
   （目标可以是组，自动落到子元素）、`set_attr`、`add_data`（补证据标注）、
   `add_text`（新增标注文字，可带 data）、`move`（dx/dy 平移，transform
   叠加）、`delete`（拒删根级元素）、`retag_edge`（重算箭头几何）。每个 op
   带 reason；报告证明未动元素逐属性不变（preserved 计数）。然后重导出
   （Step 6 导出段）。同步更新 model.json 里的对应行。
3. **结构改动**（加删实体/关系、翻转方向）→ 从 SVG 的 data 属性重建/
   扩展 model.json，改模型重渲染重核对（edit_svg 的 retag_edge 会重算
   箭头几何；加删节点必须走重建）。
4. **外来 SVG（无 data 属性）**→ 用 `add_data` op 逐元素补证据标注 +
   从源材料重建模型重核对，不手改；记 change_records。

## 失败处置速查

| 情况 | 检测 | 动作 |
|-|-|-|
| 材料/案例读不了 | Step 1 / Step 2 | 保底已落，null_reasons 点名文件与问题 |
| 关系引不出引文 | model_check relation_no_evidence | 砍掉或找到引文；绝不无引文画 |
| 方向未明 / 否定句 | 抽取判断 | unknown（虚线+?）或砍掉；不猜 |
| 同义词/缩写实体 | 抽取判断 | 单实体 + 等价说明进 uncertainty |
| 引文冲突 | 两条引文打架 | 画更具体引文支撑的版本，双方进 uncertainty |
| 标签溢出 | verify text_fit warn | 缩短标签或换行重渲染；警告如实带出 |
| 画布不够 | canvas_expanded warn | 已自动加宽；或调 canvas_width |
| 图表数值被改 | verify data_mapping fail | 改回 data.json 重渲染；不手改 SVG |
| 导出后端失败 | export 报告逐项记录 | 自动降级（cairosvg→rsvg/inkscape→浏览器→模型重渲）；全挂则按存在的导出件如实报 status |
| verify 过不了 | verify exit 1 | 修模型循环；材料矛盾就保引文子集，verification_report 如实报 fails |

## 适用边界

适用：材料 → 机制图/通路链/实验流程/结构包含的**生成**；数据表 → 图表的
**生成**；已有 SVG 的 **source-preserving 编辑**。不适用：统计图表的数值
计算与统计方法选择（材料给什么画什么，不做新统计）、海报/封面版式设计、
艺术插画美化、论文正文写作。**不代画材料里不存在的关系**——无引文拒画是
特性不是失败。

## 最小调用示例

见 `/skills/weekly-skill/examples/README.md`（含输入、调用序列与示意输出，
全部明确标注为示例；示意模型 `examples/e7820-model.json` 可本地跑通全链）。
正式案例、白板与测评结果由平台提供，本 Skill 不含任何预制正式案例答案。
