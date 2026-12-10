# 最小调用示例（合成数据，不是正式案例）

本例只说明接口与完整流程。`minimal_source.md` 明确声明其内容和数值均为合成；不得把本例输出作为科研结论或平台测试答案。

## 输入

- `examples/minimal_plan.json`：四面板、细胞与处理实体、三条关系、一个柱状图、结论边界和不确定性。
- `examples/mechanism_plan.json`（另附 `mechanism_source.md`、`mechanism_data.csv`）：膜内受体/激酶/抑制的机制样式合成示例，供生物机制类任务参考写法；同样不是正式案例答案。
- `examples/minimal_source.md`：合成文本证据。
- `examples/minimal_data.csv`：Control=2.0、Treatment=5.0 example units，仅用于验证逐单元格数据映射。

## 调用

在 Skill 根目录执行（deck 模式，含真实 PPT 预览）：

```bash
SKILL_DIR="$(pwd)"
WORK="$(mktemp -d)"
cp examples/minimal_source.md examples/minimal_data.csv "$WORK/"
python3 "$SKILL_DIR/scripts/run_all.py" examples/minimal_plan.json \
  --out-dir "$WORK" --mode deck --dpi 150
```

示例 plan 中的几何与图表数值也可以全部删除——`layout.py` 会补齐并核对 CSV；这正是
评审运行时的推荐写法。输出中的 `run_all_report.json` 汇总每一步的真实结果。

## 示意输出（文件名说明，不附带预制结果）

- `graphical_abstract.svg`：分层可编辑矢量源。
- `graphical_abstract.png` / `.pdf`：从该 SVG 实际导出的预览。
- `graphical_abstract.pptx`：deck 模式多页原生可编辑形状，总览 + 每面板一页 + 图表页，备注含证据映射。
- `slides.pdf` / `slides.png`：由 LibreOffice/pdftoppm 实际打开 PPTX 后导出的预览。
- `speaker_notes.md`：合成案例的讲稿、逐元素来源和不确定性。
- `render_report.json` / `check_report.json`：本次实际运行产生的记录。

成功标准是校验器对真实产物给出 `PASS`，不是复用一段预期日志。未安装导出后端时允许 SVG-only 部分结果，但必须如实报告缺失项。

## 编辑接口示例

先用上述渲染得到 SVG，再复制到另一个临时目录作为“输入”，执行：

```bash
python3 "$SKILL_DIR/scripts/edit_svg.py" "$WORK/original.svg" \
  examples/edit_operations.json --plan examples/minimal_plan.json \
  --out-dir "$WORK/edited" --dpi 150
```

该操作只改示例标题，并记录其他 ID 子树的保持情况。它不是对正式图稿的修改。
