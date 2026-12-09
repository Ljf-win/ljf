# academic-slide-evidence 提交说明

## 好任务

科研人员将论文或既有演示稿迁移到指定学术模板时，常见失效并非单纯“样式不好看”，而是母版继承没有真实发生、图表与正文引用错位、数值脱离来源、占位符缺失后版式失控、整册批量规则不一致，以及最终 PPTX 与 PDF/PNG 导出结果不一致。这些问题会改变研究结论的表达强度，也使他人难以独立复核。

本作品针对“真实论文/材料 + 指定模板或起始 deck → 可编辑、证据可追溯、真实渲染可复核的学术汇报”建立闭合流程。重点不是增加页数或模板变量，而是同时保证科研主线、页级证据、模板约束、原生对象可编辑性和导出可核验性。

## 好作品

入口为 `SKILL.md`。平台安装 Skill 后，Agent 读取实际 `/input/case.json`、`task.md`、资源和输出契约，在 `/app/work` 形成完整页面计划，再把可编辑文件、真实渲染、证据映射和检查记录写入 `/app/output`。

提供两种执行模式：

- `from_template`：以实际模板 PPTX 为底稿，通过真实 slide layout 新建页面并写入正确占位符，保留 `slide → layout → master → theme` 关系。
- `adapt_start_deck`：把起始 deck 的原生图片、表格、图表、组合、连接符与关系迁入目标模板。保存后比较表格单元格、图表类别/系列、图片和嵌入工作簿，逐对象记录保留、改写或排除原因。

完整流程如下：

1. `slideflow.py probe`：盘点实际输入、文件哈希、工具、字体、PDF 文本与 PPTX 结构，并尽早保存 honest partial。
2. Agent 阅读全文、渲染必要源页并使用 `render-pdf`/`crop-pdf` 保留真实图表来源与裁切 sidecar。
3. Agent 一次写完整册 `plan.json`；`validate-plan` 检查 Schema、精确页数、行动式标题、讲稿、证据 ID、所引页逐字引文及数值支持。
4. `deck_compiler.py` 编译真实母版/版式；文字在声明字号下限仍放不下时拒绝不可读硬塞，缺失占位符的替代方案明确记录。
5. `slideflow.py audit` 对最终 PPTX 重新打开检查，并使用 LibreOffice 和 Poppler 产生真实 PDF、逐页 PNG 与联系表；检查几何边界、可见图片比例、可能重叠、备注、模板部件、页数和字体输出。
6. Agent 查看联系表及异常页大图，回到页面计划做一轮定向修复；旧预览会被清理，报告需与最终 deck/PNG 哈希一致。
7. `finalize` 按原始 `output_contract` 的字段和类型生成 `result.json`，包含 case_id、制品、来源、状态、不确定性、修改记录和检查结果；契约或产物不完整时降级为 partial。

主要输入为实际论文/科研材料、指定模板、可选起始 deck 以及案例的受众、语言、时长、页数和输出契约。主要输出为 editable PPTX、真实 PDF/逐页 PNG、`evidence_map.json`、`qa_report.json`、`delivery_manifest.json` 和 `result.json`。

依赖及版本要求、调用参数、最小合成示例、异常处理和限制见 `references/`、`examples/INVOCATION.md` 与脚本命令帮助。核心运行依赖为 Python 3、`python-pptx >=1.0,<2`、LibreOffice/soffice 与 Poppler；Pillow、PyMuPDF、fontconfig 和 jsonschema 的用途及降级方式已分别说明。运行时不应静默联网安装依赖。

## 好效果

本地验证使用临时生成的明确合成材料，不包含组织方固定案例或预制答案。最终一轮自检报告记录了 20 个检查步骤，失败 0、显式跳过 0；实际使用 Python 3.12.4、python-pptx 1.0.2、PyMuPDF 1.28.2 和 LibreOffice 24.2.7.2。覆盖：

- 合成 PDF 提取、真实源页渲染、裁切 sidecar、真实模板继承和整册讲稿；
- 真实 PPTX→PDF→逐页 PNG，页数一致并保留实际联系表；
- 原生表格与图表迁移、类别顺序/系列值和源备注 round-trip；
- 伪造 `13.5 units` 数值、错页引文、不可读溢出、故意拉伸图片均被拒绝或标错；
- 审计后修改 deck、替换已审计 PNG 均使 complete 降级；
- 原始 output contract 中字符串、数组、对象等类型的补全与 JSON Schema 复核。

这些结果仅证明合成环境下的管线行为，不证明三个固定案例的科学质量，不构成基础 Agent 对照或平台分数。质量增益、效率增益和最终成绩以平台在相同固定案例、模板与导出环境下生成的对照和评测为准。本作品没有自行生成白板，也没有宣称达到指定分数。

可复用资源包括证据锁定页面 Schema、模板/起始 deck 编译器、真实渲染与新鲜度审计器、原始契约最终化工具、合成正反例自检、异常恢复规则、最小调用示例和 MIT 许可证。示例中的字段值、路径和哈希占位均明确标注为示意，不能冒充实际运行证据。
