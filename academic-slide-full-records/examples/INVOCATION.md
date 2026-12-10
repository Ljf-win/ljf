# 最小调用示例（合成，非正式案例）

`minimal-plan.json` 只说明接口；`minimal-result.example.json` 只说明输出字段形状，二者均不是平台固定案例答案、真实运行日志或成绩。

## 输入

- `/input/case.json`：含 `case_id` 和原始 `output_contract`。
- `/input/task.md`：含实际受众、语言、时长、页数、生成/适配指令。
- `/input/paper.pdf`：实际论文；示例计划中故意使用不存在的 `synthetic-paper.pdf`，因此不能直接当作正式输入运行。
- `/input/template.pptx`：实际含母版与版式的模板。
- `/input/material.json`：材料清单（正式案例提供）；`/input/artifacts/slide-workorder.json`：编辑案例的逐页改版工单（正式案例提供）。

## 调用顺序

```bash
SKILL=/skills/weekly-skill
python3 "$SKILL/scripts/slideflow.py" probe \
  --input-dir /input --work-dir /app/work --output-dir /app/output
python3 "$SKILL/scripts/slideflow.py" inspect-pptx \
  --pptx /input/template.pptx --out /app/work/template.json
# Agent 阅读真实材料后，把 /app/work/plan.json 写成与示例同样结构的页面计划。
python3 "$SKILL/scripts/slideflow.py" validate-plan \
  --plan /app/work/plan.json --inventory /app/work/inventory.json \
  --input-dir /input --strict-editorial --out /app/work/plan-validation.json
python3 "$SKILL/scripts/deck_compiler.py" \
  --plan /app/work/plan.json --template /input/template.pptx \
  --mode from_template --output /app/output/presentation.pptx \
  --report /app/work/build.json
python3 "$SKILL/scripts/slideflow.py" audit \
  --deck /app/output/presentation.pptx --plan /app/work/plan.json \
  --template /input/template.pptx --render-dir /app/output/preview \
  --out /app/output/qa_report.json
python3 "$SKILL/scripts/slideflow.py" finalize \
  --case /input/case.json --output-dir /app/output \
  --deck /app/output/presentation.pptx --audit /app/output/qa_report.json \
  --draft /app/work/result-draft.json --status complete
```

若 `--status complete` 但缺少真实 PDF/PNG，或结构、几何、渲染检查失败，`finalize` 会降为 `partial`。这并不代替 Agent 对科学内容和联系表的实际目视复核。

## 编辑案例（slide-workorder）

工单 operations 翻译成带 expected 原文守卫的编辑，源 deck 未命中或歧义时不会被改动：

```bash
python3 "$SKILL/scripts/slideflow.py" edit \
  --deck /app/output/presentation.pptx --ops /app/work/edit-ops.json \
  --output /app/output/presentation-edited.pptx --report /app/work/edit-report.json \
  --backup-dir /app/work/checkpoints
python3 "$SKILL/scripts/slideflow.py" audit \
  --deck /app/output/presentation-edited.pptx --plan /app/work/plan.json \
  --template /input/template.pptx --render-dir /app/output/preview \
  --out /app/output/qa_report.json
```

`edit-ops.json` 形如 `{"operations":[{"op":"replace_text","slide":2,"expected":"原文片段","replacement":"新文本"},{"op":"set_notes","slide":2,"mode":"append","text":"新增讲稿"},{"op":"delete_slide","slide":5,"expected_title":"待删除页标题片段"},{"op":"reorder","slide":6,"position":3,"expected_title":"待移动页标题片段"},{"op":"replace_picture","slide":4,"shape_name":"Picture 1","image":"/app/work/assets/new-figure.png"}]}`。`delete_slide` 不能删除最后一页；`replace_picture` 的新图纵横比与现有图片框偏差不得超过 2%，且文件后缀必须与现有媒体部件一致；所有页号按编辑前的原 deck 解释。编辑后必须重新审计并把最终 deck 与对应 QA/预览一起 finalize，`finalize` 会自动产出 `timing-plan.json` 并追加 `change-records.jsonl`。

## 起始 deck 适配

把编译命令替换为以下形式，并在每页计划中填写真实的 `source_slide` 和经过审阅的 `migration` 规则：

```bash
python3 "$SKILL/scripts/deck_compiler.py" \
  --plan /app/work/plan.json --template /input/template.pptx \
  --start-deck /input/starting-deck.pptx --mode adapt_start_deck \
  --output /app/output/presentation.pptx --report /app/work/build.json
```

示意输出见 `minimal-result.example.json`；正式运行的 `result.json` 由实际 `output_contract` 决定，不能照抄示意字段值。
