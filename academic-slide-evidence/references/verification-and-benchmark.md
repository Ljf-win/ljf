# 验证、基准与复现说明

## 1. 证据与评分细则的对应

每个正式案例完成后，`/app/output` 中以下文件对应评分细则的可核验部分；存在记录不等于科学正确，Agent 逐页复核仍为必需：

| 评分点 | 案例内证据 |
|-|-|
| 模板套用 / 母版版式继承 | `qa_report.json → structural.inspection`（masters/layouts/relationship_chains/protected_part_sha256）、`structural.template_preservation` |
| 页内内容与源材料一致 | `plan.json`、`evidence_map.json`（quote/page/locator、数值、表/图数据、crop sidecar）、`qa_report.json → coverage_evidence.figure_citation` |
| 页结构与讲解逻辑 | `qa_report.json → coverage_evidence.paper_narrative / page_structure / talk_track`、逐页 `review-record` |
| 导出渲染一致 | `qa_report.json → render`（真实 PDF/PNG 哈希、页数、字体输出、空白页候选）、`reproducibility.json` 哈希绑定 |
| 结果可核验 / 复跑 | `reproducibility.json`（deck/PDF/PNG/报告哈希 + 规范命令）、`delivery_manifest.json`、`evidence_map.json` |
| 异常与恢复 | `delivery_manifest.json → finalization_failures / preview_integrity_errors`、`qa_report.json → warnings`、`references/runtime-and-failures.md` |

## 2. 合成基准（synthetic，非平台案例）

测量协议：用 `scripts/selftest.py` 的合成夹具（4 页、真实模板继承、真实 LibreOffice 渲染），在干净临时目录执行正向全链路 probe → validate-plan → build → audit →（绑定 review-record 的）audit → finalize。

本沙箱一次实测（Python 3.12.4、python-pptx 1.0.2、PyMuPDF 1.28.2、LibreOffice 24.2.7.2）：

| 步骤 | 实测耗时（秒） |
|-|-|
| probe | 2.51 |
| validate-plan | 1.83 |
| build | 0.42 |
| audit（含 PDF/PNG/联系表） | 4.0 |
| audit（绑定 review-record） | 4.0 |
| finalize | 1.8 |
| **合计** | **14.56** |

脚本步骤不消耗模型请求；模型请求只用于全文理解、整册叙事、证据裁决与目视复核。这些数字是合成环境测量，不构成对平台固定案例、基础 Agent 对照或效率增益分数的证明；平台对照结果由组织方生成。

## 3. 复跑协议

1. `probe` 产出 `inventory.json`（输入哈希、工具、字体、PDF 文本、PPTX 结构）；
2. Agent 依据实际材料写整册 `plan.json`；
3. `validate-plan` 机械证据锁通过后 `build`；
4. `audit` 产生真实 PDF/PNG 与六要素 `coverage_evidence`；
5. Agent 目视复核后写绑定 deck 哈希的 review-record，再次 `audit`；
6. `finalize` 写出 `result.json`、`delivery_manifest.json`、`reproducibility.json`。

任何修订都回到 `plan.json` 重跑 3–6；不直接修改导出 PDF 或 PNG。`reproducibility.json` 的哈希把记录绑定到确切 deck/PDF/PNG，替换其中任一文件后哈希失配即为未复现。
