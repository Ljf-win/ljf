#!/usr/bin/env python3
"""Executable synthetic regression tests; no official cases, scores or visual approvals."""
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(HERE))
import chartkit

RESULTS=[]


def record(name, detail="pass"):
    RESULTS.append({"test":name,"status":"pass","detail":detail})
    print(f"PASS {name}: {detail}")


def build(spec, root, name):
    out=root/name/"output";work=root/name/"work"
    spec_path=root/name/"spec.json";spec_path.parent.mkdir(parents=True,exist_ok=True)
    chartkit.dump(spec_path,spec)
    code=chartkit.main(["build","--spec",str(spec_path),"--output",str(out),"--work",str(work)])
    result=chartkit.load(out/"result.json")
    # Without a real visual inspection, only the visual-review gate may remain open.
    unexpected=[e for e in result.get("errors",[]) if not (isinstance(e,str) and e.startswith("Visual review missing"))]
    assert not unexpected,(name,unexpected)
    assert code==2 and result["status"]=="partial",(name,code,result["status"])
    assert (out/"figure.svg").is_file(),name
    exports=chartkit.load(out/"export_checks.json")
    assert exports["status"]=="pass",(name,exports["errors"])
    assert chartkit.load(out/"rerender_check.json")["status"]=="pass",name
    vcode=chartkit.main(["verify","--output",str(out),"--allow-pending-review"])
    assert vcode==0,(name,"verification")
    assert chartkit.load(out/"result.json")["status"]=="partial",(name,"development-only verification must not approve visual review")
    return out


def base_spec():
    spec=chartkit.load(ROOT/"examples/synthetic_spec.json")
    spec["requirements"].update({"width_in":5.0,"height_in":3.2,"dpi":72,"title":None})
    spec["style"]["value_labels"]=False
    return spec


def numeric_x(spec):
    for i,row in enumerate(spec["tables"][0]["rows"],1):
        row["cells"]["group"].update({"raw":str(i),"value":i,"unit":"hour"})
    spec["tables"][0]["columns"][0].update({"label":"Time","unit":"hour"})
    for p in spec["panels"]:
        p["x"]={"label":"Time (hour)","unit":"hour","scale":"linear","domain":[0,4]}
    return spec


def simple_table():
    return {"table_id":"TH","source_id":"S1","locator":"synthetic heatmap cells",
            "columns":[{"name":"column","source_column":"A","label":"Column","unit":"unitless"},
                       {"name":"row","source_column":"B","label":"Row","unit":"unitless"},
                       {"name":"abundance","source_column":"C","label":"Abundance","unit":"a.u."}],
            "rows":[]}


