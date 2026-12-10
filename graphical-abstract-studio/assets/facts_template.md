# Facts 提取模板（P1 产物，写 /app/work/facts.md）

本文件是 plan.json 的唯一内容来源。**先完成本文件再写计划**；重复运行时保持字段顺序一致。文本引文为逐字短句（≤60 字），标注真实文件与页/节/图/记录。仅能从图中看到的内容在“摘录”栏写 `VISUAL: 客观所见`，计划中转成 `mode=figure + figure + page + observation`，不得伪造文字引文。无法确认的项写 `UNKNOWN` 并归入不确定性，禁止推测后直接上图。

## Question（研究问题，一句话）

text: 
source: file= page= section= quote=

## Method（方法主线，只保留理解结果所需步骤，≤6 步）

1. 
2. 
source: file= section= quote=

## Results（核心结果，每个数值一行）

| 数值 | 单位 | 对象/条件 | 文件 | 页/节/图 | 原文摘录 |
|---|---|---|---|---|---|

## Conclusion（结论，含研究条件与适用范围）

text: 
source: file= page= section= quote=

## Entities（图面实体，≤12 个；生物机制含区室/分子/细胞层级）

| id | 名称(照材料) | 类型(cell/organelle/molecule/material/device/sample/process) | 文件 | 页/图 | 摘录 |
|---|---|---|---|---|---|

## Relations（关系，≤14 条；逐条写方向动词）

| id | from | to | 方向动词(原文) | 类型(activates/inhibits/binds/transfers/next/recycle) | 文件 | 页/图 | 摘录 |
|---|---|---|---|---|---|---|---|

## Charts（有数据文件时）

- csv 路径、x_column、各系列 column、单位、标题
- 数据文件 SHA256
- 图例：每个系列颜色→名称
- 材料明确给出的误差/样本量/条件标注（没有则留空，不补）

## Uncertainty（无法确认项）

| 元素 | 问题 | 处置(省略/虚线+标记/保留并注明范围) |
|---|---|---|

## 视觉约束（来自 task.md）

canvas= 文件名= 必须包含= 禁止包含= 其他=
