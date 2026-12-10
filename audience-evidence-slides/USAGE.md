# 使用与维护说明

`audience-evidence-slides` 将已有论文、研究材料或起始 PPT 组织为受听众、时长、页数和模板约束的可编辑学术汇报。Agent 负责阅读原文、判断证据强度和形成叙事；`scripts/deck_pipeline.py` 负责确定性校验、PPTX 构建、真实导出和交付链审计。

## 1. 适用条件与不适用情况

适用于论文汇报、组会进展、开题/学位答辩、项目评审、跨学科方法介绍，以及要求保留原母版或对起始 deck 做限定修改的任务。输入必须已有可读的科研内容；生成模式需要实际 `.pptx` 模板，改编模式需要实际起始 `.pptx`。

本 Skill 不代替论文精读、学术写作成稿或从原始数据生产科研图，不处理无学术汇报需求的通用摘要，也不把低分辨率截图、示意图或概念图冒充实测结果。没有足够材料支持结论时，交付限制说明或 `partial`，不补造数据、引文、软件状态、测试结果或分数。

## 2. 依赖与版本

运行所需：

- Python 3.10+；`python-pptx` 1.0.2；PyMuPDF 1.24+（`<2`）；Pillow；NumPy。
- LibreOffice/`soffice`：从最终 PPTX 导出真实 PDF。
- 实际模板/起始 deck 所用字体，或可接受且已记录的字体替代。
- 可选：Poppler (`pdftotext`, `pdftoppm`, `pdfinfo`, `pdffonts`)、`fc-list`、OCR 工具。PyMuPDF 不可用时，PDF 文本抽取可回退到 `pdftotext`；缺少 PyMuPDF 时不能完成本管线的 PNG 渲染审计。

独立安装 Python 依赖的方式：

```bash
python3 -m pip install python-pptx==1.0.2 "PyMuPDF>=1.24,<2" pillow numpy
```

评测运行时不要求联网安装，也不应把 `pip install` 当作隐式前置步骤。先读取 `environment/resources.yaml`，再用 `probe` 确认实际模块、渲染器和字体。官方资源清单与实际环境是评测环境的依据。

开发环境实测版本为 Python 3.12、python-pptx 1.0.2、PyMuPDF 1.28.2、Pillow 12.2.0、LibreOffice 24.2.7.2；这不是对评测机版本的声明。私有 `python-pptx` OOXML 接口已在 1.0.2 上测试，其他版本需重新运行自测。

## 3. 输入与输出

标准评测输入：

- `/input/case.json`：读取 `case_id`、`output_contract` 及案例约束。
- `/input/task.md`：完整读取，确认听众、目标、时长、页数、模板、起始 deck、来源与不确定性规则。
- `/input/**`：实际 PDF、补充材料、图像、数据、模板和起始 deck；以 `environment/resources.yaml` 为资源入口。

工作文件写入 `/app/work`，交付文件写入 `/app/output`。计划中的 `sources[].path` 指向真实材料并记录 SHA-256；PDF 建议增加 `sources[].text_path`，指向本管线实际抽取的 `full_text.txt`。

核心交付：

| 文件 | 内容 |
| --- | --- |
| `result.json` | 原 `output_contract` 全部字段与 `case_id`，以及真实状态、来源、不确定性和变更记录 |
| `presentation.pptx` | 原生文本/形状、母版布局、图表引用和嵌入讲稿的可编辑演示文件 |
| `presentation.pdf`、`preview/slide-*.png`、`preview/contact-sheet.png` | 从最终 PPTX 实际导出的预览 |
| `evidence_map.json`、`evidence_map.final.json` | 计划映射及从最终 PPTX 回读的逐页主张—证据映射 |
| `speaker_notes.md` | 与 PPTX 嵌入备注一致的讲稿；保留页只回读原备注，不补写 |
| `qa.json` | 来源可定位的追问、回答口径、可答性和目标页 |
| `source_inventory.json` | 来源哈希、章节/图/表的使用或省略记录 |
| `narrative_decisions.json` | 约束来源、候选叙事、选择理由和取舍记录 |
| `deck_plan.resolved.json` | 实际用于构建的计划 |
| `build_report.json`、`render_report.json`、`audit_report.json` | 构建、渲染、审计状态及哈希链 |
| `visual_review.json` | Agent 查看最终每页 PNG 后填写的页级观察；脚本不代替人眼/视觉工具判断 |
| `changes.jsonl` | 实际构建、导出、审计事件；叙述性决策另存入 `narrative_decisions.json` |

`result.json` 中的字段名称和类型以原合同为准。上表是伴随产物，不能替换、重命名或省略原合同要求的文件。材料缺失、无法判断和运行失败必须分别表示，不能统称为成功。

## 4. 完整调用

将 `SKILL_DIR` 设为当前 Skill 的解包目录；官方评测通常为 `/skills/weekly-skill`。

```bash
export SKILL_DIR=/skills/weekly-skill
python3 "$SKILL_DIR/scripts/deck_pipeline.py" probe \
  --input /input --work /app/work --output /app/output
python3 "$SKILL_DIR/scripts/deck_pipeline.py" init-result \
  --case /input/case.json --output /app/output/result.json
```