def main():
    with tempfile.TemporaryDirectory(prefix="chartkit-selftest-") as td:
        root=Path(td)
        bar_out=build(base_spec(),root,"bar")
        record("grouped_bar","SVG/PNG/PDF, mappings, semantic rerender, structural verification")

        scatter=numeric_x(base_spec());scatter["panels"][0]["kind"]="scatter"
        build(scatter,root,"scatter");record("numeric_scatter","numeric x and symmetric source SEM")

        line=numeric_x(base_spec());line["panels"][0]["kind"]="line"
        build(line,root,"line");record("multi_series_line","line and error-artist provenance")

        band=numeric_x(base_spec())
        cols=band["tables"][0]["columns"]
        cols += [{"name":"lower","source_column":"E","label":"Lower CI","unit":"a.u."},
                 {"name":"upper","source_column":"F","label":"Upper CI","unit":"a.u."}]
        for row in band["tables"][0]["rows"]:
            y=row["cells"]["control"]["value"];e=row["cells"]["sem"]["value"]
            row["cells"]["lower"]={"raw":f"{y-e:.2f}","value":round(y-e,2),"unit":"a.u.","status":"present"}
            row["cells"]["upper"]={"raw":f"{y+e:.2f}","value":round(y+e,2),"unit":"a.u.","status":"present"}
        band["panels"][0]["kind"]="band"
        band["panels"][0]["series"]=band["panels"][0]["series"][:1]
        band["panels"][0]["series"][0].update({"low_field":"lower","high_field":"upper","interval":{"kind":"synthetic interval"}})
        out=build(band,root,"band")
        model=chartkit.load(out/"mapping.json")
        assert any(m["channel"]=="error_low" for m in model["mappings"])
        assert any(m["channel"]=="error_high" for m in model["mappings"])
        record("band","both interval bounds mapped to frozen cells")

        heat=base_spec();table=simple_table()
        vals=[("A","T0",0.2),("A","T1",0.4),("B","T0",0.8),("B","T1",1.2)]
        for i,(x,y,v) in enumerate(vals,1):
            table["rows"].append({"row_id":f"HR{i}","source_row":str(i),"cells":{
                "column":{"raw":x,"value":x,"unit":"unitless","status":"present"},
                "row":{"raw":y,"value":y,"unit":"unitless","status":"present"},
                "abundance":{"raw":f"{v:.1f}","value":v,"unit":"a.u.","status":"present"}}})
        heat["tables"]=[table]
        heat["panels"]=[{"panel_id":"PH","kind":"heatmap","title":"Synthetic heatmap",
                         "x":{"label":"Column","scale":"band","domain":["A","B"]},
                         "y":{"label":"Row","scale":"band","domain":["T0","T1"]},
                         "value_label":"Abundance (a.u.)",
                         "series":[{"series_id":"HEAT","label":"Synthetic heat","table_id":"TH","row_ids":[f"HR{i}" for i in range(1,5)],
                                    "x_field":"column","y_field":"row","value_field":"abundance"}]}]
        heat["annotations"]=[]
        build(heat,root,"heatmap");record("heatmap","cell values, category order and colorbar label")

        cjk=base_spec();panel=cjk["panels"][0]
        panel["title"]="合成响应（仅接口示例）";panel["x"]["label"]="合成组别";panel["y"]["label"]="合成响应（任意单位）"
        panel["y"]["unit_label"]="任意单位"
        panel["series"][0]["label"]="合成对照组";panel["series"][1]["label"]="合成处理组"
        coverage=None
        try:
            coverage=chartkit.audit_font_coverage(cjk,chartkit.default_style())
        except Exception as exc:
            coverage={"status":"fail","errors":[str(exc)]}
        if coverage["status"]=="pass":
            build(cjk,root,"cjk");record("cjk_font_coverage","visible Chinese labels have concrete glyphs and real exports")
        else:
            assert coverage.get("errors")
            record("cjk_font_absence_disclosed","; ".join(coverage["errors"]))

        for kind in ["box","violin","histogram"]:
            spec=base_spec();spec["panels"][0]["kind"]=kind
            spec["panels"][0]["series"]=spec["panels"][0]["series"][:1]
            spec["panels"][0]["series"][0]["error"]=None
            spec["annotations"]=[]
            build(spec,root,kind);record(kind,"raw observations retained; no inferential statistic invented")

        multi=numeric_x(base_spec());p2=copy.deepcopy(multi["panels"][0]);p2["panel_id"]="P2";p2["kind"]="scatter"
        multi["panels"].append(p2);multi["requirements"]["layout"]={"cols":2};multi["requirements"]["width_in"]=8.0
        build(multi,root,"multipanel");record("multipanel","two panels with independent stable IDs")

        negative=base_spec();negative["annotations"]=[]
        negative["panels"][0]["y"]["domain"]=[-3,3]
        for row in negative["tables"][0]["rows"]:
            for field in ["control","treated"]:
                c=row["cells"][field];c["value"]=-c["value"];c["raw"]=f"{c['value']:.2f}"
        build(negative,root,"negative");record("negative_bars","valid negative values and error endpoints are not clipped")

        # Symmetric additive errors are geometrically ambiguous on a log y axis and must be rejected.
        logspec=numeric_x(base_spec());logspec["panels"][0]["y"]["scale"]="log";logspec["panels"][0]["y"]["domain"]=[0.1,10.0]
        logspec["annotations"]=[]
        out=root/"logerr"/"output";work=root/"logerr"/"work";sp=root/"logerr"/"spec.json";sp.parent.mkdir()
        chartkit.dump(sp,logspec)
        code=chartkit.main(["build","--spec",str(sp),"--output",str(out),"--work",str(work)])
        r=chartkit.load(out/"result.json")
        assert code==2 and r["status"]=="partial" and any("log-scale" in str(e) for e in r["errors"]),(code,r.get("errors"))
        record("log_scale_symmetric_error_rejected","additive errors on a log axis fail explicitly instead of drawing ambiguous geometry")

        bad_annotation=base_spec()
        bad_annotation["annotations"]=[{"annotation_id":"BAD","type":"significance","panel_id":"NOT_A_PANEL","text":"*","x1":0,"x2":1,"y":2}]
        out=root/"bad_annotation"/"output";work=root/"bad_annotation"/"work";sp=root/"bad_annotation"/"spec.json";sp.parent.mkdir()
        chartkit.dump(sp,bad_annotation)
        code=chartkit.main(["build","--spec",str(sp),"--output",str(out),"--work",str(work)])
        r=chartkit.load(out/"result.json")
        assert code==2 and any("unknown panel_id" in str(e) for e in r["errors"]),(code,r.get("errors"))
        record("annotation_panel_validation","unknown annotation panels and unsupported annotation types fail instead of being misplaced or omitted silently")

        # Real delimited-file reread, exact raw literal, zero and missing behavior.
        csvdir=root/"real_csv";csvdir.mkdir()
        csvpath=csvdir/"actual.csv"
        csvpath.write_text("group,control,treated,sem\nA,1.20,1.80,0.10\nB,1.50,2.40,0.20\nC,0.90,1.60,0.15\n",encoding="utf-8")
        actual=base_spec();actual["case_id"]="SYNTHETIC-REAL-CSV"
        actual["sources"]=[{"source_id":"S1","path":str(csvpath),"kind":"table","sha256":hashlib.sha256(csvpath.read_bytes()).hexdigest()}]
        audit=chartkit.audit_sources(actual);assert audit["status"]=="pass",audit["errors"]
        build(actual,root,"actual_csv");record("actual_csv_reread","all frozen cells match actual raw literals and typed values")
        frozen=root/"frozen_spec.json"
        code=chartkit.main(["freeze-table","--source",str(csvpath),"--output",str(frozen),
                            "--unit","group=unitless","--unit","control=a.u.","--unit","treated=a.u.","--unit","sem=a.u."])
        frozen_spec=chartkit.load(frozen)
        assert code==0 and len(frozen_spec["tables"][0]["rows"])==3
        assert frozen_spec["tables"][0]["rows"][0]["cells"]["control"]=={"raw":"1.20","value":1.2,"unit":"a.u.","status":"present"}
        assert chartkit.audit_sources(frozen_spec)["status"]=="pass"
        record("freeze_table","actual CSV cells, hashes, raw precision and reviewed units are frozen mechanically")

        # PDF-derived literal evidence: positive and negative matching against real extracted text.
        pdfdir=root/"pdf_evidence";pdfdir.mkdir()
        import matplotlib
        matplotlib.use("Agg",force=True)
        from matplotlib import pyplot as plt
        pdfpath=pdfdir/"evidence.pdf"
        fig,ax=plt.subplots(figsize=(4,3));ax.text(0.05,0.5,"GATA3 expression 12.4 a.u.");ax.axis("off");fig.savefig(pdfpath);plt.close(fig)
        ev=pdfdir/"pdf_quote_ok.json"
        code=chartkit.main(["check-pdf-quote","--pdf",str(pdfpath),"--page","1","--quote","GATA3 expression 12.4 a.u.","--output",str(ev)])
        assert code==0 and chartkit.load(ev)["status"]=="pass" and chartkit.load(ev)["quotes"][0]["matched"]
        ev2=pdfdir/"pdf_quote_miss.json"
        code2=chartkit.main(["check-pdf-quote","--pdf",str(pdfpath),"--page","1","--quote","NFKB1","--output",str(ev2)])
        assert code2==2 and chartkit.load(ev2)["status"]=="fail"
        record("pdf_quote_evidence","PDF-derived literals verified against actual extracted page text")

        wrong=copy.deepcopy(actual);wrong["tables"][0]["rows"][0]["cells"]["control"]["raw"]="1.21"
        wrong["sources"][0]["kind"]="table"
        wrongaudit=chartkit.audit_sources(wrong);assert wrongaudit["status"]=="fail"
        record("raw_mismatch_rejected",wrongaudit["errors"][0])

        missing=base_spec();c=missing["tables"][0]["rows"][1]["cells"]["control"]
        c.update({"raw":"","value":None,"status":"missing"})
        out=root/"missing"/"output";work=root/"missing"/"work";sp=root/"missing"/"spec.json";sp.parent.mkdir()
        chartkit.dump(sp,missing)
        code=chartkit.main(["build","--spec",str(sp),"--output",str(out),"--work",str(work)])
        assert code==2 and chartkit.load(out/"result.json")["status"]=="partial"
        assert not (out/"figure.svg").exists()
        record("missing_not_zero","missing cell produces an honest partial result and no fabricated mark")

        # Contract initialization and exact custom-field retention.
        inp=root/"contract"/"input";inp.mkdir(parents=True)
        (inp/"case.json").write_text(json.dumps({"case_id":"SYNTHETIC-CONTRACT","output_contract":{"editable_source":[],"exports":[],"change_records":[],"custom_note":None}}),encoding="utf-8")
        (inp/"task.md").write_text("Synthetic contract test",encoding="utf-8")
        code=chartkit.main(["init","--input",str(inp),"--output",str(root/"contract"/"out"),"--work",str(root/"contract"/"work")])
        r=chartkit.load(root/"contract"/"out"/"result.json")
        assert code==0 and all(k in r for k in ["editable_source","exports","change_records","custom_note"])
        record("output_contract","all original fields retained")

        # Conservative source-preserving presentation edit.
        original=bar_out/"figure.svg";before=hashlib.sha256(original.read_bytes()).hexdigest()
        changes={"changes":[{"element_id":"title-P1","text":"Edited synthetic title","reason":"synthetic edit regression"}]}
        cp=root/"edit.json";chartkit.dump(cp,changes)
        edited=root/"edited.svg";log=root/"edit_log.json"
        code=chartkit.main(["edit-svg","--original",str(original),"--output",str(edited),"--changes",str(cp),"--log",str(log)])
        assert code==0 and hashlib.sha256(original.read_bytes()).hexdigest()==before
        assert "Edited synthetic title" in edited.read_text(encoding="utf-8")
        record("source_preserving_edit","original bytes unchanged; changed title logged")

        # Frozen-data revision diff: explicitly authorized cell versus unauthorized change.
        before_spec=root/"bar"/"spec.json";after_spec=copy.deepcopy(base_spec())
        after_spec["tables"][0]["rows"][0]["cells"]["control"].update({"raw":"1.25","value":1.25})
        after_path=root/"after.json";chartkit.dump(after_path,after_spec)
        diff_path=root/"diff.json"
        code=chartkit.main(["diff-spec","--before",str(before_spec),"--after",str(after_path),"--allow-cell","T1|R1|control","--output",str(diff_path)])
        assert code==0 and chartkit.load(diff_path)["cell_changes"][0]["authorized"] is True
        after_spec["tables"][0]["rows"][1]["cells"]["control"].update({"raw":"9.99","value":9.99})
        chartkit.dump(after_path,after_spec)
        code=chartkit.main(["diff-spec","--before",str(before_spec),"--after",str(after_path),"--allow-cell","T1|R1|control","--output",str(diff_path)])
        assert code==2 and chartkit.load(diff_path)["unauthorized_cells"]==["T1|R2|control"]
        record("authorized_data_revision","allowed and unauthorized cell changes are distinguished")

        # A real SVG renderer is used when present; no fallback placeholder is allowed.
        export_dir=root/"edited_exports"
        code=chartkit.main(["export-svg","--svg",str(edited),"--output",str(export_dir),"--stem","edited","--formats","png,pdf","--dpi","72"])
        if code==0:
            assert (export_dir/"edited.png").is_file() and (export_dir/"edited.pdf").is_file()
            record("edited_svg_real_export",chartkit.load(export_dir/"export_checks.json")["renderer"]["name"])
        else:
            failure=chartkit.load(export_dir/"export_checks.json")
            assert failure["status"]=="fail" and not (export_dir/"edited.png").exists()
            record("renderer_absence_is_honest",failure.get("error","recorded failure"))

        finalout=root/"final_edit";finalout.mkdir()
        (finalout/"edited.svg").write_bytes(edited.read_bytes())
        code=chartkit.main(["finalize-edit","--output",str(finalout),"--work",str(root/"contract"/"work"),
                            "--stem","edited","--original",str(original),"--change-log",str(log),
                            "--export-checks",str(export_dir/"export_checks.json")])
        assert code==2 and chartkit.load(finalout/"result.json")["status"]=="partial"
        record("edit_requires_visual_review","finalization remains partial without an actual visual review")

        # Build-then-edit must preserve the complete generation evidence chain as well as the edit.
        combined_out=root/"contract"/"out";combined_work=root/"contract"/"work"
        combined=base_spec();combined["case_id"]="SYNTHETIC-CONTRACT"
        combined_spec=root/"contract"/"combined_spec.json";chartkit.dump(combined_spec,combined)
        code=chartkit.main(["build","--spec",str(combined_spec),"--output",str(combined_out),"--work",str(combined_work)])
        generated=chartkit.load(combined_out/"result.json")
        assert code==2 and generated["status"]=="partial" and generated["evidence"]
        combined_original=combined_out/"figure.svg";original_hash=hashlib.sha256(combined_original.read_bytes()).hexdigest()
        combined_changes=root/"contract"/"edit.json"
        chartkit.dump(combined_changes,{"changes":[{"element_id":"title-P1","text":"Combined synthetic edit","reason":"combined evidence regression"}]})
        code=chartkit.main(["edit-svg","--original",str(combined_original),"--output",str(combined_out/"edited.svg"),
                            "--changes",str(combined_changes),"--log",str(combined_out/"change_log.json")])
        assert code==0 and hashlib.sha256(combined_original.read_bytes()).hexdigest()==original_hash
        chartkit.main(["export-svg","--svg",str(combined_out/"edited.svg"),"--output",str(combined_out),
                       "--stem","edited","--formats","png,pdf","--dpi","72","--report",str(combined_out/"edit_export_checks.json")])
        if (combined_out/"edited.png").is_file():
            review_code=chartkit.main(["review","--output",str(combined_out),"--stem","edited","--status","fail",
                                       "--notes","Synthetic negative-path test only; no visual approval is asserted."])
            assert review_code==0 and (combined_out/"review_edited.json").is_file()
            assert not (combined_out/"review.json").exists(),"edited review must not overwrite the original figure review"
            assert chartkit.check_visual_review(combined_out,"edited")["path"].endswith("review_edited.json")
        code=chartkit.main(["finalize-edit","--output",str(combined_out),"--work",str(combined_work),"--stem","edited",
                            "--original",str(combined_original),"--change-log",str(combined_out/"change_log.json"),
                            "--export-checks",str(combined_out/"edit_export_checks.json")])
        final=chartkit.load(combined_out/"result.json")
        assert code==2 and final["status"]=="partial"
        assert len(final["evidence"])==len(generated["evidence"])+1
        assert final["evidence"][-1]["kind"]=="source_preserving_svg_edit"
        assert final["custom_note"] is None and final["editable_source"]==["figure.svg","edited.svg"]
        assert [x.get("operation") for x in final["change_records"]]==["build",None]
        assert final["change_records"][1]["attribute"]=="text_content"
        assert "previous_change_log" in chartkit.load(combined_out/"change_log.json")
        record("combined_build_edit_evidence","generation mappings and edit records coexist; original and edited SVGs both remain addressable")

    summary={"status":"pass","test_count":len(RESULTS),"results":RESULTS,
             "scope":"Synthetic structural regression only. No official case was accessed; no visual approval or score is claimed."}
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
