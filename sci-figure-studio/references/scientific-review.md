# 科学判读协议（scientific-review.md）

题面要求与组织方修订都明确：**科学判断由执行 Agent 亲自完成，脚本只做解析、
校验、渲染与回读**。判读不是「找到一句话就画一条边」，而是逐条回答下面的
问题并把回答写进 `/app/work/review.md`（每条关系一段）与 relation_table.json
的 `review` 字段。这既是防错机制，也是给 LLM 评委的可复核判断痕迹。

## 每条关系必答（R1–R6）

**R1 证据是逐字的吗？** quote 必须从 materials_index.json 的文本里复制（只修
PDF 换行），并带 locator（文件 + 页/节/行）与 source。没有定位的引文不算证据。

**R2 方向语义真的像你想的那样吗？** 这是最常见的错。逐项检查：

| 句式 | 正确编码 | 常见错误 |
|-|-|-|
| "A inhibits B" / "A suppresses B" | from=A, to=B, type=inhibits | 画成激活 |
| "B is inhibited by A"（被动语态） | from=A, to=B, type=inhibits | 上下游颠倒 |
| "A was reduced upon B treatment" | from=B, to=A, type=inhibits | 颠倒 |
| "A does not activate B" / "failed to induce" | **不画激活边**；如材料只给阴性结论，砍掉并记 uncertainty | 画成激活 |
| "A suppresses the effect of B on C" | 作用对象是 B→C 这条边：from=A 作用于 edge(B,C)，用 `modifies` 加 label "suppresses"，或拆成 A inhibits (B→C 的产物)，按材料措辞定 | 画成 A inhibits B |
| "A partially rescues B" | A 促进 B 恢复，但保留 partial 说明进 uncertainty | 画成完全激活 |
| "A is required for B" | 依赖关系：A→B（A 支持 B 的发生），记 semantic_note | 画成 B→A |
| "A correlates with B" | **不画因果边**；相关性是 parallels/adjacency + 说明 | 画成因果箭头 |
| "A, B and C were co-expressed" | parallels，无交互边 | 画成两两激活 |

**R3 因果层级是什么？** "leads to / induces / causes / drives" ⇒ 直接边；
"involved in / associated with / may contribute to" ⇒ `indirect` 虚线或
砍掉；"X leads to Y via Z" 优先拆链 X→Z→Y（每跳都要有自己的引文），拆不了
才用 indirect。证据是敲低/过表达/抑制剂实验的，把实验类型写进
semantic_note（评审需要知道方向判断的依据强度）。

**R4 数值与单位保真吗？** "3.3–10.4%" 原样进 label；不四舍五入、不换算单位、
不补单位。图表案例：error bar 是 SD、SEM 还是 CI、n 是多少、归一化方式、
对数轴——材料写了才写，没写就记 uncertainty。

**R5 有矛盾证据吗？** 同一关系在不同来源/不同段落打架 ⇒ 保更具体（有实验
支撑、有定量、更晚发表）的那版画图，双方引文 + 取舍理由进 uncertainty。
材料自相矛盾不是画图者的错，掩盖矛盾才是。

**R6 图上每个元素都有出处吗？** 画出的实体、关系、数值必须一一对应
relation_table/data.json 行；材料里不存在的基因名、浓度、时间点不得出现。
review.md 最后写一行"未使用的关系"清单：你考虑过但砍掉的关系及原因。

## 实体判读补充

- 同义词/缩写（"β-catenin" vs "CTNNB1"）：一个实体，label 用源文印法，
  等价说明进 uncertainty；源文明确区分的两个名字保持两个实体。
- 组/复合物（"X complex consists of A, B, C"）：groups + contains；
  成员逐字来源文。
- 时序（"first … then …"）：precedes 带步骤标；步骤数从材料数出来。

## 图表案例的判读补充

- 分类变量：图例项、颜色、标记形状与数据表的分类**逐项一致**，分类数目
  必须相等（分类数不匹配是审稿硬伤）。
- 数值：柱高/点位与 data.json 数值一致（verify 会回读反算，编造必被抓）。
- 轴：x/y 标签、单位、刻度范围从材料读出；对数/归一化必须声明。
- 改数据后重绘：改 data.json → 重跑 make_chart → verify → export，
  不手改 SVG。

## review.md 格式（每条关系一段）

```
### r1  Wnt — binds → Frizzled
R1 quote: "…" (paper.pdf p.2 ¶1, doi:…)
R2 direction: A_to_B；被动语态检查：无
R3 causal level: 直接结合，实验类型：co-IP
R4 numbers: 无
R5 conflicts: 无
R6 reviewed against: 实体表第 1、3 行
```

写不完 review.md 就不许渲染——判读留痕是本 Skill 的硬步骤，不是可选动作。
