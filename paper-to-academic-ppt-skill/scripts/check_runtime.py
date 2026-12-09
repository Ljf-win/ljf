#!/usr/bin/env python3
"""Report declared resources and real dependencies; do not invent installed state."""
from __future__ import annotations

import argparse
import importlib
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", default="/input")
    parser.add_argument("--out")
    args = parser.parse_args()
    packages = {}
    for module, distribution in (("pptx", "python-pptx"), ("fitz", "pymupdf"), ("PIL", "Pillow")):
        try:
            loaded = importlib.import_module(module)
            packages[distribution] = {"available": True, "version": getattr(loaded, "__version__", "unknown")}
        except Exception as exc:
            packages[distribution] = {"available": False, "error": f"{type(exc).__name__}: {exc}"}
    tools = {}
    for name in ("soffice", "libreoffice", "pdftotext", "pdftoppm", "tesseract", "fc-match", "fc-list"):
        tools[name] = shutil.which(name)
    resource_candidates = [
        Path(args.input_dir) / "environment" / "resources.yaml",
        Path(args.input_dir) / "resources.yaml",
        Path("/app/environment/resources.yaml"),
    ]
    resource_file = next((path for path in resource_candidates if path.is_file()), None)
    resource_summary = None
    if resource_file:
        resource_summary = {"path": str(resource_file), "sha256": __import__("hashlib").sha256(resource_file.read_bytes()).hexdigest()}
        try:
            import yaml
            content = yaml.safe_load(resource_file.read_text(encoding="utf-8"))
            resource_summary["resources"] = content.get("resources") if isinstance(content, dict) else None
        except Exception as exc:
            resource_summary["parse_error"] = f"{type(exc).__name__}: {exc}"
    office_version = None
    if tools["soffice"] or tools["libreoffice"]:
        completed = subprocess.run([tools["soffice"] or tools["libreoffice"], "--version"], capture_output=True, text=True, check=False)
        office_version = completed.stdout.strip()
    missing = [name for name, status in packages.items() if not status["available"]]
    result = {
        "status": "ready" if not missing else "dependencies_missing",
        "python": platform.python_version(), "packages": packages, "executables": tools,
        "office_version": office_version, "declared_resources": resource_summary,
        "python_skills_home": str(Path(sys.executable).parent),
        "install_if_missing": "python3 -m pip install python-pptx==1.0.2 pymupdf==1.26.7",
        "notes": [
            "A missing renderer/OCR/font is recorded as a limitation, not reported as successful execution.",
            "If installation/network is unavailable, salvage an honest partial result and identify exactly what was not produced.",
        ],
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
