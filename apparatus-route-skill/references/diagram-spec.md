# 图稿规范与 plan.json Schema（diagram-spec）

本文件定义 Skill 的结构化中间表示（IR）：从输入材料提取出的「实体—连接—步骤—流向—数据」，
是渲染、校验与复核的共同依据。SKILL.md 中的 Phase 2 按本规范产出 `/app/work/plan.json`。

## 1. 顶层结构

```json
{
  "meta":   {"case_id": "...", "title": "图题", "kind": "apparatus|process|route|chart",
             "canvas_mm": [宽, 高], "font_size": 10},
  "grid":   {"cell_mm": [20, 16], "margin_mm": [10, 10]},
  "provenance": "图面依据的总体说明(文件:页/节)",
  "entities":    [...],
  "relations":   [...],
  "steps":       [...],      // process 类
  "phases":      [...],      // route 类
  "legend":      [...],
  "chart":       {...},      // chart 类
  "uncertainty": [...],
  "notes":       [...]
}
```

- `meta.kind` 决定渲染器走哪条支路；一个案例只选一种主图类。
- `canvas_mm` 默认 `[180, 130]`；装置复杂或实体超过 8 个时适当加大（最大 300×220）。
- `provenance` 为图面总体来源（例：`依据: 材料A.pdf p.3-5 方法节; 图3 原图对照`）。

## 2. entities（科学实体）

| 字段 | 必填 | 说明 |
|---|---|---|
| id | 是 | 唯一标识，如 `flask_1`；同源同类多个部件必须区分（`pump_a`/`pump_b`） |
| label | 是 | 图面文本，**必须使用材料中的原文术语**，不得自行改写或翻译换名 |
| shape | 否 | `box|cylinder|tank|pump|valve|sensor|source|sink|diamond|ellipse|note|step|milestone|phase` |
| cell / size_cells 或 xy_mm / wh_mm | 二选一 | 网格单元位置或毫米坐标；不填则按图类自动布 |
| fill / stroke | 否 | 颜色；同类实体同色，颜色必须与 legend 对应 |
| note | 否 | 小字注释（数值、规格），必须来自材料 |
| source | 是 | 见 §5 来源锚点 |
| uncertain | 否 | true 时渲染 `?` 标记并写入 uncertainty |

- 数量约束：材料说「三个泵」就必须有三个泵实体，不得合并、不得省略。
- 部件参数（温度、流速、尺寸）写进 `note`，只写材料给出的值。

## 3. relations（连接/流向）

| 字段 | 必填 | 说明 |
|---|---|---|
| id | 是 | 唯一 |
| from / to | 是 | 指向实体 id |
| kind | 是 | `pipe`(管路/物料) `arrow`(顺序/因果) `bidir`(双向) `dashed`(能量/信息/虚拟) `recycle`(回流/循环) `signal`(信号) |
| port_from / port_to | 否 | `n/s/e/w` 或 `auto`(默认，按两框几何位置自动选边) |
| waypoints | 否 | `[[x_mm,y_mm],...]` **中间点**列表，脚本自动连接起止端口；仅在自动走线不可用时给出 |
| label | 否 | 流向名称（物料名、信号名），用材料术语 |
| color | 是 | 与 legend 一致；物料蓝 `#1f77b4`、能量红 `#d62728`、信号绿 `#2ca02c`、废料灰 `#7f7f7f` |
| source | 是 | 见 §5 |
| uncertain | 否 | 同实体 |

- **方向规则**：from→to 的方向由材料的动词决定（流入/通入/泵至/返回/排出）。每步都要问：谁流向谁？
  材料若写「B 由 A 经泵送入」，方向是 A→泵→B，不是 B→A。
- 分流/合流用多条 relation 表达；废料出口用 `sink` 实体 + 灰线。
- 不得补画材料没有的连接；材料未说明的连接**不画**，并在 uncertainty 中记「连接未说明」。

## 4. steps / phases（顺序与阶段）

- `steps`: `[{"n":1,"label":"...","entity":"eid","source":{...}}]`，编号必须从 1 连续并实际显示，
  顺序必须与正文工艺描述一致；并行支路在 label 中写「与步骤 N 并行」。
- `phases`（route 类）: `{"id":"ph1","title":"阶段一: ...","cell":[0,0],"size_cells":[3,5],
  "entities":["e1","e2"],"milestones":[{"label":"...","source":{...}}],"source":{...}}`。
  实体归属以 `phases[].entities` 为准，实体上的 `phase` 字段是兼容别名，不能重复或冲突；
  阶段顺序由列位置表达，阶段间用 relation 连接目标实体；milestones 是阶段内菱形节点，
  未单列来源时继承所属阶段来源。
- 终止条件/循环回流：`recycle` 关系 + 在 label 写条件（如「不达标→返回」）。

## 5. source 来源锚点（每元素必填）

```json
{"file": "paper.pdf", "page": 3, "excerpt": "泵 A 以 10 mL/min 将反应液送入反应器",
 "mode": "text|figure|caption|data", "loc": "方法节第2段"}
```

- `excerpt` ≤ 60 字，**原文照抄**，作为复核凭据；`mode=figure` 表示依据图面本身。
- 每个实体/关系/步骤/数据映射都必须能指到一处来源；指不到的实体**要么删除，要么标 uncertain**。

## 6. legend（图例标注）

- 每条：`{"key":"material","label":"物料","color":"#1f77b4","style":"solid|dashed","marker":"arrow"}`。
- 规则：图上用到的每种线色/线型、每种实体填充色都必须有图例条目；图例不得有图上未使用的条目
  （check_diagram.py 会核对）。图例文字用材料术语（「冷却水」「废液」），不用代码名。

## 7. chart（数据图）与 data_encoding

- `chart`: `{"csv":"<绝对路径或相对plan路径>","type":"line|scatter|bar",
  "series":[{"name":"对照组","x":"列名","y":"列名","type":"line","color":"#...","marker":"o"}],
  "x_label":"...","y_label":"...","title":"..."}`。series.type 可覆盖 chart.type。
- **无需模型手抄 data_encoding**：渲染器直接从源 CSV 生成 `data_encoding.json`，逐点记录
  行号、系列、x/y 列名、原始字符串与渲染值；校验器按「行+系列+x/y」核对，不能只查数值
  是否碰巧出现在整表任意位置。x 支持数值或分类标签，y 必须为实际数值。
- 禁止手改数据；材料数据与图例单位必须一致，单位写在轴标签；不支持的图型标 partial，
  不得静默换成折线图。

## 8. uncertainty 与 notes

- `uncertainty`: `[{"element":"r3","issue":"材料未说明回流路径, 按工艺推断","disposition":"已按虚线标注并保留原文"}]`。
- 每一条 uncertain 实体/关系都必须在此登记；问题、处置方式分开写。
- `notes`: 图面级说明（如「原图方向与正文矛盾，按正文绘制」）。

## 9. 确定性

- plan.json 是唯一事实源；渲染器无随机数、无时间戳、id 顺序确定。
- 同一 plan.json 重跑必须产生字节级一致的 SVG（check_diagram.py --determinism 可验）。
