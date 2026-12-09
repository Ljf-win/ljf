# 学术 PPT 生成与编辑：证据约束的可编辑演示工作流

## 好任务

科研汇报制作的主要返工并非装饰页面，而是把论文中的研究问题、方法条件、关键结果和限制压缩为有限页序，同时保持数值、图表、图注、模板与讲稿一致。通用 Agent 常见风险包括段落堆叠、关键数字失真、位图被伪称为可编辑图表、局部修改波及全稿，以及导出的 PDF 与最后编辑的 PPTX 不对应。

本作品聚焦“模板约束下的学术页序规划、证据绑定与可复核局部迭代”。它把每页主张、逐字证据、讲稿、时间、修改原因和渲染检查放入同一执行链，使科学准确性与文件可编辑性能够分别复核，也使失败能够保留为明确的部分结果。

## 好作品

### 使用方式

Skill 安装后，以 `/skills/weekly-skill` 为 `SKILL_DIR`。Agent 先读取真实 `/input/case.json`、`task.md`、材料与 `artifacts/slide-workorder.json`，将工作文件放入 `/app/work`，交付写入 `/app/output`。

```bash
python3 "$SKILL_DIR/scripts/inspect_case.py" --input /input --work /app/work --output /app/output
python3 "$SKILL_DIR/scripts/parse_sources.py" --input /input --out /app/work
```

- 生成路线：按 `references/output-schema.md` 编写页级大纲，经 `build_deck.py` 套用真实模板，生成原生文本、表格、图表与讲稿。
- 编辑/适配路线：按 `references/workflow.md` 编写显式 ops，经 `edit_deck.py` 在源稿副本上执行；`diff_decks.py` 给出逐页与包级差异。
- 两条路线均经 `render_preview.py` 实际导出 PDF 和逐页 PNG，由 Agent 打开图像复核，再按 `references/quality-gates.md` 执行预检、结果封装和强制完整审计。

核心输入是实际科研材料、模板或起始稿、页数/受众/时长约束和原始输出契约。核心输出包括 `presentation.pptx`、`presentation.pdf`、逐页渲染、`content-map.json`、实际备注导出、时间/来源/修改记录、验证日志和字段完整的 `result.json`。最小接口见 `examples/minimal-example.md`，其中全部数值均明确标为合成示例。

### 关键方法

1. **来源双重复核**：页面数字必须逐字出现在该页证据摘录中；审计再次打开原 PDF、PPTX 或文本源，检查摘录确实存在于原文件。位图/OCR 情形必须显式记录替代核验方式及原因。
2. **模板与数据绑定**：保留真实 master/layout/theme，优先填充实际 placeholder；原生 chart/table 只从显式数据生成，科研原图以图片对象保留来源身份，不虚构底层数据。
3. **局部编辑包级保护**：文本替换需匹配预期旧文本，删页需匹配标题，输出与源稿分离；保存后恢复并比较非目标页、母版、版式和主题的原始部件，不匹配即失败。
4. **渲染哈希链与视觉门禁**：PDF/PNG 必须来自当前 PPTX，视觉复核记录绑定当前 deck SHA-256；旧预览不能证明新稿。字体匹配、PDF 页标题、页数和输出契约共同检查。
5. **可回退的增量交付**：开始时即保存含全部契约字段的 partial result；每轮记录实际哈希、修改理由和回退版本，避免最后一轮失败抹掉可用成果。

所有运行时文件均由实际输入生成。本包没有正式论文、固定案例答案、白板、预生成 PPTX/PDF 或自报比赛成绩。依赖、安装、路径、异常与已知限制分别列于 `references/dependencies.md`、`references/exceptions.md` 和 `references/quality-gates.md`。

## 好效果

本地仅使用明确标注的合成接口样例进行功能验证，没有使用或构造三个正式案例的答案：

- 生成路线实际生成 4 页 PPTX、4 页 PDF 和 4 张 PNG；原生柱图、页级证据与讲稿齐备。严格审计结果为 `pass`，`errors: []`。环境检测到 Calibri 由 Carlito 匹配，已记录字体告警并检查实际渲染，未观察到裁切或缺字。
- 编辑路线仅改变目标第 2 页；第 1、3、4 页 slide XML 保持原始字节，master/layout/theme 变化数为 0。重新导出后严格审计为 `pass`。
- 增页、移页与带标题守卫的删页组合完成测试；临时页删除后，4 个原始页面均为 unchanged，母版/版式/主题变化数为 0。
- 故障注入使用不存在的旧文本，编辑器如实返回退出码 1、报告“匹配为 0”，源稿哈希不变且未生成目标输出文件。
- `skill-creator` 结构检查与全部 Python 脚本语法检查通过。以上仅是本地功能证据，不是竞品对照、平台评测分数或正式科研质量结论。

尚未自行进行基础 Agent 对照；固定三案例及白板对照由平台统一执行。因此，本作品不预设“质量提升百分比”或名次。其可验证增益设计是：以来源重读减少事实性返工，以槽位装配减少模板返工，以未目标页字节核验减少局部修改回归，以哈希绑定渲染和版本记录减少重复导出与交付版本混淆。

已知边界包括：复杂 PDF 仍需原页/OCR 检查；通用装配器不能替代所有高度定制版式；LibreOffice 通过不代表其他 Office 渲染器完全一致；启发式结构与字体检查不代替 Agent 的真实逐页科学和视觉复核。任何这些限制未解决时，结果应保留 `partial` 或明确不确定性，而不是宣称完整成功。
