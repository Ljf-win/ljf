# 运行时契约、调用参数与异常处理

## 1. 环境与目录

平台把本 Skill 安装为 `/skills/weekly-skill`。评测输入以 `/input/case.json`、`/input/task.md` 和 `environment/resources.yaml` 声明的实际材料为准。工作文件在 `/app/work`，最终可编辑文件、真实 PDF/PNG、证据映射、检查记录和 `result.json` 在 `/app/output`。Skill 目录只读使用，不在其中写缓存或结果。

依赖与用途：

- Python 3：脚本运行；标准库负责 JSON、ZIP、哈希、进程和大部分 XML。
- `python-pptx >= 1.0, < 2`：优先后端的 layout、占位符、备注、图片、表格和新原生图表；缺失或不可导入时自动使用标准库 OOXML 后端，不把缺依赖当作停止构建唯一 deck 的理由。备用后端保留实际模板与已有原生部件，支持 PNG/JPEG、contain 排版、原生表格和 notes，但不创建新的原生 chart，也不承诺应用级修复。
- LibreOffice/soffice：实际 PPTX→PDF；Poppler `pdftotext`、`pdftoppm`、`pdfinfo`、`pdffonts`：PDF 文本、PNG、页数和字体检查。
- Pillow：可选的普通 `contain` 图片计算、空白页候选与联系表。没有 Pillow 时，标准库编译器读取 PNG/JPEG 尺寸；审计用真实 PDF 的 Poppler 缩略图生成联系表。若渲染与联系表仍不可用，记录具体失败，不把计划文字画成预览。
- PyMuPDF：源 PDF 页渲染和精确裁切的可选后端；Poppler 独立承担 PDF 文本、页图和缩略图时按其真实命令记录。
- fontconfig `fc-list`：字体可用性；`jsonschema`：完整 Schema 校验。缺少可选组件时对应检查标为 skipped/unavailable，不写 pass；没有用实际可用工具核验的契约类型或字段不能宣称已经通过完整 Schema 复核。

不要在评测时静默联网安装依赖。先读实际 `resources.yaml` 和 `inventory.json`；若必需软件缺失，记录真实错误并使用平台声明的同类工具。若没有任何真实 Office 渲染器，保留 PPTX、证据和失败状态。

## 2. 900 秒内的增量交付

1. **0–60 秒：冻结约束并盘点**。先运行 `finalize --status partial`，再运行带 `--max-probe-seconds` 总预算的 `probe` 与 `inspect-pptx`；读取 case/task/output_contract，识别生成或适配模式、模板和起始 deck。probe 对多个 PDF 使用剩余预算，文件文本按修改时间/大小缓存，不让慢源重复消耗整段提取时间。
2. **60–240 秒：证据提取**。全文文本提取，渲染必要源页，核对主要图表标题、方法与限制。保存真实图 crop 与 sidecar。
3. **180–360 秒：整册计划**。一次写全 plan.json，先保主线和证据完整，再润色。validate 失败只修改具体失配项。
4. **300–600 秒：编译与首个真实渲染**。保存可编辑 PPTX、PDF/PNG、build/QA 和 evidence_map，先获得完整可用的 checkpoint。
5. **余量：一轮定向修复**。优先科学错误、错误图号、溢出/缺字、图片缺失、备注丢失和页数/契约问题。每次修改从 plan 重新构建，渲染后复核；不要在余量不足时添加新功能。

64 次模型请求不是逐页排版配额。用脚本完成机械检查，把模型请求留给全文理解、整册叙事、证据裁决和实际视觉复核。平台负责正式基础 Agent 对照；本 Skill 不生成白板或自述对照分数。

## 3. 编译、审计和最终化接口

完整命令见 `examples/INVOCATION.md`。关键参数：

- `probe --input-dir --work-dir --output-dir [--max-probe-seconds 120]`：只枚举实际输入、依赖、字体、PPTX 结构和 PDF 文本，不写论文结论；运行前已写 partial。
- `render-pdf --pdf --pages 1,3-5 --dpi 150 --out-dir DIR`：一页起始编号，生成真实源页 PNG。
- `crop-pdf --pdf --page N --bbox x0,y0,x1,y1 --units normalized|points --dpi 220 --output FIG.png`：输出 crop 和来源 sidecar；裁切本身不代表图号已验证。
- `validate-plan --plan --inventory --input-dir [--slide-count N] [--strict-editorial]`：返回码 0 表示无死错误，2 表示契约、证据或数值检查失败；warnings 仍需人工裁决。
- `deck_compiler.py --plan --template [--start-deck] --mode ... --output --report [--backend auto|python-pptx|stdlib]`：auto 优先使用原后端，缺失依赖时使用标准库 OOXML；atomic save + reopen，记录实际 backend、plan/PPTX 哈希。文本在字号下限仍放不下则非零退出，避免不可读硬塞。新建原生 chart、`fit=fill`、非 PNG/JPEG 输入或其他未支持对象必须显式报告，不能以位图或文本字段冒充已支持。
- `audit --deck --plan --template --build-report --render-dir --out [--renderer PATH] [--min-font-pt N] [--max-render-seconds 420] [--review-record FILE]`：对最终 PPTX 做结构/几何检查、真实 PDF/PNG 输出和包含完整表/图数据的 evidence_map，并写出 `coverage_evidence` 六要素覆盖记录（主线、页结构、图表引用、讲解逻辑、模板约束、导出渲染的确定性存在事实；存在不等于科学正确）。无 `python-pptx` 时直接读取 OOXML，无 Pillow 时联系表也来自真实 PDF。`--build-report` 把编译器的保存后原生对象与迁移记录绑定到当前 plan/PPTX 哈希，适配任务必传；不匹配时不能请求 complete。转换与 PNG 共用总时限；转换失败仅在新 profile 重试一次。review record 必须与 deck SHA-256 一致。
- `finalize --case --output-dir --deck --audit [--draft result-draft.json] --status complete|partial|failed`：保留原始 `output_contract` 字段与 `case_id`，无法映射的必需字段标为 unresolved 并降为 partial，不编造语义。complete 还要求逐页科学/视觉 review record，以及相同 deck 的 PDF/PNG 数量和哈希一致；不从旧目录搜索替代预览。