对每个 PDF 实际抽取文本；需要核对图、公式或扫描页时增加 `--images`：

```bash
python3 "$SKILL_DIR/scripts/deck_pipeline.py" extract-pdf \
  --pdf /input/ACTUAL_PAPER.pdf --out /app/work/paper --images
```

依据原文和 `/app/work/probe.json` 编写 `/app/work/deck_plan.json`。字段见 `references/plan-schema.md`，方法见 `references/method.md`。`build` 会自动先校验计划，`validate-plan` 只在需要单独校验报告时使用：

```bash
python3 "$SKILL_DIR/scripts/deck_pipeline.py" build \
  --plan /app/work/deck_plan.json --work /app/work --output /app/output
python3 "$SKILL_DIR/scripts/deck_pipeline.py" render \
  --pptx /app/output/presentation.pptx --work /app/work/render \
  --output /app/output --timeout 150
```

可用 `--template` 或 `--starting-deck` 覆盖计划中的路径；覆盖会进入 resolved-plan 哈希，构建与审计必须使用同一覆盖值。查看联系表和每页全尺寸 PNG 后，按 `references/plan-schema.md` 的格式写 `visual_review.json`，最后执行：

```bash
python3 "$SKILL_DIR/scripts/deck_pipeline.py" audit \
  --case /input/case.json --plan /app/work/deck_plan.json --output /app/output
python3 "$SKILL_DIR/scripts/deck_pipeline.py" finalize-result \
  --case /input/case.json --output /app/output --status complete_candidate
```

`finalize-result` 依据实际审计报告、PPTX、PDF 与视觉记录的哈希决定状态；`complete_candidate` 在门禁不全时自动降为 `partial`。`audit` 返回 0 仅表示技术链通过，不证明科学内容正确，也不证明 Agent 真的看过图片。科学核验与视觉观察必须写在相应记录中。任何内容或布局修改都要重新 build → render → visual review → audit；旧哈希会使审计失败。

## 5. 最小合成示例

`examples/minimal/source.md` 和 `plan.json` 是接口最小示例；`examples/journal-club/` 是质量锚点示例（8 页组会计划，含叙事候选、覆盖矩阵与问答，已通过 `validate-plan`）。两者都是完全合成的材料，不是正式案例、研究发现或参考答案。计划中的模板路径是占位符，调用时必须用实际模板覆盖：

```bash
python3 "$SKILL_DIR/scripts/deck_pipeline.py" build \
  --plan "$SKILL_DIR/examples/minimal/plan.json" \
  --template /path/to/actual-template.pptx \
  --work /tmp/minimal-work --output /tmp/minimal-output
```

示意结果结构（仅为示例，不是本次运行输出）：

```json
{
  "case_id": "SYNTHETIC-MINIMAL-NOT-A-BENCHMARK-CASE",
  "status": "partial",
  "editable_presentation": "presentation.pptx",
  "rendered_pdf": "presentation.pdf",
  "sources": ["SYN"],
  "uncertainty": ["合成示例；未进行视觉审阅前保持 partial。"],
  "change_records": ["build_editable_deck", "real_render"]
}
```

该示例用于说明输入、调用和输出接口；不得将其数字或文本当作科研事实。

## 6. 自测与故障验证

```bash
python3 "$SKILL_DIR/scripts/deck_pipeline.py" self-test --out /tmp/deck-skill-test
python3 "$SKILL_DIR/scripts/deck_pipeline.py" self-test --out /tmp/deck-skill-render-test --render
```

基础自测覆盖模板生成、scoped edit、未知证据拒绝、正文—主张错绑拒绝、保留页依赖闭包和保留页备注回读。`--render` 另外执行真实 LibreOffice 导出，确认缺少视觉审阅会被拒绝，并通过故意损坏合成测试 PDF 验证过期/损坏产物检测。测试输出均标记为合成，不包含视觉质量或正式评测成绩声明。

缺少渲染器的失败路径可在 disposable 输出目录中验证：

```bash
DECK_SOFFICE=none python3 "$SKILL_DIR/scripts/deck_pipeline.py" render \
  --pptx /tmp/deck-skill-test/output/presentation.pptx \
  --work /tmp/no-renderer-work --output /tmp/no-renderer-output
# 预期：非零退出，render_report.json 明确说明未生成 PDF/PNG。
```

## 7. 维护、复用与边界

- 维护者：`Ljf-win`；当前文档对应 Skill 版本 `1.2.0`（2026-12-10），变更见 `CHANGELOG.md`，设计动机与边界见 `references/design-and-innovation.md`。
- 科学叙事、证据模型和计划 Schema 可独立复用；实际论文、模板和案例不随 Skill 内置。
- 可按实际听众扩展叙事候选，但必须保留来源定位、结论边界和固定页数/时长约束。
- 对 OLE、SmartArt、动画、数字签名、嵌入工作簿的编辑保真不作无损保证；保留页通过依赖闭包守卫，修改这些对象时需用实际 Office 环境追加验证。
- 公开仓库的提交历史用于记录真实开发变化；正式对照、固定案例表现和成绩只以平台评测为准。
