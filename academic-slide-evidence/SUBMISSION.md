# academic-slide-evidence 提交说明

## 好任务

科研人员将论文或既有演示稿迁移到指定学术模板时，常见失效并非单纯“样式不好看”，而是母版继承没有真实发生、图表与正文引用错位、数值脱离来源、占位符缺失后版式失控、整册批量规则不一致，以及最终 PPTX 与 PDF/PNG 导出结果不一致。这些问题会改变研究结论的表达强度，也使他人难以独立复核。

本作品针对“真实论文/材料 + 指定模板或起始 deck → 可编辑、证据可追溯、真实渲染可复核的学术汇报”建立闭合流程。重点不是增加页数或模板变量，而是同时保证科研主线、页级证据、模板约束、原生对象可编辑性和导出可核验性。

## 好作品

入口为 `SKILL.md`。平台安装 Skill 后，Agent 读取实际 `/input/case.json`、`task.md`、资源和输出契约，在 `/app/work` 形成完整页面计划，再把可编辑文件、真实渲染、证据映射和检查记录写入 `/app/output`。

提供两种执行模式：

- `from_template`：以实际模板 PPTX 为底稿，通过真实 slide layout 新建页面并写入正确占位符，保留 `slide → layout → master → theme` 关系。
- `adapt_start_deck`：把起始 deck 的原生图片、表格、图表、组合、连接符与关系迁入目标模板。跨包 OPC 对象递归克隆并重命名冲突部件，重映射关系 ID，避免模板与源 deck 的同名媒体、图表、工作簿互相覆盖；保存后比较表格单元格、图表类别/系列、图片和嵌入工作簿，逐对象记录保留、改写或排除原因。声明的 source_shape 必须实际存在、迁移并通过签名校验。

完整流程如下：

1. 先运行 `finalize --status partial`，再以带总预算的 `slideflow.py probe` 盘点实际输入、文件哈希、工具、字体、PDF 文本与 PPTX 结构；慢材料异常也保留可读的部分结果。
2. Agent 阅读全文、渲染必要源页并使用 `render-pdf`/`crop-pdf` 保留真实图表来源与裁切 sidecar。
3. Agent 一次写完整册 `plan.json`；`validate-plan` 检查 Schema、精确页数、行动式标题、讲稿、证据 ID、所引页逐字引文及数值支持。数值边界匹配覆盖标题、正文、备注、表头、类别、散点图的独立 X/Y、图注、普通整数和科学计数法。
4. `deck_compiler.py` 编译真实母版/版式；CJK 容量、字号角色下限与缺失占位符 fallback 均受检查。正文与默认图/表使用独立网格区域；图/表的 caption 使用真实占位符或预留的可编辑文本区，不能仅写进 plan/备注。原生 XY scatter 保留每系列独立 X/Y 和嵌入工作簿，迁移时也校验 X/Y，而不是将文本类别当 X 数值。跨包冲突、source_shape 缺失、工作簿失配或失效 sections/custom-show 引用无法作为成功迁移交付。
5. `slideflow.py audit` 对最终 PPTX 重新打开检查，并使用 LibreOffice 和 Poppler 产生真实 PDF、逐页 PNG 与联系表；检查几何边界、可见图片比例、可能重叠、备注、模板引用资源、页数和字体输出，首次转换失败最多以一个独立 profile 重试。同时输出 `coverage_evidence`：把评分细则六要素（论文主线、页结构、图表引用、讲解逻辑、模板约束、导出渲染）落成可复核的存在事实；存在记录不代表科学正确，Agent 目视复核仍为必需。
6. Agent 查看源页、联系表及异常页大图，回到页面计划做一轮定向修复；随后写绑定最终 deck SHA-256 的逐页科学/视觉 review record，再用该记录执行最终 audit。旧预览会被清理，PPTX/PDF/PNG 哈希和页数需一致。
7. `finalize` 按原始 `output_contract` 的字段和类型生成 `result.json`，包含 case_id、制品、来源、状态、不确定性、修改记录和检查结果；缺复核、哈希失配、页数不符或契约不完整时降级为 partial，草稿不能覆盖实际状态，未知必填字段不补 `0/false/[]`。

