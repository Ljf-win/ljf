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
  --template /input/template.pptx --build-report /app/work/build.json \
  --render-dir /app/output/preview \
  --out /app/output/qa_report.json
# Agent 核对源页、QA、contact sheet 和异常页大图后，按 SKILL.md 格式写真实逐页 review-record。
python3 "$SKILL/scripts/slideflow.py" audit \
  --deck /app/output/presentation.pptx --plan /app/work/plan.json \
  --template /input/template.pptx --build-report /app/work/build.json \
  --render-dir /app/output/preview \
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

## 后端与隔离回归（仅合成夹具）

`deck_compiler.py` 的默认 `--backend auto` 优先使用 `python-pptx`；缺少时使用 `scripts/oxml_deck.py`。`--backend python-pptx` 或 `--backend stdlib` 用于明确要求一个后端；如果所选后端不可用或不支持必要对象，不谎报完成。完整调用仍使用上述 CLI，运行报告写明实际后端。

标准库后端遵守真实模板/版式继承、原生表格、PNG/JPEG 图片、可见图注、讲稿备注、现有源图表/图片/工作簿迁移；不创建新的原生 chart，不支持有裁切的 `fit=fill`。审计同样无需 `python-pptx`。联系表从实际 PDF 再栅格化而来，Pillow 缺失不妨碍独立查看每页真实 PNG。

依赖完整的开发环境可用下列命令准备并保留合成夹具；请把目录改成尚不存在的新目录。夹具不会进入 `/input` 或 Skill，也不读取组织方固定案例。

```bash
SKILL=/skills/weekly-skill
python3 "$SKILL/scripts/selftest.py" --prepare-fixtures --fixtures-dir PREPARED
python3 -S -I "$SKILL/scripts/stdlib_selftest.py" \
  --input-dir PREPARED/input --work-dir PREPARED/work \
  --output-dir PREPARED/stdlib-output --report PREPARED/stdlib-report.json
```

未提供 `--review-record` 时最终状态应为 partial。只有实际查看四页源文、最终 PDF/PNG 和用户自己写的审核记录后，才附加 `--review-record PREPARED/review.json` 请求 complete；脚本不会把未观察的科学或视觉结果自行标记 reviewed。开发自测可用 `--artifacts` 把该次真实合成产物保存在 Skill 之外；禁止将这些合成产物或测试报告作为正式案例输出。
