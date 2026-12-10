# 最小调用示例（合成，非正式案例）

`minimal-plan.json` 只说明接口；`minimal-result.example.json` 只说明输出字段形状，二者均不是平台固定案例答案、真实运行日志或成绩。

## 输入

- `/input/case.json`：含 `case_id` 和原始 `output_contract`。
- `/input/task.md`：含实际受众、语言、时长、页数、生成/适配指令。
- `/input/paper.pdf`：实际论文；示例计划中故意使用不存在的 `synthetic-paper.pdf`，因此不能直接当作正式输入运行。
- `/input/template.pptx`：实际含母版与版式的模板。

## 调用顺序

```bash
SKILL=/skills/weekly-skill
python3 "$SKILL/scripts/slideflow.py" finalize \
  --case /input/case.json --output-dir /app/output --status partial
python3 "$SKILL/scripts/slideflow.py" probe \
  --input-dir /input --work-dir /app/work --output-dir /app/output --max-probe-seconds 90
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
# Agent 核对源页、QA、contact sheet 和异常页大图后，按 SKILL.md 格式写真实逐页 review-record。
python3 "$SKILL/scripts/slideflow.py" audit \
  --deck /app/output/presentation.pptx --plan /app/work/plan.json \
  --template /input/template.pptx --render-dir /app/output/preview \
  --out /app/output/qa_report.json --review-record /app/work/review-record.json
python3 "$SKILL/scripts/slideflow.py" finalize \
  --case /input/case.json --output-dir /app/output \
  --deck /app/output/presentation.pptx --audit /app/output/qa_report.json \
  --draft /app/work/result-draft.json --status complete
```

若 `--status complete` 但缺少真实 PDF/PNG、hash-bound review record，或存在未解决的结构、几何、渲染检查，`finalize` 会降为 `partial`。完整字段的形状不代替实际科学内容和联系表复核。

## 起始 deck 适配

把编译命令替换为以下形式，并在每页计划中填写真实的 `source_slide` 和经过审阅的 `migration` 规则：

```bash
python3 "$SKILL/scripts/deck_compiler.py" \
  --plan /app/work/plan.json --template /input/template.pptx \
  --start-deck /input/starting-deck.pptx --mode adapt_start_deck \
  --output /app/output/presentation.pptx --report /app/work/build.json
```

示意输出见 `minimal-result.example.json`；正式运行的 `result.json` 由实际 `output_contract` 决定，不能照抄示意字段值。
