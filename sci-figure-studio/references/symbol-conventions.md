# 图形语法约定（symbol-conventions.md）

机器可读的符号语义在 `symbols/symbols.json`；渲染与回读核对都读它。
本文件解释语法和它防住的失效模式。

## 关系符号

| 关系 | 图形 | 判读要点 |
|-|-|-|
| activates | 实线 + 三角箭头指向目标 | 箭头尖端必须在语义目标一侧（几何回读检查） |
| inhibits | 实线 + 目标端垂直钝端杠 | 与激活的差别就是"杠 vs 三角"——画错 = 审稿硬伤 |
| binds | 线 + 两端小圆 | 无方向陈述，不画箭头 |
| modifies | 箭头 + 边标签（P/Ub/Ac…） | 标签逐字来源文 |
| transports | 实线箭头 | 移动/转运/分泌 |
| indirect | 虚线箭头 | 效应存在但机制未写明 |
| precedes | 实线箭头 + 步骤标 | 时序/流程，步骤数从材料数出 |
| contains | **嵌套组框，不是边** | 组框真包住成员（回读检查）；嵌套可递归 |
| parallels | 相邻摆放，无连接线 | 共现而非交互 |
| direction=unknown | 虚线 + "?" | 方向未明如实画未明，不靠合理性猜 |
| bidirectional | 双箭头 | 材料明示双向 |

## 布局语法

- 语义方向（A_to_B）自上而下分层（最长路径 rank）；同层按重心法排布；
  环被断开并记 `cycle_broken_for_layout`（图仍诚实，警告带出）。
- 组 = 垂直分带，成员排在带内；组框包住全部成员 + 组名左上角。
- 内容超宽自动加宽画布（`canvas_expanded`），**绝不裁剪**；标签自动折行，
  字号层级：图题 19 > 节点 14 > 图例 12 > 副标 10。
- 边路由走正交折线，边标签垫白底，避免文字被线穿过。

## 颜色语法

- 色板来自 `symbols/palettes.json`（Okabe-Ito 衍生，色盲安全）。
- 系列/分类颜色 = 顺序映射（或显式 color 字段）；图例自动生成同名同色，
  分类数目与数据表逐项一致（回读检查 legend_mapping）。
- 节点按 type 稳定取色（hash），type 相同的节点同色；无 type 用第一色。
- 不引入语义外的颜色：legend_extra 必须写明每个额外颜色的含义。

## 证据语法（data-evidence-*）

每个 node-* / edge-* / group-* 组带：

```
data-evidence-quote="材料逐字子串"
data-evidence-locator="文件 + 页/节/行"
data-evidence-source="DOI 或文件名"
```

边的几何自描述：`data-arrow-tip-x/y` + `data-arrow-vec-x/y`。回读核对用它们
证明箭头尖端落在语义目标一侧——**手改 SVG 骗不过几何方向检查**。

## 图表语法

- 柱/点位组带 `data-series` / `data-category` / `data-value`；
  回读用柱高反算数值与 data.json 比对（`data_mapping`）。
- 图例文本 = 系列名（`legend_mapping`）；error bar 类型在 legend 声明
  （SD/SEM/CI），材料没写就 uncertainty。
- 轴标签/单位逐字；y 范围自动或显式；负值向基线以下绘制。
