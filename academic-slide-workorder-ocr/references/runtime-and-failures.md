# 运行时契约、调用参数与异常处理

## 1. 环境与目录

平台把本 Skill 安装为 `/skills/weekly-skill`。评测输入以 `/input/case.json`、`/input/task.md`、`/input/material.json`、`/input/artifacts/slide-workorder.json`（编辑案例的逐页改版工单）和 `environment/resources.yaml` 声明的实际材料为准。工作文件在 `/app/work`，最终可编辑文件、真实 PDF/PNG、证据映射、检查记录和 `result.json` 在 `/app/output`。Skill 目录只读使用，不在其中写缓存或结果。

依赖与用途：

- Python 3：脚本运行；标准库负责 JSON、ZIP、哈希、进程和大部分 XML。
- `python-pptx >= 1.0, < 2`：真实 layout、占位符、备注、图片、表格、图表与对象关系；缺少时停止 PPTX 编译并保留结构化部分结果。
- LibreOffice/soffice：实际 PPTX→PDF；Poppler `pdftotext`、`pdftoppm`、`pdfinfo`、`pdffonts`：PDF 文本、PNG、页数和字体检查。
- Pillow：`contain` 图片计算、空白页候选与联系表；PyMuPDF：源 PDF 页渲染和精确裁切的可选后端。
- fontconfig `fc-list`：字体可用性；`jsonschema`：完整 Schema 校验。缺少可选组件时对应检查标为 skipped/unavailable，不写 pass。

不要在评测时静默联网安装依赖。先读实际 `resources.yaml` 和 `inventory.json`；若必需软件缺失，记录真实错误并使用平台声明的同类工具。若没有任何真实 Office 渲染器，保留 PPTX、证据和失败状态。

## 2. 900 秒内的增量交付

1. **0–60 秒：冻结约束并盘点**。运行 `probe`、`inspect-pptx`；读取 case/task/output_contract，识别生成或适配模式、模板和起始 deck。尽早写 honest partial `result.json`。
2. **60–240 秒：证据提取**。全文文本提取，渲染必要源页，核对主要图表标题、方法与限制。保存真实图 crop 与 sidecar。
3. **180–360 秒：整册计划**。一次写全 plan.json，先保主线和证据完整，再润色。validate 失败只修改具体失配项。
4. **300–600 秒：编译与首个真实渲染**。保存可编辑 PPTX、PDF/PNG、build/QA 和 evidence_map，先获得完整可用的 checkpoint。
5. **余量：一轮定向修复**。优先科学错误、错误图号、溢出/缺字、图片缺失、备注丢失和页数/契约问题。每次修改从 plan 重新构建，渲染后复核；不要在余量不足时添加新功能。

64 次模型请求不是逐页排版配额。用脚本完成机械检查，把模型请求留给全文理解、整册叙事、证据裁决和实际视觉复核。平台负责正式基础 Agent 对照；本 Skill 不生成白板或自述对照分数。

## 3. 编译、审计和最终化接口

完整命令见 `examples/INVOCATION.md`。关键参数：