主要输入为实际论文/科研材料、指定模板、可选起始 deck 以及案例的受众、语言、时长、页数和输出契约。主要输出为 editable PPTX、真实 PDF/逐页 PNG、`evidence_map.json`、`qa_report.json`（含六要素 `coverage_evidence`）、`delivery_manifest.json`、`reproducibility.json` 和 `result.json`。

依赖及版本要求、调用参数、最小合成示例、异常处理和限制见 `references/`、`examples/INVOCATION.md` 与脚本命令帮助。核心运行依赖为 Python 3、`python-pptx >=1.0,<2`、LibreOffice/soffice 与 Poppler；Pillow、PyMuPDF、fontconfig 和 jsonschema 的用途及降级方式已分别说明。运行时不应静默联网安装依赖。

## 好效果

本地验证使用临时生成的明确合成材料，不包含组织方固定案例或预制答案。最终一轮自检报告 `synthetic-selftest-v20.json` 记录 56 个检查步骤（含完整真实产物导出），失败 0、显式跳过 0；实际使用 Python 3.12.4、python-pptx 1.0.2、PyMuPDF 1.28.2 和 LibreOffice 24.2.7.2，导出了真实 PPTX、PDF/PNG 和联系表供独立复核。覆盖：

- 合成 PDF 提取、源页渲染、裁切 sidecar、模板继承、讲稿、原生表格/图表与真实 PPTX→PDF→逐页 PNG；
- 普通数值与单位边界、科学计数法、错误标题/备注、缺独立 X 值的散点计划、错页引文和不可读溢出均按预期拒绝；
- CJK 文本 fallback、完整继承矩形物化、角色字号下限、正文与表格/图表分区、双图表不重叠及真实渲染；
- 真正的原生 XY scatter 含独立 X/Y 数值缓存和嵌入工作簿；图片/表格/图表图注在最终 PDF 中可见，不是只有 evidence_map 记录；迁移 source_shape 请求新图注却缺真实占位符时显式失败；
- 模板 layout 与源 deck 故意使用同名但内容不同的媒体、图表、工作簿，迁移后无重复 ZIP 条目，双方图像类别和值保持正确；不存在或被排除的 source_shape 阻止构建；
- sections/custom-show 引用清理、旧 PDF/PNG 孤本拒绝、逐页 review-record 门控与六要素 coverage_evidence 记录；
- 原始 output contract 中字符串、数组、对象等类型的补全与 JSON Schema 复核。

这些结果仅证明合成环境下的管线行为，不证明三个固定案例的科学质量，不构成基础 Agent 对照或平台分数。质量增益、效率增益和最终成绩以平台在相同固定案例、模板与导出环境下生成的对照和评测为准。本作品没有自行生成白板，也没有宣称达到指定分数。

合成基准（synthetic，非平台案例）：4 页合成正例的完整正向链路 probe→validate-plan→build→audit→绑定 review 的 audit→finalize 实测合计 14.56 秒（probe 2.51 / validate 1.83 / build 0.42 / audit 4.0 / audit 4.0 / finalize 1.8），脚本步骤不消耗模型请求；协议与复跑方法见 `references/verification-and-benchmark.md`。该测量只证明本地合成环境的确定性，不是效率增益分数。

- **验证状态边界**：此前 Attempt `152281` 的公开结果为 `evaluation_error`，`final_score=null`、`scoreIsFinal=false`，不是正式 0 分。组织方详细评分日志受权限限制，当前没有证据把本次代码修订认定为该 RuntimeError 的根因修复。已通过公开讨论请求核查。原包、会话轨迹与后续修订均分开保留，不用重复未修改提交冒充质量提升。

可复用资源包括证据锁定页面 Schema、模板/起始 deck 编译器、真实渲染与新鲜度审计器、原始契约最终化工具、六要素覆盖记录、复现清单（`reproducibility.json`）、合成正反例自检、合成基准与复跑协议、异常恢复规则、最小调用示例和 MIT 许可证。示例中的字段值、路径和哈希占位均明确标注为示意，不能冒充实际运行证据。
