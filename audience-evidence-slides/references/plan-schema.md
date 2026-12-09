# `deck_plan.json` 字段与审计记录

计划必须是 UTF-8 JSON，`schema_version` 为 `audience-evidence-deck/v1`。完整可运行结构见 `examples/minimal/plan.json`。以下字段是管线实际检查的接口，不是建议性格式。

## 1. 顶层字段

| 字段 | 类型与含义 |
| --- | --- |
| `case_id` | 与 `/input/case.json` 一致 |
| `mode` | `generate`、`adapt` 或 `scoped_edit` |
| `template` | generate 使用的实际 `.pptx`；保留母版和布局 |
| `starting_deck` | adapt/scoped_edit 使用的实际起始 `.pptx` |
| `allow_structure_changes` | adapt 中是否允许增删/重排；只有任务明确授权才设 `true`，scoped_edit 永远不允许 |
| `constraints` | 固定听众、目标、页数和时间 |
| `constraint_provenance` | 每项约束的值、任务定位和 `given/inferred/assumed/missing/not_applicable` 等状态 |
| `sources` | 实际来源文件及哈希 |
| `evidence` | 全局证据账本，ID 在全稿唯一 |
| `slides` | 最终页面顺序；数量等于 `constraints.slide_count` |
| `coverage` | 源章节/图/表/关键公式的使用或省略矩阵 |
| `narrative_candidates` | generate/adapt 至少两个候选叙事，各含 `candidate_id`、`sequence`、`tradeoff` |
| `selected_narrative`、`selection_reason` | 已选候选及基于听众/时长/证据的理由 |
| `selection_decisions` | 其他内容、备用页、模板或图表取舍记录 |
| `qa` | 至少一个、通常 4–8 个来源特定追问 |
| `uncertainties` | 材料、解析、假设、渲染与编辑保真的不确定性 |

`constraints` 必填：

```json
{
  "audience": "实际听众",
  "goal": "可检查的汇报目标",
  "slide_count": 8,
  "session_seconds": 720,
  "main_talk_seconds": 600,
  "qa_seconds": 120,
  "buffer_seconds": 0,
  "backup_counted_in_slide_cap": true
}
```

时间必须满足 `session_seconds = main_talk_seconds + qa_seconds + buffer_seconds`。`constraint_provenance` 必须分别包含 `audience`、`goal`、`duration`、`slide_count`、`template`、`starting_deck`，每项有 `value` 和 `locator`；无对应值时用 `null` 并给 `not_applicable` 或缺失状态，不静默略去。

## 2. 来源与证据

```json
{
  "source_id": "MAIN",
  "path": "/input/actual-paper.pdf",
  "text_path": "/app/work/paper/full_text.txt",
  "sha256": "64 位实际 SHA-256",
  "role": "main paper"
}
```

`path` 相对计划文件目录或写绝对路径。`text_path` 是本管线实际抽取的文本，不是预生成答案层；同目录的 `pages.json` 或 `extraction_report.json` 必须记录同一来源路径和 SHA-256，防止把其他材料的抽取文本错配给当前 PDF。Markdown/TXT/CSV/JSON 来源会直接核对引文；PDF 提供绑定后的 `text_path` 时也逐条核对，采用空白归一化，不擅自纠正科学内容。扫描页 OCR 或图像核对记录写入不确定性/审阅记录。

```json
{
  "evidence_id": "E-RESULT-1",
  "source_id": "MAIN",
  "locator": "PDF p. 7；印刷 p. 6；Results 2.1；Fig. 3b",
  "quote": "从实际文本逐字摘取、能够支持该证据的短句",
  "short_citation": "主论文 Fig. 3b",
  "strength": "direct",
  "key_numbers": [
    {"display": "12.4%", "value": 12.4, "unit": "%", "conditions": "相同样本与对照条件", "locator": "Fig. 3b"}
  ]
}
```

