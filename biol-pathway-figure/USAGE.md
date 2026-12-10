# USAGE — 使用与方法说明（biol-pathway-figure）

## 1. 这个 Skill 解决什么问题

把生物机制/通路材料变成可复核、可编辑的科研图稿：实体类型与命名规范、
相互作用语义（激活/抑制/修饰/结合/转运）、通路方向与区室布局、图例与
数据编码、逐元素证据溯源、可编辑源文件与真实导出。判断标准不是"好看"，
而是三件事：图上每个元素能回溯到材料或权威命名；图例、配色与图面自洽；
他人能打开源文件改掉一个标签并重新导出。

## 2. 交付物

每个案例产出（写入输出目录）：

| 文件 | 说明 |
|---|---|
| figure.svg | 分层可编辑源文件：`layer-compartments/entities/relations/legend/notes`，元素带 id 与 `data-evid="locator|quote"` |
| figure.png | 1600×1000 px（200 dpi）真实渲染 |
| figure.pdf | 单页矢量 PDF，文本层可提取 |
| figure_model.json | 驱动渲染的语义模型（单一事实源） |
| edit_record.json | 元素级来源与修改记录（可核验追溯链） |
| result.json | 结构化结果：回填 case.json 声明的 output_contract 全部字段（公开示例为 case_id/status/editable_source/export_artifact/content_map/compliance_checks/exceptions 7 字段） |

图表类任务（柱状/折线/散点）同样交付 svg/png/pdf 三件套，数值必须来自
数据文件并在每根柱/每个点上带来源标记。

## 3. 调用步骤（Agent 或人）

```bash
# 1. 摄入
python3 scripts/ingest.py --input /input --output /app/output --work /app/work
# 2. 读源材料（PDF 按页 pdftotext / 渲染页理解布局；数据文件直接读）
# 3. 建模：先生成骨架再填空（坐标可省略，构建器自动排版）
python3 scripts/model_template.py --kind mechanism --out /app/work/figure_model.json
python3 scripts/model_validate.py --model /app/work/figure_model.json
# 3b. 逐字引用复核（quote 必须能在源文本中逐字找到）
python3 scripts/evidence_check.py --model /app/work/figure_model.json --input /input --work /app/work
# 4. 构建 + 导出
python3 scripts/build_svg.py --model /app/work/figure_model.json --out /app/output/figure.svg
python3 scripts/render_mpl.py --model /app/work/figure_model.json --outdir /app/output
#   （有浏览器工具时优先对 SVG 截图/打印，精确一致）
# 5. 目检 PNG（箭头/方向/区室/图例/标签），必要时改模型重渲染
# 6. 校验与收口
python3 scripts/check.py --output /app/output --model /app/work/figure_model.json --work /app/work
python3 scripts/finalize.py --input /input --output /app/output --work /app/work \
    --model /app/work/figure_model.json --pipeline <实际管道>
# 7. 复核 finalize 生成的 result.json 的 status/exceptions 是否如实
```

## 4. 依赖与版本

- Python ≥3.9，标准库为主；渲染回退依赖 matplotlib、numpy（scientific-python
  环境自带），校验依赖 PIL（可选，缺失时降级为 warn）。
- 脚本无网络依赖、无第三方安装要求；所有输入/输出路径均可通过参数覆盖，
  默认 `/input`、`/app/work`、`/app/output`。
- 本包资源约束：纯 UTF-8 文本，≤50 文件、单文件 ≤500KB、总量 ≤2MB、无符号链接。

## 5. 关键方法

- **先建模后渲染**：语义抽取与布局写入 figure_model.json，SVG/PNG/PDF 全部
  由同一模型确定性生成——三种格式语义必然一致，图例从模型编码自动生成；
  **坐标可省略**：构建器按区室+关系拓扑自动排版（确定性、防重叠），显式坐标
  仅用于覆盖。
- **结果自动装配**：finalize.py 从模型镜像 content_map、从 check 报告并入
  compliance_checks、按真实状态定 status——result.json 不会被代理手写破坏。
- **箭头即断言**：每种关系语义映射到不同箭头/端点（激活=实心三角、
  抑制=垂直横杠、修饰=圆点+标记、结合=无箭头、转运=空心箭头），
  证据强度映射线型（直接=实线、推断=虚线、不确定=点线），未知方向明确画"?"。
- **区室约束**：胞外—细胞膜（跨膜受体跨带）—胞质—核的标准分层；任何区室
  归属必须有材料依据。经典通路范式（受体→级联→转录因子、负调控、泛素化、
  核转位等）见 references/pathway_patterns.md。
- **证据链**：每个元素带 locator（文件#页/行）+ 逐字 quote；冲突并列保留并标
  source_conflict；缺信息记 missing_direction/not_in_source，不静默补造。

## 6. 适用场景与限制

- 适用：通路/机制图、流程图、多区室示意图、数据图表（柱/线/散点+误差）、
  已有 SVG 的来源保留式编辑。
- 限制：不做统计分析结论与显著性推断（只画给定数值并标注来源）；不做论文
  写作与版式美化；图面元素 >40 时要求拆面板；无 CJK 字体时英文标签+
  exception 记录；浏览器渲染不可用时退化为 matplotlib 孪生渲染（语义一致，
  像素级不同，管道记录在 export_artifact.pipeline）。

## 7. 失败处理与自查

- 任何阶段崩溃：ingest.py 已先写 legal partial result.json，不产生空交付。
- 空输入/坏 JSON/缺材料/超大文件：ingest 容错并记录（selftest 覆盖）。
- 导出失败：渲染回退链（浏览器→matplotlib→仅 SVG+partial），每一步降级都
  写入 exceptions 与 export_artifact.pipeline。
- 自查入口：`python3 scripts/selftest.py`（8 场景，全过 exit 0）与
  `python3 scripts/check.py`（SVG 解析/图层/证据覆盖/PNG 尺寸与非空白/
  PDF 页数/图例一致性）、`python3 scripts/evidence_check.py`
  （quote 逐字复核，防止改写式引用）。

## 8. 维护信息

- 版本：1.2.0（2026-12-10）。修改绘图语法时同步更新
  references/drawing_grammar.md 与 scripts/build_svg.py 的映射表，二者必须一致。
- 已知边界：matplotlib 孪生渲染与浏览器渲染存在字体度量的细微差异；
  PDF 文本层在无 pdftotext 的环境只做魔数校验。
- 许可：本 Skill 及示例可自由复用；合成示例（examples/）不得冒充正式案例。