- `probe --input-dir --work-dir --output-dir`：只枚举实际输入（含 material.json 与 artifacts/slide-workorder.json 的角色、哈希和工单操作）、依赖、字体、PPTX 结构和 PDF 文本，不写论文结论。
- `render-pdf --pdf --pages 1,3-5 --dpi 150 --out-dir DIR`：一页起始编号，生成真实源页 PNG。
- `crop-pdf --pdf --page N --bbox x0,y0,x1,y1 --units normalized|points --dpi 220 --output FIG.png`：输出 crop 和来源 sidecar；裁切本身不代表图号已验证。
- `validate-plan --plan --inventory --input-dir [--slide-count N] [--strict-editorial]`：返回码 0 表示无死错误，2 表示契约、证据或数值检查失败；warnings 仍需人工裁决。
- `deck_compiler.py --plan --template [--start-deck] --mode ... --output --report`：atomic save + reopen；文本在字号下限仍放不下则非零退出，避免不可读硬塞。
- `edit --deck --ops --output --report [--backup-dir]`：expected 原文守卫的局部编辑；未命中或歧义时源 deck 不改，保存后校验未触及 `ppt/slides/*` 部件逐字节不变；ops 形状为 `{"operations":[{"op":"replace_text"|"set_notes"|"delete_slide"|"reorder"|"replace_picture",...}]}`，页号按原 deck 解释。
- `translate-workorder --workorder --output --report [--strict]`：把 slide-workorder.json 机械翻译成守卫 ops；容忍常见字段名，无法识别或缺字段的列入 blocked 并写明原因；`--strict` 时有 blocked 即 rc=2。Agent 须复核翻译与工单原文一致后执行 edit。
- `export-notes --deck --output --report [--require-notes]`：从最终 deck 导出逐页讲稿 Markdown，报告绑定 deck SHA-256；`--require-notes` 时任一页无备注即 rc=2。
- `ocr-pdf --pdf --pages --out-dir [--dpi N] [--lang LANG] [--force]`：逐页报告 `text_layer_present`/`ocr_ok`/`ocr_unavailable`/`ocr_failed`；无 OCR 引擎时如实标 unavailable，不伪造文本。
- `audit --deck --plan --template --render-dir --out [--renderer PATH] [--min-font-pt N]`：对最终 PPTX 做结构/几何检查、真实 PDF/PNG 输出和 evidence_map。
- `finalize --case --output-dir --deck --audit [--draft result-draft.json] --status complete|partial|failed`：保留原始 `output_contract` 字段与 `case_id`，无法映射的必需字段标为 unresolved 并降为 partial，不编造语义；同时产出 `timing-plan.json`（来自 evidence_map 的逐页时长）并追加一条 `change-records.jsonl` 修改记录。

优先把结果草稿写成案例契约要求的精确字段和类型。`finalize` 只补常见字段（artifacts、PPTX、PDF、previews、evidence、sources、checks、changes、uncertainty 等），复杂嵌套契约必须由 Agent 按实际 schema 填写。所有产物路径优先相对 `/app/output`，保留 SHA-256 和媒体类型。

## 4. 异常分类与恢复

- **case/task 缺失或要求冲突**：不猜案例；列出缺失字段/冲突条款，保留 inventory 和 failed/partial result。
- **material.json / slide-workorder.json 缺失或无法解析**：不推测材料路径或编辑意图；把缺失写入 inventory 与 exceptions，按 case/task 声明的材料继续，工单无法解析时保留部分结果。
- **工单操作无 expected 原文或命中失败**：按页检查实际文本与备注，不得放宽守卫绕过失败；无法安全实现的工单要求（如改原生图表数据）记录 blocked exception 并保留上一 checkpoint。
- **PDF 加密、损坏、无文本层**：记录提取返回码；用 `ocr-pdf` 逐页判定 text_layer_present/ocr_unavailable，有引擎时 OCR 并对照源页图像核对数值。OCR 不可靠的数值不写进确定性结论。
- **模板无 master/layout、文件损坏**：停止继承编译，不能把默认空白 deck 冒充指定模板。
- **指定 layout/placeholder 缺失**：优先同 master 替代；普通对象 fallback 必须披露；若任务禁止替代，该页失败。
- **文本溢出**：按内容压缩、reflow、layout 替代、有限字号阶梯处理；仍失败则保留 checkpoint，报告页号与字数，不截断。
- **字体缺失**：使用已安装且版式相容的回退并记录；重点检查中英文、符号、上下标和公式。不可读时 partial。
- **图片源失效**：不生成替代科研图；保留图号/来源占位和缺失说明，或按任务允许略去该图并修改页面主张。
- **迁移图表/媒体失败**：保留上一可用 deck，检查具体 rId、partname 和 source_shape；不能把不可编辑截图称为原生图表迁移成功。
- **LibreOffice 失败**：读取真实 stderr，使用独立用户 profile 重试一次；仍失败则保留 PPTX，PDF/PNG 状态 failed，不伪造。
- **result 契约不合法**：runtime 二进制成果仍保留；修复 draft 的字段类型并再次 finalize。未解析字段、科学未核验与运行失败分开写。
- **重复运行**：输入、计划和工具版本应被记录；新报告必须对应最终 deck 哈希。若新检查更差，恢复 `/app/work/checkpoints` 中上一可用版本并说明回退。

## 5. 自查边界

`selftest.py` 使用临时目录生成明确标注的合成材料，可检查真实模板继承、证据锁、图片比例、备注、原生对象迁移、受保护编辑（成功与守卫失败两条路径）、公开七字段 result 契约和渲染链路。合成测试通过不证明正式固定案例的科学质量、相对基础 Agent 的增益或比赛分数。正式案例、白板与评测结果只能来自平台。