证据 `strength` 为 `direct/supported/inferred/speculative`。`locator`、`quote`、`short_citation` 均必填。没有关键数字时 `key_numbers` 为 `[]`。引文应短而完整，不需要把整页复制进计划。

## 3. 页面与主张

```json
{
  "slide_id": "S03",
  "action": "modify",
  "source_index": 3,
  "layout": "/ppt/slideLayouts/slideLayout2.xml",
  "title": "缓存策略比较",
  "title_claim_id": "C-TOPIC",
  "delivery": "main",
  "story_role": "result",
  "planned_seconds": 75,
  "take_home_claim_id": "C03",
  "claims": [
    {
      "claim_id": "C-TOPIC",
      "text": "缓存策略比较",
      "kind": "topic",
      "strength": "not_applicable",
      "scope": "中性主题，不含科学论断",
      "evidence_ids": []
    },
    {
      "claim_id": "C03",
      "text": "页面上实际显示、已核对的主张全文。",
      "kind": "observation",
      "strength": "direct",
      "scope": "样本、条件、指标与外推边界",
      "evidence_ids": ["E-RESULT-1"]
    }
  ],
  "body": [
    {"text": "页面上实际显示、已核对的主张全文。", "claim_id": "C03", "level": 0}
  ],
  "exhibits": [],
  "notes": {
    "script": "补充解释而非重复页面的完整口语讲稿。",
    "transition": "下一页为何接着出现。",
    "delivery_cue": "指图、停顿或比较顺序。",
    "pointing_seconds": 5,
    "rehearsed_seconds": 70
  },
  "uncertainties": []
}
```

- `slide_id`、`claim_id`、`evidence_id` 必须唯一且稳定，便于复核。
- `delivery` 只能是 `main` 或 `backup`。所有 main 页时间之和严格等于 `main_talk_seconds`。
- 非保留页至少一个 claim，并有 `take_home_claim_id`。科学 claim 除明确假设外必须绑定证据；行政页用 `kind=administrative`、`strength=not_applicable`。
- `body` 的每项必须使用对象形式，`text` 与其 `claim_id` 的 claim 文本完全一致。需要另一种可见表述时另建 claim，避免错绑。
- 每个非保留页都必须设置 `title_claim_id`，标题必须等于该 claim 文本。真正的中性标题使用 `kind=topic`、`strength=not_applicable`；含比较、因果、改善、差异或限制等断言的标题必须绑定科学证据，不能标成 topic。
- `rehearsed_seconds` 只有实测才填写，且不能超过 `planned_seconds`。省略时只使用启发式估时并给出必要警告，不能声称已经试讲。
- `layout` 优先使用 `probe.json` 中跨全部 master 枚举的精确 partname；重名布局名称会被拒绝。
- 文本框 `title_box`、`take_home_box`、`body_box`、`evidence_footer_box` 使用 `[x,y,w,h]` 英寸。页面同时有正文和 exhibit 时，`body_box` 必填。默认字号可被显式覆盖，但不能用缩小字体代替内容取舍。
- 可选 `body_shape_id`、`take_home_shape_id` 指定现有占位符；`evidence_footer=false` 只允许任务明确不要求当页短引文的特殊情况，并需在取舍记录说明。

### Exhibit

```json
{
  "path": "/app/work/exhibits/figure-3.png",
  "source_id": "MAIN",
  "evidence_ids": ["E-RESULT-1"],
  "locator": "PDF p. 7；Fig. 3b",
  "crop": [0.5, 0.0, 1.0, 1.0],
  "box": [6.5, 1.6, 6.0, 4.2],
  "caption": "主论文 Fig. 3b；保留原坐标与单位。",
  "caption_kind": "label",
  "caption_box": [6.5, 5.85, 6.0, 0.45],
  "fit": "contain",
  "transformation": "仅裁取右半部分；未改变数据",
  "editability": "可替换栅格图；文字为原生对象"
}
```

