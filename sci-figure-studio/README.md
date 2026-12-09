# sci-figure-studio — 科研示意图生成与编辑 Skill

把「来源材料 → 可编辑图稿 → 合规导出件」的全链路做成 Agent 可执行、结果可
独立复核的工作流。入口 `SKILL.md`，脚本与资源如下：

```
SKILL.md                      Agent 工作流（七步 + 预算 + 红线 + 失败速查）
scripts/
  parse_sources.py            材料 → 定位索引（sha256/页文本/图表清单/SVG 元素清单）
  init_result.py              契约形状的 result.json 保底骨架（dict/list/缺失三形状 + BOM）
  model_check.py              画前校验（无引文关系拒画等）
  make_schematic.py           模型 → 分层可编辑 SVG（证据属性 + 箭头几何自描述 + 避障布线）
  make_chart.py               数据表 → 图表 SVG（bar/grouped/stacked/line/scatter + 误差棒）
  verify_svg.py               回读核对（关系语义、箭头几何方向、包含、图例、柱高反算）
  edit_svg.py                 源保留编辑（未动元素 preserved 证明；retag 重算箭头几何）
  export_svg.py               PNG/PDF 导出（降级链 + 分辨率/白底/页尺寸/字体嵌入检查）
  check_result.py             result.json 对照 case 契约校验
  fig_lib.py                  共享库（模型校验/文本度量/SVG+PIL 双渲染）
symbols/
  symbols.json                关系符号语义库（渲染与回读共用）
  palettes.json               色盲安全配色（Okabe-Ito 衍生）
  export_presets.json         期刊导出预设（generic/nature/cell/plos/ieee）
references/
  output-schema.md            case 输入/relation_table/model/data/result 模式与目录约定
  model-schema.md             模型模式 + 校验发现码
  scientific-review.md        科学判读协议（方向语义/否定句/因果层级/数值保真六问）
  scenario-playbooks.md       生成/编辑/图表/混合场景与失效模式对照
  symbol-conventions.md       图形语法
  export-presets.md           导出预设与合规检查说明
examples/                     最小调用示例（明确标注为示例，非正式案例结果）
```

## 依赖与运行条件

- Python 3.8+（标准库为主）。可选依赖按需降级：PIL（PNG 兜底渲染）、
  matplotlib（矢量 PDF 兜底）、pdftotext（PDF 解析）、cairosvg/rsvg-convert/
  inkscape/Chromium（更高质量的导出后端）。任何缺项都有降级链并如实记录，
  不会静默失败。
- 评测环境契约：输入 `/input/case.json` + `task.md`；工作 `/app/work`；
  产物 `/app/output/result.json`；Skill 安装在 `/skills/weekly-skill`。
  脚本一律绝对路径调用。
- 本 Skill 只依赖 Python 标准库运行主链（解析/校验/渲染/回读），导出与
  字体发现按运行时实际可用工具降级。

## 方法要点

1. 证据先行：每条关系必须带材料逐字引文 + 定位 + 来源，无引文拒画；
   图上不出现模型之外的实体与数值。
2. 科学判读门：方向语义（被动语态/否定句/部分恢复）、因果层级、数值保真
   六问留痕（references/scientific-review.md）。
3. 回读核对：箭头尖端几何必须落在语义目标一侧、组框真包住成员、柱高
   反算 = 数据值；手改 SVG 骗不过检查（篡改必被抓且定位到元素）。
4. 源保留编辑：局部改动带 preserved 证明；翻转方向必须重算几何与数据
   属性，撒谎箭头被回读拒绝。
5. 导出合规：PNG 300 dpi + 白底 + 分辨率检查；PDF 页尺寸/宽高比/字体嵌入
   检查；后端逐级降级、每次失败记录。

## 限制

- 不做统计图表的数值计算与统计方法选择（材料给什么画什么；新统计量不做）。
- 不做海报/封面版式、艺术插画与美化、论文写作。
- 扫描件材料需要 OCR；无 OCR 时按可读部分出图并声明缺口。
- 材料缺失/矛盾/不可读：按存在材料继续，保底优先于完美，缺口进
  `uncertainty`。

## 自查方法

跑完 SKILL.md 七步后，确认三件事：每条画出的关系都能在材料中找到逐字引文
（抽查 3 条 data-evidence-quote）；箭头方向语义与几何一致（verify fail=0）；
result.json 覆盖契约全部字段且 null 都有原因（check_result exit 0）。

## 本地最小验证

```bash
python scripts/make_schematic.py examples/e7820-model.json \
  -o /tmp/example-figure.svg --report /tmp/example-layout.json --skill-root .
python scripts/verify_svg.py examples/e7820-model.json \
  /tmp/example-figure.svg --out /tmp/example-verify.json --skill-root .
python scripts/export_svg.py /tmp/example-figure.svg -o /tmp/example-out \
  --pdf --model examples/e7820-model.json --skill-root .
```

示例（examples/）全部标注为示意示例；正式测试案例、白板与测评结果由平台
提供，本作品不含预制正式案例答案。
