# 最小调用示例（示例，非正式案例结果）

本目录是**示意示例**：展示一次完整的「材料 → 可编辑图稿 → 导出件」调用
流程与产出形状。正式测试案例、白板和测评结果由平台提供/生成，与本示例无关。
示例材料摘自开放获取论文 Hülskamp et al. 2021, BMC Cancer 21:571,
doi:10.1186/s12885-021-08301-w（CC BY 4.0），引文为原文逐字片段。

## 输入

`e7820-case.json`（示例 case 输入）：

```json
{
  "case_id": "example-e7820",
  "materials": ["e7820-material.txt"],
  "constraints": {"figure_format": "svg + png + pdf", "export_preset": "generic"},
  "output_contract": {
    "editable_source": "分层可编辑 SVG 主源与模型文件",
    "exported_artifacts": "300 dpi PNG 与矢量 PDF",
    "rendered_preview": "PNG 预览路径",
    "entity_relation_table": "实体关系表与证据",
    "verification_report": "回读核对报告",
    "sources": "材料清单与 sha256"
  }
}
```

`e7820-task.md`（示例任务说明）：

```markdown
根据 e7820-material.txt 绘制 E7820 作用机制的实体关系示意图：
- 实体、关系、方向逐项可追溯到材料；
- 包含关系画成嵌套组框；方向未明的如实画未明；
- 交付可编辑 SVG 主源 + 300dpi PNG + PDF；
- result.json 覆盖全部 output_contract 字段。
```

## 调用序列（评测 Agent 执行同一序列）

```bash
# Step 1 保底 result.json（先落盘，之后只增强不删除）
python /skills/weekly-skill/scripts/init_result.py \
  --case /input/case.json --work /app/work --output /app/output

# Step 2 解析材料（引文从这里逐字复制）
python /skills/weekly-skill/scripts/parse_sources.py \
  --input e7820-material.txt --out /app/work/materials_index.json

# Step 3 Agent 亲自抽取实体关系表 + 科学判读（本示例的成品见
# e7820-model.json；每条 relation 带逐字引文与 review 字段）

# Step 4 画前校验（exit 0 才继续）
python /skills/weekly-skill/scripts/model_check.py /app/work/model.json

# Step 5 渲染分层 SVG
python /skills/weekly-skill/scripts/make_schematic.py /app/work/model.json \
  -o /app/work/figure.svg --report /app/work/layout.json

# Step 6 回读核对 + 导出
python /skills/weekly-skill/scripts/verify_svg.py /app/work/model.json \
  /app/work/figure.svg --out /app/work/verify.json
python /skills/weekly-skill/scripts/export_svg.py /app/work/figure.svg \
  -o /app/output --pdf --dpi 300 --model /app/work/model.json

# Step 7 自动装配（从真实产物生成 result.json，不手写）+
# 契约输出校验（exit 0 才算通过）
python /skills/weekly-skill/scripts/assemble_result.py \
  --case /input/case.json --work /app/work --output /app/output
python /skills/weekly-skill/scripts/check_result.py \
  --result /app/output/result.json --case /input/case.json
```

## 示意输出

- `/app/output/figure.svg`：分层 SVG 主源，每个 `node-*`/`edge-*`/`group-*`
  组带 `data-evidence-quote/-locator/-source`；箭头几何自描述
  （data-arrow-tip/-vec）。
- `/app/output/figure_300dpi.png`：真实渲染预览（导出后端与检查结果进
  export_report.json）。
- `/app/output/figure.pdf`：矢量或光栅 PDF（后端逐级记录）。
- `/app/output/model.json`：可继续编辑的模型主源（改数据 = 改模型重跑
  渲染-核对链）。
- `/app/output/result.json`：镜像 output_contract 全部字段 +
  case_id/status/sources/uncertainty/change_records。
- `/app/work/verify.json`：回读核对明细（pass/fail/warn 逐项）。

本示例的示意模型见 `e7820-model.json`（含实体表、关系表、组与证据），
可本地跑通全链：

```bash
python scripts/make_schematic.py examples/e7820-model.json \
  -o /tmp/example-figure.svg --report /tmp/example-layout.json \
  --skill-root .
python scripts/verify_svg.py examples/e7820-model.json \
  /tmp/example-figure.svg --out /tmp/example-verify.json --skill-root .
python scripts/export_svg.py /tmp/example-figure.svg -o /tmp/example-out \
  --pdf --model examples/e7820-model.json --skill-root .
```

注：示例引文只修了 PDF 双栏排版的断行，未改任何词。