`crop` 四个数均在 0–1 时按源图宽高的左、上、右、下比例解释，否则按像素。默认 `contain` 保持宽高比；只有明确记录时才用其他方式。科学说明性 caption 应设 `caption_claim_id` 并与对应 claim 文本一致；中性来源标签用 `caption_kind=label`。exhibit 与其证据必须属于同一 `source_id`。

## 4. generate、adapt 与 scoped_edit

- `generate`：从实际模板创建页面。模板示例页可移除，master/layout/theme 保留。页面无需 `action/source_index`。
- `adapt`：从起始 deck 改编。`modify` 或 `keep` 必须有唯一 `source_index`；`new` 使用 `layout`。未引用页面视为删除。增删或重排只有在 `allow_structure_changes=true` 时执行。
- `scoped_edit`：按原序列出全部源页面；非目标页设 `action=keep`。禁止新增、删除和重排。修改用 `clear_shape_ids`、`shape_updates` 和 `body_shape_id` 精确定位。
- `shape_updates` 每项含 `shape_id`、`claim_id`、`text`，建议增加 `expected_text_sha256`。文本必须与绑定 claim 一致；指纹不符会拒绝修改。
- `clear_shape_ids` 只列获准清除的旧内容形状，不要用清空整个 deck 代替改编。固定装饰、母版对象和非目标内容不得列入。
- 保留页允许 `claims=[]`、`notes={}`，其导出备注从最终 PPTX 回读。管线计算保留页及其内部依赖闭包的规范化哈希；任何意外变化都会失败。该守卫不声称覆盖数字签名、动画或所有包级元数据。

## 5. 覆盖矩阵与问答

```json
{
  "component_id": "MAIN-FIG3",
  "source_id": "MAIN",
  "locator": "Fig. 3 全图及图注",
  "kind": "figure",
  "status": "used",
  "evidence_ids": ["E-RESULT-1"]
}
```

省略时改为 `status=omitted`，删除 `evidence_ids`，增加具体 `omission_reason`。已使用组件与证据必须同源。

```json
{
  "qa_id": "Q-CONTROL-1",
  "question": "对照是否使用相同的数据划分？",
  "category": "control",
  "answer": "依据实际材料给出的一致回答；若未知就明确未知。",
  "answerability": "partially_answerable",
  "evidence_ids": ["E-METHOD-2"],
  "destination_slide_id": "S04",
  "backup_slide_id": null
}
```

`answerability` 为 `answerable/partially_answerable/unanswerable_from_material`。前两者需要证据；不可答项必须说明材料缺口，不得补造答案。`destination_slide_id` 必须存在。

## 6. `visual_review.json`

Agent 必须查看最终联系表和每页全尺寸 PNG 后填写：

```json
{
  "reviewer": "agent with actual image inspection",
  "reviewed_at": "实际 ISO 时间",
  "pptx_sha256": "与最终 PPTX 一致",
  "pages": [
    {
      "page": 1,
      "png_sha256": "与实际 slide-01.png 一致",
      "status": "pass",
      "observation": "具体说明标题、正文、图像、字体、引用和边界；不能只写 pass。",
      "issues": []
    }
  ]
}
```

页数和页序必须完整。若页面修复，需要重新构建/渲染并更新全部哈希；仍有失败页就保持 `partial`。JSON 记录本身不是机器对“已看图”的证明，但缺少记录一定无法通过本管线审计。

## 7. `result.json` 状态

先运行 `init-result` 保存合同有效的早期 `partial`，再按原字段语义填入产物路径、来源、不确定性和变更记录。完成候选必须通过构建、真实渲染、逐页视觉记录与最终审计；部分结果应写明已经完成什么、缺什么、为何无法完成以及哪些文件仍可编辑复核。不要用 `success/complete` 掩盖错误，也不要填写平台尚未返回的分数或对照结论。
