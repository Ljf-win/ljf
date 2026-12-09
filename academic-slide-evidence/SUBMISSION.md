# Academic Slide Evidence：原生模板继承与证据锁

## 好任务

学术汇报制作需要把真实论文或研究材料压缩成有限页序，同时保持科学内容、图表证据、演示节奏和模板一致。两类返工尤其突出：页面数字、图注或结论离开原文语境；起始 deck 中的原生表格、图表和备注在换模板时退化为截图或丢失。仅生成视觉草稿不能解决这些问题，必须有能复跑的输入约束、页级证据、原生对象迁移和真实导出验证。

本 Skill 面向“科研材料 + 指定模板/起始 deck → 可编辑 PPTX + PDF/PNG + 证据与讲稿 + 可复核记录”，不覆盖无来源材料的通用美化、独立文献综述或科学绘图算法研究。

## 好作品

### 输入与输出

运行时读取实际 `/input/case.json`、`task.md`、研究材料、模板、必要的 starting deck 和 `environment/resources.yaml`。原始 `output_contract`、受众、语言、时长、精确页数及保留对象均为硬约束。工作文件写入 `/app/work`，实际交付写入 `/app/output`。

主要输出包括：

- 原生可编辑 `presentation.pptx` 及其母版/版式关系；
- 由最终 deck 实际生成的 PDF、逐页 PNG 与联系表；
- `plan.json`、`evidence_map.json`、`qa_report.json`、讲稿/备注和构建报告；
- 保留 `case_id`、原始契约字段、状态、来源、不确定性、检查与修改记录的 `result.json`。

完整调用见 `examples/INVOCATION.md`，页面字段见 `assets/slide_plan.schema.json`。`probe → inspect-pptx → validate-plan → deck_compiler → audit → finalize` 为统一主流程；合成最小计划仅说明接口，不是正式案例答案。

### 关键方法

1. **页级证据锁**：标题、要点、图表和视觉说明逐项绑定 `evidence_id/source_file/page/locator/quote`。机械检查包括引文是否位于所声明源页和数值 token 是否受支持；Agent 仍需判断样本、条件和结论范围是否匹配。
2. **真实模板继承**：从实际 master/layout/placeholder 编译，不从空白默认 Presentation 仿造模板。布局替代必须披露，不能因槽位不足而改写母版或隐藏溢出。
3. **原生对象迁移**：`adapt_start_deck` 保留可编辑表格单元格、图表类别/系列、工作簿、图片和源备注，保存后检查对象关系；失败按具体 source shape/rId 定位，不以截图冒充迁移。
4. **有限空间下的可读性控制**：按内容取舍、重排和有限字号阶梯处理文本；达到字号下限仍溢出则失败，不无限缩字或整页截图化。
5. **真实渲染与防伪门禁**：从最终 deck 导出 PDF/PNG，检查页数、几何、字体和图片比例。旧 deck 哈希的 QA、被替换像素或失配预览会使 complete 请求降级为 partial。
6. **类型化契约与增量恢复**：保留原始 output contract 的字段和 JSON 类型，复杂嵌套由 Agent 按案例草稿填写；缺失、无法判断和软件失败分别记录，并保留上一有效 checkpoint。

### 依赖与边界

Python 3、`python-pptx >=1,<2`、Pillow、poppler、LibreOffice、fontconfig 为常用组件；PyMuPDF 用于源 PDF 渲染/精确裁剪，`jsonschema` 用于结构约束。实际可用性以运行时 inventory 为准，不在评测时静默联网安装，不用伪造文件绕过缺失渲染器。

技术检查不替代科学复核，LibreOffice 成功不保证所有 Office 软件渲染一致。本包保留 MIT `LICENSE` 及版权许可说明，包含实际脚本与调用文档，不依赖个人文件、私有凭据或手工 GUI 操作。

## 好效果

本版本已执行随包 `scripts/selftest.py` 的真实合成集成/对抗测试：**19 项检查，0 失败，0 跳过**。测试使用临时生成的合成 PDF、模板、起始 deck 和真实 LibreOffice 渲染，覆盖：

- 正常模板编译、逐页备注与 PDF/PNG；
- 选择源页渲染、精确 crop 和 sidecar 溯源；
- 拒绝伪造数值、错页引文、超量文本与图片比例变形；
- 原生表格、图表类别/系列和源备注迁移；
- 类型化 output contract、旧 deck 审计、篡改预览、渲染器缺失的 honest degradation。

这些结果证明本地工程路径能够运行并识别已注入的故障，不证明固定三案例的科学质量、相对基础 Agent 的增益或比赛分数。没有在本包中放入正式案例、白板或预制 PPT/PDF。

前次独立 Attempt `152237` 的平台可见结果为 `evaluation_error`，无 Harbor reward，不能作为数值基线。相较前一提交版本，本包增加并实测了起始 deck 向目标模板的原生对象迁移、按源页的证据锁和更完整的 contract/preview 防御性检查；这些是能力覆盖差异，不是未经验证的“提分比例”。固定案例与基础 Agent 对照由平台生成和评分。
