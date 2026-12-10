# 图模型模式与校验发现码

`model.json` 是示意图的唯一事实来源；`data.json` 是图表的唯一事实来源。
脚本下游（make_schematic / make_chart / verify_svg / export_svg）都读它们。
图上不出现模型之外的元素；模型里每条数据带逐字引文。

## model.json 顶层字段

| 字段 | 类型 | 必需 | 含义 |
|-|-|-|-|
| `title` | string | 建议 | 图题，画在图上方 |
| `figure_label` | string | 可选 | "Figure 3a" 之类，画在图题上方 |
| `canvas_width` | number | 可选 | 请求宽度（svg 单位，默认约 900）。内容超宽自动加宽 + `canvas_expanded` 警告，绝不裁剪 |
| `physical_width_mm` | number | 可选 | 打印物理宽度（mm），SVG width/height 带物理单位，导出据此算像素 |
| `export_preset` | string | 可选 | generic/nature/cell/plos/ieee，见 export-presets.md |
| `entities` | array | 是 | 见下 |
| `relations` | array | 是 | 见下 |
| `groups` | array | 可选 | 包含框；可嵌套 |
| `legend_extra` | array | 可选 | 额外图例项 `{key, meaning}`（如颜色语义） |

## 实体 / 关系 / 组

```json
{"id": "APC", "label": "APC", "type": "protein", "color": null,
 "rank": 1, "lane": 0,
 "evidence": {"quote": "…逐字…", "locator": "Background ¶1", "source": "doi:…"}}

{"id": "r1", "from": "Wnt", "to": "Frizzled", "type": "binds",
 "direction": "A_to_B", "label": "", "direct": true,
 "evidence": {"quote": "…", "locator": "…", "source": "…"},
 "review": {"negation_checked": true, "semantic_note": "co-IP 支持"}}

{"id": "destruction_complex", "label": "β-catenin destruction complex",
 "members": ["APC", "GSK3B", "Axin"],
 "evidence": {"quote": "…", "locator": "…", "source": "…"}}
```

- `id` 是关系/组引用的稳定 token；渲染器会 sanitize 成 SVG id。
- `label` 画在节点内（自动折行）；`type` 是节点内副标（功能角色），驱动
  默认配色。
- 关系的 `from`/`to` 编码**语句语义**（"A inhibits B" ⇒ from=A, to=B）；
  几何由渲染器决定。`direction: B_to_A` = 语句倒装（to 是主体）。
- `direct: false` ⇒ 虚线（证据只支持间接效应）。
- 组可嵌套（成员可以是组 id）；`contains` 的目标必须在某个组里，否则
  回读核对 fail。

## data.json（图表）要点

`chart_type` ∈ bar / grouped_bar / stacked_bar / line / scatter；
`x.categories` 与每个 series 的 `values`（及 `errors`）长度必须相等；
`y.min/max` 可空（自动取数并含 0）；每个 series 建议带 evidence（缺了是
warn，如实上报）。数值转录逐字保真。

## edits.json（编辑）

```json
{"ops": [
  {"op": "set_text", "target": "node-APC", "value": "APC", "reason": "…"},
  {"op": "set_attr", "target": "…", "attr": "data-label", "value": "…", "reason": "…"},
  {"op": "set_fill", "target": "…", "value": "#E8EEF9", "reason": "…"},
  {"op": "add_data", "target": "…", "data": {"evidence-quote": "…"}, "reason": "…"},
  {"op": "delete", "target": "edge-r7", "reason": "…"},
  {"op": "retag_edge", "target": "edge-r3", "data_type": "activates",
   "data_direction": "A_to_B", "reason": "…"}
]}
```

每个 op 带 reason；target 是元素 id，或 `{"text": "精确文本"}` /
`{"contains_text": "子串"}` 用于无 id 的外来 SVG。edit_svg 报告
preserved 证明（未动元素 canonical 子树逐字节不变）。

## 布局提示（可选，生物图强烈推荐）

- `entities[].rank`（number）：显式纵向层。给出任一 rank 即进入**全局网格
  布局**：所有节点按 rank 分行，组框事后包裹成员——区室与未分组节点可自由
  交错（带状布局做不到）。典型生物流向：配体 0 → 受体 1 → 胞质信号 2–3 →
  核内因子 4。
- `entities[].lane`（number）：同一 rank 内的列序（小者在左）。未给的节点
  保持自动重心排序。
- `groups[].kind = "compartment"`：区室框（细胞外/细胞膜/细胞质/细胞核），
  画成浅底虚线框。普通包含（复合物）不设 kind，画实线框。
- 不给任何提示时走自动带状布局（复合物成员聚为一组），两者可混用。

## 校验发现码

**errors（拒绝出图）**：`entity_missing_id` `duplicate_entity_id`
`entity_missing_label` `group_missing_id` `duplicate_group_id`
`dangling_group_member` `group_self_containment` `group_cycle`
`relation_missing_id` `duplicate_relation_id` `dangling_relation_endpoint`
`unknown_relation_type` `invalid_direction` `relation_no_evidence`
`empty_model`（chart：`unknown_chart_type` `no_x_categories` `no_series`
`series_missing_name` `duplicate_series_name` `series_value_count_mismatch`
`non_numeric_value` `series_error_count_mismatch` `y_range_inverted`）。

**warns（画，但带出）**：`entity_no_evidence` `id_needs_sanitising`
`empty_group` `group_no_evidence` `direction_uncertain` `self_loop`
`canvas_expanded` `cycle_broken_for_layout` `series_no_evidence`
`no_y_axis_label`。警告是合法的科学状态，带进 result.json，不许靠编造
"修复"。

**verify 检查码**（回读）：`entity_coverage` `entity_box`
`no_extra_elements` `relation_coverage` `marker_semantics`
`marker_geometry` `containment` `text_fit` `legend_coverage`
`legend_mapping` `data_mapping` `error_bars` `chart_geometry`。