优先把结果草稿写成案例契约要求的精确字段和类型。`finalize` 只补常见字段（artifacts、PPTX、PDF、previews、evidence、sources、checks、changes、uncertainty 等），复杂嵌套契约必须由 Agent 按实际 schema 填写。公开七字段契约 `case_id/status/editable_source/export_artifact/content_map/compliance_checks/exceptions` 有专用默认映射：产物字段使用实际 PPTX/PDF 相对路径，`content_map` 来自真实 `evidence_map.json` 的页面记录，`compliance_checks` 来自 QA，完整且无阻塞异常时 `exceptions=[]`。其他真实草稿字段优先，`case_id` 和实际 `status` 始终由最终化检查决定，禁止以草稿中的 complete 或空 uncertainty 掩盖失败。所有产物路径优先相对 `/app/output`，保留 SHA-256 和媒体类型；未知必填 number/boolean/array 保持 unresolved，不补 `0/false/[]`。

## 4. 异常分类与恢复

- **case/task 缺失或要求冲突**：不猜案例；列出缺失字段/冲突条款，保留 inventory 和 failed/partial result。
- **PDF 加密、损坏、无文本层**：记录提取返回码；使用实际可用的 OCR/渲染工具。OCR 不可靠的数值不写进确定性结论。
- **模板无 master/layout、文件损坏**：停止继承编译，不能把默认空白 deck 冒充指定模板。
- **指定 layout/placeholder 缺失**：优先同 master 替代；普通对象 fallback 必须披露；若任务禁止替代，该页失败。
- **文本溢出**：按内容压缩、reflow、layout 替代、有限字号阶梯处理；仍失败则保留 checkpoint，报告页号与字数，不截断。
- **字体缺失**：使用已安装且版式相容的回退并记录；重点检查中英文、符号、上下标和公式。不可读时 partial。
- **图片源失效**：不生成替代科研图；保留图号/来源占位和缺失说明，或按任务允许略去该图并修改页面主张。
- **迁移图表/媒体失败**：保留上一可用 deck，检查具体 rId、partname 和 source_shape；跨包关系图必须克隆到唯一 partname，并验证无重复 ZIP 条目及 template-reachable 资源哈希。source_shape 不存在、被排除或原生签名不符均为错误；不能把不可编辑截图称为原生图表迁移成功。XY scatter 必须保留每系列独立 X/Y 与工作簿，不能只验 Y 值。
- **图注或图表容量不足**：普通图片/表格/图表的 caption 优先使用真实 caption_placeholder，否则在对象区域内预留文本框；编译器保留对象区并检查图注字号下限。空间不足时缩短图注或改 layout，不将图注静默丢入备注。类别图缺 categories、XY 缺 x_values、X/Y 不等长或存在非有限数值均不得编译为图表。
- **科学/视觉复核缺失**：只有逐页绑定 deck 哈希的 review record 才能请求 complete；缺记录、少页、沿用旧 hash 或只有技术检查时保留 partial。已查看且确认的误报可在 `resolved_findings` 写具体 kind/slide/reason，不得用空白总声明遮蔽实际遮挡。
- **LibreOffice 失败**：读取真实 stderr，使用独立用户 profile 重试一次；仍失败则保留 PPTX，PDF/PNG 状态 failed，不伪造。
- **result 契约不合法**：runtime 二进制成果仍保留；修复 draft 的字段类型并再次 finalize。未解析字段、科学未核验与运行失败分开写。
- **重复运行**：输入、计划和工具版本应被记录；新报告必须对应最终 deck/PDF/PNG 哈希且逐页数一致。若新检查更差，恢复 `/app/work/checkpoints` 中上一可用版本并说明回退；重新 finalize 前的 partial 也保留具体失败原因。

## 5. 自查边界

`selftest.py` 使用临时目录生成明确标注的合成材料，可检查真实模板继承、证据锁、图片比例、备注、原生对象迁移和渲染链路。`selftest.py --prepare-fixtures --fixtures-dir PREPARED` 在依赖完整开发环境中保留夹具；`stdlib_selftest.py` 用 `python3 -S -I` 隔离 `python-pptx`、Pillow、jsonschema 等第三方包，验证标准库真实构建、审计、Office 导出、联系表和契约处理。`--review-record` 仅在接受实际逐页检查后传入。夹具准备依赖与无依赖运行环境严格分开，不在正式案例运行中安装包。

合成测试通过不证明正式固定案例的科学质量、相对基础 Agent 的增益或比赛分数。正式案例、白板与评测结果只能来自平台。
