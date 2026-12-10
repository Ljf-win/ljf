---
name: biol-pathway-figure
description: 生物机制图与通路图的可复核绘制 Skill。当任务要求依据科研材料（论文 PDF、机制文字、workorder、数据文件）绘制或编辑生物机制图、信号通路图、流程图或数据图表，并交付可编辑 SVG 源文件与真实 PNG/PDF 导出件时使用。覆盖实体抽取（基因/蛋白/复合物/细胞/区室）、相互作用语义（激活/抑制/修饰/结合/转运）、方向与区室布局、图例与数据编码、逐元素证据溯源与导出校验。不用于数值统计分析、实验方案设计或纯版式美化；纯数据统计请走分析流程，论文写作请走写作流程。
version: 1.2.0
---

# 生物机制图与通路图 Skill — 可复核的科研绘图工作流

把科研材料变成一张**能被逐条质疑的机制陈述**：每个节点、每条边、每个颜色都有来源，图例与实际编码一致，别人能打开源文件改一个标签并重新导出。

## 1. 适用与不适用

- **用**：依据给定材料绘制机制图/通路图/流程图；按材料数据绘制柱状/折线/散点图；编辑已有可编辑图源（保留其余元素，记录改动）；三种情况都要交付 SVG + PNG + PDF + 证据映射。
- **不用**：统计分析与显著性计算结论（本 Skill 只画给定的数值及其出处）；实验方案设计；论文写作与版式美化；无材料依据的示意图创作（此时输出 insufficient_material，不编造内容）。

## 2. 目录与调用

Skill 位于 `/skills/weekly-skill`。运行环境、预算与路径契约见 `references/runtime_notes.md`（先读它）。

```bash
python3 /skills/weekly-skill/scripts/ingest.py          # S0: 扫描 /input，写 partial result.json
python3 /skills/weekly-skill/scripts/model_template.py --kind mechanism --out /app/work/figure_model.json   # S2 骨架
python3 /skills/weekly-skill/scripts/model_template.py --kind chart --out /app/work/chart_model.json        # S2 骨架
python3 /skills/weekly-skill/scripts/model_validate.py --model /app/work/figure_model.json
python3 /skills/weekly-skill/scripts/evidence_check.py --model <model> --input /input --work /app/work   # S4: quote 逐字复核
python3 /skills/weekly-skill/scripts/build_svg.py --model /app/work/figure_model.json --out /app/output/figure.svg
python3 /skills/weekly-skill/scripts/build_chart_svg.py --model /app/work/chart_model.json --out /app/output/figure.svg
python3 /skills/weekly-skill/scripts/render_mpl.py --model <model> --outdir /app/output [--type mechanism|chart]
python3 /skills/weekly-skill/scripts/check.py --output /app/output --model <model> --work /app/work
python3 /skills/weekly-skill/scripts/finalize.py --input /input --output /app/output --work /app/work \
    --model <model> [--pipeline <实际渲染管道>]   # S5: 自动装配 result.json
python3 /skills/weekly-skill/scripts/selftest.py        # 只用合成示例，验证管线本身
```

脚本只做确定性的机械工作（解析、校验、渲染、检查、装配结果）；**语义判断由 Agent 完成**：读材料、抽取实体与关系、填 model JSON、目检渲染。脚本不会替你下科学结论。

## 3. 工作流（按预算执行，见 runtime_notes.md §2）

**S0 摄入（≤3 请求）**：运行 ingest.py（扫描 /input 并写好 partial result.json）；然后直接读 case.json、task.md、artifacts/figure-workorder.json。workorder 的键名不要假设——先看它的实际结构，提取：目标图类型、必含实体/关系/区室/面板、输出格式、指定的源材料。case.json 的 `output_contract` 字段数组**原样回填**到 result.json（公开示例为 7 字段，实际以 case.json 声明为准，见 §4）。

**S1 读源（≤12 请求）**：对 workorder/task.md 指定的每份源材料：若 work/extracted/ 下已有 ingest 抽取的 PDF 文本（inventory.json 的 files[].extracted），直接分段读它（每段约 1500 token，保留 PAGE 标记做页码锚点）；否则 PDF 用 pdf-text-tool **按页提取**文本（每页单独一次调用、记录页码；页文本超 2000 token 时按段落截取并保留页码锚点），需要理解原图空间布局时用 pdf-render-tool 渲染该页查看（只用于理解，不用于抄像素）；数据文件（CSV/XLSX）直接读取，数值必须来自数据本身。扫描版 PDF 用 OCR，locator 标 `#pN-ocr`。禁止把整份长 PDF 塞进一次结果，避免超出单响应 token 上限。

