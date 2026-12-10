#!/usr/bin/env python3
"""export_svg.py - export the editable SVG master to a 300-dpi PNG and a PDF,
then run journal-compliance checks on every artifact.

Backend degradation chain (every failure is recorded, never silently skipped):

  PNG : cairosvg -> rsvg-convert -> inkscape -> chromium/chrome/edge headless
        -> model-based PIL re-render (needs --model; guaranteed when present)
  PDF : cairosvg -> inkscape -> chromium/chrome/edge print-to-pdf
        -> matplotlib vector re-render (needs --model) -> PIL raster PDF

Compliance checks:
  PNG : >= requested dpi (within 5%), RGB (no alpha), white background,
        non-empty
  PDF : %PDF header, MediaBox matches the figure aspect ratio, embedded font
        resources present (vector) or raster note (honest fallback)

Usage:
  python export_svg.py figure.svg -o outdir [--pdf] [--dpi 300]
      [--model model.json] [--skill-root /skills/weekly-skill] [--eps]

Exit: 0 = at least PNG exported and checks pass or warn;
      1 = exported but a compliance check failed;
      2 = nothing exported.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fig_lib import find_fonts, fmt_float  # noqa: E402


def local(el):
    t = el.tag
    return t.split("}")[-1] if isinstance(t, str) else ""


def svg_size(svg_path):
    root = ET.parse(svg_path).getroot()
    vb = [float(v) for v in (root.get("viewBox") or "").split()]
    w = root.get("width")
    h = root.get("height")
    if len(vb) == 4:
        vw, vh = vb[2], vb[3]
    else:
        vw = vh = None
    phys_mm = None
    if isinstance(w, str) and w.endswith("mm"):
        try:
            phys_mm = float(w[:-2])
        except ValueError:
            pass
    return vw, vh, phys_mm


def run(cmd, timeout=180, cwd=None):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=cwd)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, b"", b"tool not found"
    except subprocess.TimeoutExpired:
        return 124, b"", b"timeout"


def find_browser():
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        p = shutil.which(name)
        if p:
            return name, p
    for cand in (
        "/opt/google/chrome/chrome",
        "/usr/bin/microsoft-edge",
        "/opt/microsoft/msedge/msedge",
    ):
        if os.path.exists(cand):
            return os.path.basename(cand), cand
    return None, None


def png_via_browser(svg_path, out_png, width_px, height_px):
    name, exe = find_browser()
    if not exe:
        return 127, "no browser found"
    html = ('<html><body style="margin:0"><img src="file://%s" '
            'style="width:%dpx;height:%dpx"/></body></html>'
            % (svg_path, int(width_px), int(height_px)))
    tmpdir = tempfile.mkdtemp(prefix="exp-")
    html_path = os.path.join(tmpdir, "wrap.html")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(html)
    cmd = [exe, "--headless", "--disable-gpu", "--no-sandbox",
           "--hide-scrollbars", "--force-device-scale-factor=1",
           "--window-size=%d,%d" % (int(width_px), int(height_px)),
           "--screenshot=%s" % out_png, html_path]
    code, _, err = run(cmd, timeout=240)
    if code == 0 and os.path.exists(out_png):
        return 0, "browser %s" % name
    return code, (err.decode("utf-8", "replace")[-300:] or "browser failed")


def pdf_via_browser(svg_path, out_pdf):
    name, exe = find_browser()
    if not exe:
        return 127, "no browser found"
    vw, vh, phys = svg_size(svg_path)
    wmm = phys or (vw / 96.0 * 25.4 if vw else 210.0)
    hmm = vh / vw * wmm if (vw and vh) else wmm
    html = ('<html><body style="margin:0"><img src="file://%s" '
            'style="width:%dmm;height:%dmm"/></body></html>'
            % (svg_path, int(wmm), int(hmm)))
    tmpdir = tempfile.mkdtemp(prefix="exp-")
    html_path = os.path.join(tmpdir, "wrap.html")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(html)
    code, _, err = run([exe, "--headless", "--disable-gpu", "--no-sandbox",
                        "--print-to-pdf=%s" % out_pdf, html_path], timeout=240)
    if code == 0 and os.path.exists(out_pdf):
        return 0, "browser %s print-to-pdf" % name
    return code, (err.decode("utf-8", "replace")[-300:] or "browser failed")


def png_via_cairo(svg_path, out_png, width_px, height_px, dpi):
    try:
        import cairosvg
    except Exception:
        return 127, "cairosvg not importable"
    try:
        cairosvg.svg2png(url=svg_path, write_to=out_png,
                         output_width=int(width_px), output_height=int(height_px),
                         background_color="white", dpi=dpi)
        return 0, "cairosvg"
    except Exception as e:
        return 1, str(e)[:300]


def pdf_via_cairo(svg_path, out_pdf):
    try:
        import cairosvg
    except Exception:
        return 127, "cairosvg not importable"
    try:
        cairosvg.svg2pdf(url=svg_path, write_to=out_pdf)
        return 0, "cairosvg"
    except Exception as e:
        return 1, str(e)[:300]


def png_via_rsvg(svg_path, out_png, width_px):
    exe = shutil.which("rsvg-convert")
    if not exe:
        return 127, "rsvg-convert not found"
    code, _, err = run([exe, "-w", str(int(width_px)), "-b", "white",
                        "-o", out_png, svg_path])
    if code == 0 and os.path.exists(out_png):
        return 0, "rsvg-convert"
    return code, err.decode("utf-8", "replace")[-300:]


def via_inkscape(svg_path, out_png, width_px, dpi, pdf=False):
    exe = shutil.which("inkscape")
    if not exe:
        return 127, "inkscape not found"
    if pdf:
        code, _, err = run([exe, "--export-type=pdf", "--export-filename", out_png, svg_path])
        if code == 0 and os.path.exists(out_png):
            return 0, "inkscape"
    else:
        code, _, err = run([exe, "--export-type=png", "--export-filename", out_png,
                            "-w", str(int(width_px)), "-b", "white", svg_path])
        if code == 0 and os.path.exists(out_png):
            return 0, "inkscape"
    return code, err.decode("utf-8", "replace")[-300:]


def pil_render(model_path, skill_root, scale, out_png, out_pdf=None):
    """Re-render the model with the same code the figure came from."""
    if not model_path or not os.path.exists(model_path):
        return 127, "no model file for PIL re-render"
    try:
        with open(model_path, "r", encoding="utf-8") as fh:
            model = json.load(fh)
        if model.get("chart_type"):
            from make_chart import render as render_chart
            dw, _ = render_chart(model, skill_root)
        else:
            from make_schematic import render as render_schem
            dw, _ = render_schem(model, skill_root)
        img = dw.to_pil(scale, find_fonts())
        if img is None:
            return 1, "PIL unavailable"
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.save(out_png, "PNG")
        return 0, "model-based PIL re-render"
    except Exception as e:
        return 1, str(e)[:300]


def pil_raster_pdf(png_path, out_pdf, width_mm):
    """Embed the 300-dpi PNG into a PDF page of the correct physical size."""
    try:
        from PIL import Image
        img = Image.open(png_path)
        dpi = img.size[0] / max(width_mm / 25.4, 1e-9)
        img.save(out_pdf, "PDF", resolution=dpi)
        return 0, "PIL raster PDF (300 dpi PNG embedded)"
    except Exception as e:
        return 1, str(e)[:300]


def mpl_vector_pdf(model_path, skill_root, out_pdf, fmt="pdf"):
    """Vector PDF via matplotlib re-render of the drawing model."""
    if not model_path or not os.path.exists(model_path):
        return 127, "no model file for matplotlib re-render"
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle, Polygon as MPoly
        import numpy as np
        from fig_lib import find_fonts
        fonts = find_fonts()
        from matplotlib import font_manager
        if fonts["cjk"]:
            try:
                font_manager.fontManager.addfont(fonts["cjk"][0][0])
            except Exception:
                pass
        cjk_names = sorted({f.name for f in font_manager.fontManager.ttflist
                            if "CJK" in f.name and f.name.startswith("Noto Sans")})
        fam = (["Noto Sans CJK JP"] if "Noto Sans CJK JP" in cjk_names else
               cjk_names[:1]) + ["DejaVu Sans", "sans-serif"]
        with open(model_path, "r", encoding="utf-8") as fh:
            model = json.load(fh)
        if model.get("chart_type"):
            from make_chart import render as render_chart
            dw, _ = render_chart(model, skill_root)
        else:
            from make_schematic import render as render_schem
            dw, _ = render_schem(model, skill_root)
        w_in = dw.width / 96.0
        h_in = dw.height / 96.0
        fig = plt.figure(figsize=(w_in, h_in), dpi=96)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, dw.width)
        ax.set_ylim(dw.height, 0)
        ax.axis("off")
        rc = {"font.family": fam}
        plt.rcParams.update(rc)
        for it in dw.items:
            k = it["kind"]
            if k == "rect":
                ax.add_patch(Rectangle((it["x"], it["y"]), it["w"], it["h"],
                                       fc=it["fill"] or "none",
                                       ec=it["stroke"] or "none",
                                       lw=it["sw"]))
            elif k == "line":
                xs = [p[0] for p in it["pts"]]
                ys = [p[1] for p in it["pts"]]
                ax.plot(xs, ys, color=it["stroke"], lw=it["sw"],
                        linestyle="--" if it.get("dash") else "-")
            elif k == "polygon":
                ax.add_patch(MPoly(it["pts"], closed=True, fc=it["fill"], ec="none"))
            elif k == "text":
                ax.text(it["x"], it["y"], it["s"],
                        fontsize=it["size"], color=it["fill"],
                        ha={"middle": "center", "end": "right"}.get(it["anchor"], "left"),
                        va="center",
                        fontweight="bold" if it.get("weight") == "bold" else "normal",
                        rotation=it.get("rotate") or 0)
        fig.savefig(out_pdf, format=fmt)
        plt.close(fig)
        return 0, "matplotlib vector %s" % fmt.upper()
    except Exception as e:
        return 1, str(e)[:300]


def check_png(path, dpi, expected_w=None, expected_h=None):
    checks = []
    try:
        from PIL import Image
        img = Image.open(path)
        w, h = img.size
        mode = img.mode
        checks.append({"check": "readable", "ok": True,
                       "detail": "%dx%d %s" % (w, h, mode)})
        checks.append({"check": "no_alpha", "ok": mode in ("RGB", "L", "P"),
                       "detail": mode})
        rgb = img.convert("RGB")
        corners = [rgb.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
        white_bg = all(sum(c) >= 720 for c in corners)
        checks.append({"check": "white_background", "ok": white_bg,
                       "detail": "corners %s" % (corners,)})
        if expected_w:
            ok = abs(w - expected_w) / expected_w <= 0.05
            checks.append({"check": "target_resolution", "ok": ok,
                           "detail": "%d vs expected %d px" % (w, expected_w)})
        return checks
    except Exception as e:
        return [{"check": "readable", "ok": False, "detail": str(e)[:200]}]


def check_pdf(path, expected_aspect=None):
    checks = []
    try:
        with open(path, "rb") as fh:
            head = fh.read(2048)
        body = open(path, "rb").read()
        checks.append({"check": "pdf_header", "ok": head.startswith(b"%PDF"),
                       "detail": head[:8].decode("latin1", "replace")})
        mediabox = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", body)
        if mediabox:
            vals = [float(x) for x in mediabox.groups()]
            w, h = vals[2] - vals[0], vals[3] - vals[1]
            aspect = w / max(h, 1e-9)
            checks.append({"check": "page_size", "ok": True,
                           "detail": "%.0fx%.0f pt (aspect %.3f)" % (w, h, aspect)})
            if expected_aspect:
                ok = abs(aspect - expected_aspect) / expected_aspect <= 0.03
                checks.append({"check": "aspect_matches_svg", "ok": ok,
                               "detail": "%.3f vs %.3f" % (aspect, expected_aspect)})
        else:
            checks.append({"check": "page_size", "ok": False, "detail": "MediaBox missing"})
        has_font = b"/Font" in body or b"/Type0" in body or b"/CIDFont" in body
        has_image = b"/Image" in body or b"/DCTDecode" in body
        checks.append({"check": "vector_text_or_raster_note",
                       "ok": has_font or has_image,
                       "detail": "fonts=%s image=%s" % (has_font, has_image)})
        return checks
    except Exception as e:
        return [{"check": "readable", "ok": False, "detail": str(e)[:200]}]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--pdf", action="store_true")
    ap.add_argument("--eps", action="store_true")
    ap.add_argument("--tiff", action="store_true")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--model", default=None)
    ap.add_argument("--skill-root", default=None)
    args = ap.parse_args()
    skill_root = args.skill_root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(args.out, exist_ok=True)

    name = os.path.splitext(os.path.basename(args.svg))[0]
    vw, vh, phys_mm = svg_size(args.svg)
    if phys_mm:
        width_px = phys_mm / 25.4 * args.dpi
    elif vw:
        width_px = vw * args.dpi / 96.0
    else:
        width_px = 2400.0
    height_px = width_px * (vh / vw) if (vw and vh) else width_px
    scale = width_px / vw if vw else args.dpi / 96.0

    report = {"svg": os.path.basename(args.svg), "dpi": args.dpi,
              "artifacts": [], "backend_failures": []}
    png_path = os.path.join(args.out, "%s_%ddpi.png" % (name, args.dpi))

    # --- PNG
    png_backends = [
        ("cairosvg", lambda: png_via_cairo(args.svg, png_path, width_px, height_px, args.dpi)),
        ("rsvg-convert", lambda: png_via_rsvg(args.svg, png_path, width_px)),
        ("inkscape", lambda: via_inkscape(args.svg, png_path, width_px, args.dpi, pdf=False)),
        ("browser", lambda: png_via_browser(args.svg, png_path, width_px, height_px)),
        ("model-PIL", lambda: pil_render(args.model, skill_root, scale, png_path)),
    ]
    png_ok, png_backend = False, None
    for bname, fn in png_backends:
        code, note = fn()
        if code == 0 and os.path.exists(png_path):
            png_ok, png_backend = True, bname
            break
        report["backend_failures"].append({"artifact": "png", "backend": bname,
                                           "code": code, "note": note})
        if os.path.exists(png_path) and code != 0:
            os.remove(png_path)

    if not png_ok:
        print(json.dumps({"ok": False, "error": "no PNG backend succeeded",
                          "report": report}))
        return 2

    png_checks = check_png(png_path, args.dpi, expected_w=int(width_px))
    report["artifacts"].append({
        "path": png_path, "format": "png", "dpi": args.dpi,
        "backend": png_backend, "size_bytes": os.path.getsize(png_path),
        "checks": png_checks,
    })

    # --- PDF
    pdf_checks = None
    pdf_backend = None
    pdf_ok = False
    pdf_path = os.path.join(args.out, name + ".pdf")
    if args.pdf:
        pdf_backends = [
            ("cairosvg", lambda: pdf_via_cairo(args.svg, pdf_path)),
            ("inkscape", lambda: via_inkscape(args.svg, pdf_path, width_px, args.dpi, pdf=True)),
            ("browser-print", lambda: pdf_via_browser(args.svg, pdf_path)),
            ("matplotlib", lambda: mpl_vector_pdf(args.model, skill_root, pdf_path)),
            ("PIL-raster", lambda: pil_raster_pdf(png_path, pdf_path, phys_mm or (vw / 96.0 * 25.4 if vw else 210.0))),
        ]
        pdf_ok, pdf_backend = False, None
        for bname, fn in pdf_backends:
            code, note = fn()
            if code == 0 and os.path.exists(pdf_path):
                pdf_ok, pdf_backend = True, bname
                break
            report["backend_failures"].append({"artifact": "pdf", "backend": bname,
                                               "code": code, "note": note})
            if os.path.exists(pdf_path) and code != 0:
                os.remove(pdf_path)
        if pdf_ok:
            aspect = (vw / vh) if (vw and vh) else None
            pdf_checks = check_pdf(pdf_path, expected_aspect=aspect)
            report["artifacts"].append({
                "path": pdf_path, "format": "pdf", "backend": pdf_backend,
                "size_bytes": os.path.getsize(pdf_path), "checks": pdf_checks,
            })
        else:
            report["artifacts"].append({"path": None, "format": "pdf", "backend": None,
                                        "checks": None,
                                        "note": "all PDF backends failed; see backend_failures"})

    # --- EPS (chain: cairosvg -> matplotlib re-render)
    if args.eps:
        eps_path = os.path.join(args.out, name + ".eps")

        def eps_via_cairo():
            try:
                import cairosvg
            except Exception:
                return 127, "cairosvg not importable"
            try:
                cairosvg.svg2eps(url=args.svg, write_to=eps_path)
                return 0, "cairosvg EPS"
            except Exception as e:
                return 1, str(e)[:200]

        eps_backends = [
            ("cairosvg", eps_via_cairo),
            ("matplotlib", lambda: mpl_vector_pdf(args.model, skill_root, eps_path, fmt="eps")),
        ]
        eps_ok, eps_backend = False, None
        for bname, fn in eps_backends:
            code, note = fn()
            if code == 0 and os.path.exists(eps_path):
                eps_ok, eps_backend = True, bname
                break
            report["backend_failures"].append({"artifact": "eps", "backend": bname,
                                               "code": code, "note": note})
            if os.path.exists(eps_path) and code != 0:
                os.remove(eps_path)
        if eps_ok:
            report["artifacts"].append({"path": eps_path, "format": "eps",
                                        "backend": eps_backend,
                                        "size_bytes": os.path.getsize(eps_path)})

    # --- TIFF (from the verified 300-dpi PNG, dpi metadata preserved)
    if args.tiff:
        tiff_path = os.path.join(args.out, "%s_%ddpi.tiff" % (name, args.dpi))

        def tiff_via_pil():
            try:
                from PIL import Image
            except Exception:
                return 127, "PIL not importable"
            try:
                img = Image.open(png_path)
                img.save(tiff_path, dpi=(args.dpi, args.dpi), compression="tiff_lzw")
                return 0, "PIL TIFF"
            except Exception as e:
                return 1, str(e)[:200]

        code, note = tiff_via_pil()
        if code == 0 and os.path.exists(tiff_path):
            report["artifacts"].append({"path": tiff_path, "format": "tiff",
                                        "dpi": args.dpi, "backend": "PIL",
                                        "size_bytes": os.path.getsize(tiff_path)})
        else:
            report["backend_failures"].append({"artifact": "tiff", "backend": "PIL",
                                               "code": code, "note": note})

    with open(os.path.join(args.out, "export_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)

    failed_checks = [c for a in report["artifacts"] if a.get("checks")
                     for c in a["checks"] if not c.get("ok")]
    print(json.dumps({"ok": True, "png": png_ok, "pdf": bool(args.pdf and pdf_ok),
                      "backend": png_backend, "failed_checks": len(failed_checks),
                      "report": os.path.join(args.out, "export_report.json")}))
    return 1 if failed_checks else 0


if __name__ == "__main__":
    sys.exit(main())