**S2 建模（≤14 请求）**：先用 model_template.py 生成骨架再**填空**（不要从零手写整份 JSON），写 `/app/work/figure_model.json`（机制图）或 `chart_model.json`（图表），逐元素附证据。规则见 `references/drawing_grammar.md`、`references/evidence_rules.md`、`references/pathway_patterns.md`（先读再动笔；pathway_patterns 是受体→级联→转录因子等通用范式的定型与命名陷阱）。写完跑 model_validate.py，报错清零才算过。**每个实体/关系必须有 locator + 逐字 quote**——quote 必须是源文本中逐字出现的原文片段（复制粘贴，省略处用 …，不得改写词语），evidence_check.py 会逐字复核；缺方向信息就画无头 bind 或 unknown 语义并记 exception，绝不编方向。**覆盖核对**：把 workorder/task.md 要求的实体、相互作用、并行分支、反馈环、区室、图例项、导出格式逐项对应到 model 元素，写进 compliance_checks 的 `CC-workorder-coverage`（每项 pass / not_found→exception），保证"要求画的全画了"。

figure_model.json 顶层键：`meta{title,note}`、`compartments[]{id,name,band_y0,band_y1,evidence?}`、`entities[]{id,type,label,compartment,x?,y?,width?,height?,italic?,evidence{locator,quote}}`、`relations[]{id,source,target,semantics,evidence_strength,edge_label?,feedback?,evidence{locator,quote}}`、`data_encodings[]`、`legend[]`。**坐标可省略**：不写 x/y 时 build_svg.py 按区室+关系拓扑自动排版（确定性、防重叠）；写坐标时须在 1600×1000 画布内（y 向下增长），**y<64 是图标题区**，区室 band 从 y≥64 开始、高约 170px，节点宽 110–230px、跨膜受体 y 取膜带中线。尺度参考 `examples/demo_model.json`（合成示例）。

**S3 构建与导出（≤5 请求）**：build_svg.py / build_chart_svg.py 生成分层可编辑 SVG；导出 PNG/PDF 按 `references/export_spec.md` §2：优先浏览器对 SVG 本身截图/打印（精确一致），失败两次就用 render_mpl.py（同一模型的 matplotlib 孪生渲染，必可用）。导出管道写进 export_artifact。

**S4 目检与修正（≤8 请求）**：**必须**目检 figure.png：箭头类型（三角=激活、横杠=抑制、圆点=修饰、空心=转运）、方向、区室归属、受体是否跨膜、图例与图面、标签重叠/豆腐块、标题与来源脚注。发现问题改 model 重渲染，最多 2 轮。图例由构建器从模型编码自动生成，保证一致；你要检查的是 data_encodings 是否如实描述图面。**跑 evidence_check.py 复核逐字引用**：not_found 的 quote 回到对应页重读源文本，替换为逐字出现的原文片段（找不到证据支撑的，quote 置 null 并记 exception，不要保留改写句）。

**S5 收口（≤6 请求）**：写 edit_record.json（每元素 added/kept/edited/removed + 来源，见 evidence_rules.md §5）；跑 check.py；然后**用 finalize.py 自动装配 result.json**（从模型镜像 content_map、并入 check 报告为 compliance_checks、按真实状态定 status）——不要手写 result.json，避免字段漂移。装配后通读一遍：status 与 exceptions 是否如实（有缺口→partial；材料缺失→insufficient_material；全链路 check 无 FAIL 且证据全覆盖→complete）；把 workorder 覆盖核对补进 compliance_checks；`ls -la /app/output` 确认文件齐。任何阶段超预算：立即用 finalize.py 收口（partial）。

## 4. result.json 契约（回填 case.json 声明的全部字段）

先读 `/input/case.json` 的 `output_contract` 数组，**该数组声明的每个字段都要在 result.json 顶层原样回填**（本题公开示例为 7 字段；若实际案例声明更多或不同字段，以 case.json 为准，缺值填 null/[]，不改名不删键）。7 字段示例如下：

```json
{
  "case_id": "<input case.json 的 case_id>",
  "status": "complete|partial|insufficient_material|failed",
  "editable_source": {"path":"figure.svg","format":"svg",
    "layers":["compartments","entities","relations","legend","notes"],
    "edit_record":"edit_record.json",
    "notes":"labels are <text>; every element has id + data-evid; fonts replaceable"},
  "export_artifact": [
    {"path":"figure.png","width_px":1600,"height_px":1000,"dpi":200,
     "pipeline":"<browser-svg-render|render_mpl>","checks":{"magic":"PNG","nonblank":true}},
    {"path":"figure.pdf","pages":1,"pipeline":"<...>","checks":{"magic":"%PDF-"}}
  ],
  "content_map": {
    "entities":[{"id":"E1","type":"protein","label":"SMAD1",
                 "locator":"materials/s1.pdf#p4","quote":"…","uncertainty":null}],
    "relations":[{"id":"R1","source":"E1","target":"E2","semantics":"phosphorylate",
                  "evidence_strength":"direct","locator":"…","quote":"…"}],
    "compartments":[{"id":"C1","name":"cytoplasm","locator":"…","quote":"…"}],
    "data_encodings":[{"channel":"shape|fill_color|arrow_head|line_style|node_size",
                       "rule":"…","mapping":{}}],
    "legend":[{"id":"L1","title":"…","kind":"entity_type|relation_type|line_style"}],
    "sources":[{"path":"materials/s1.pdf","sha256":"…"}]
  },
  "compliance_checks": [
    {"id":"CC-evidence-entities","check":"entity_evidence_coverage",
     "status":"pass","detail":"7/7 entities have locator+quote"}
  ],
  "exceptions": [
    {"type":"missing_direction|source_conflict|not_in_source|name_ambiguity|"
            "font_missing_cjk|export_fallback|non_deterministic_render",
     "item":"R4","detail":"…","handled_by":"…"}
  ]
}
```

- 不要增删 case.json 声明的顶层键；状态语义与失败处置见 runtime_notes.md §3/§4。
- status 必须诚实：有缺口就是 partial；材料不足就是 insufficient_material；完整闭环且 check 无 FAIL 才是 complete。
- 来源、不确定性、修改记录必须包含（见 content_map 与 edit_record.json）。

## 5. 编辑任务模式（source-preserving edit）

若 case/task 要求编辑已有可编辑图源（SVG/draw.io 或 Office 图件）：

1. 读原文件全文（SVG 直接读文本；PPTX 用 office-renderer 或解包 XML），**先定位**要改的元素 id/文本，确认其余元素有哪些。
2. 只改任务要求的元素：改标签用文本替换，改关系改路径/箭头端点，其余字节不动。
3. 每个改动在 edit_record.json 记 `{element_id, action:"edited", before, after, locator, quote}`，未动元素数记入 `kept_untouched`。
4. 改完重新导出 PNG/PDF（浏览器渲染或 office-renderer）并目检；渲染失败时保留改后 SVG 并记 export_fallback exception。
5. 禁止整图重画来"顺带"修改未要求的元素；原图缺失待改元素时报 not_in_source exception 而不是画一个假的。

## 6. 最小调用示例（示意输出，非正式案例）

输入见 `examples/demo_input/`（全部为合成自测材料，已标注）：case.json + task.md + artifacts/figure-workorder.json + materials/source1.md + data/expression.csv；示意模型 `examples/demo_model.json`、`examples/demo_chart_model.json`。跑通后示意输出：`figure.svg`（分层、带 data-evid）、`figure.png`（1600×1000）、`figure.pdf`、`result.json`、`edit_record.json`。`scripts/selftest.py` 用这些合成示例自测 8 种场景（正常/图表/自动布局/空输入/坏 JSON/缺材料/超大文件/坏引用），见 `selftest.md`。

## 7. 硬性红线

1. 不抄原图像素、不补材料没有的实体/关系/方向。
2. 图例由构建器生成，手改图例=不一致风险，禁止。
3. 交付必须有可编辑 SVG + 真实 PNG/PDF；只有位图或只有 SVG 都算不完整。
4. 数值必须有数据来源（locator+quote 或 evidence.value），不编造。
5. 结果只写真实发生的状态与检查；不伪造成绩、日志或运行记录。
