#!/usr/bin/env python3
"""Produce page-level text/notes/order/raw-part diffs between two PPTX files."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import sys
import zipfile
from pathlib import Path
from typing import Any

from pptx import Presentation


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hash(path: Path) -> str:
    return digest_bytes(path.read_bytes())


def slide_data(deck: Path) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
    prs = Presentation(str(deck))
    slides = []
    for position, slide in enumerate(prs.slides, 1):
        part = str(slide.part.partname).lstrip("/")
        shapes = [{"name": shape.name,
                   "text": shape.text if getattr(shape, "has_text_frame", False) else ""}
                  for shape in slide.shapes]
        notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        slides.append({"part": part, "position": position, "layout": slide.slide_layout.name,
                       "title": slide.shapes.title.text if slide.shapes.title else "",
                       "shapes": shapes, "notes": notes,
                       "text": "\n".join(item["text"] for item in shapes if item["text"])})
    with zipfile.ZipFile(deck) as archive:
        raw = {name: archive.read(name) for name in archive.namelist()
               if name.startswith(("ppt/slides/", "ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/"))}
    return slides, raw


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expect-unchanged", type=Path,
                        help="JSON list of original one-based slide positions that must have raw-identical slide XML")
    args = parser.parse_args()
    try:
        before_path, after_path = args.before.resolve(), args.after.resolve()
        before, before_raw = slide_data(before_path)
        after, after_raw = slide_data(after_path)
        before_by_part = {item["part"]: item for item in before}
        after_by_part = {item["part"]: item for item in after}
        records = []
        for part in sorted(set(before_by_part) | set(after_by_part)):
            old, new = before_by_part.get(part), after_by_part.get(part)
            if old and not new:
                status = "removed"
            elif new and not old:
                status = "added"
            elif old and new:
                raw_same = before_raw.get(part) == after_raw.get(part)
                if old["position"] != new["position"] and raw_same:
                    status = "moved"
                elif raw_same:
                    status = "unchanged"
                else:
                    status = "changed"
            else:
                continue
            old_text = old["text"] if old else ""
            new_text = new["text"] if new else ""
            old_notes = old["notes"] if old else ""
            new_notes = new["notes"] if new else ""
            text_diff = "\n".join(difflib.unified_diff(
                old_text.splitlines(), new_text.splitlines(), fromfile="before", tofile="after", lineterm=""))
            notes_diff = "\n".join(difflib.unified_diff(
                old_notes.splitlines(), new_notes.splitlines(), fromfile="before-notes", tofile="after-notes", lineterm=""))
            records.append({"part": part, "status": status,
                            "before_position": old["position"] if old else None,
                            "after_position": new["position"] if new else None,
                            "before_title": old["title"] if old else None,
                            "after_title": new["title"] if new else None,
                            "before_layout": old["layout"] if old else None,
                            "after_layout": new["layout"] if new else None,
                            "raw_sha_before": digest_bytes(before_raw[part]) if part in before_raw else None,
                            "raw_sha_after": digest_bytes(after_raw[part]) if part in after_raw else None,
                            "text_diff": text_diff, "notes_diff": notes_diff})
        protected_before = {name: value for name, value in before_raw.items()
                            if name.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/"))}
        protected_changes = [{"part": name,
                              "before_sha256": digest_bytes(value),
                              "after_sha256": digest_bytes(after_raw[name]) if name in after_raw else None}
                             for name, value in sorted(protected_before.items())
                             if name not in after_raw or after_raw[name] != value]
        failures = []
        if args.expect_unchanged:
            expected = json.loads(args.expect_unchanged.read_text(encoding="utf-8"))
            for position in expected:
                if position < 1 or position > len(before):
                    failures.append(f"Expected-unchanged original slide {position} does not exist")
                    continue
                part = before[position - 1]["part"]
                if part not in after_raw or before_raw.get(part) != after_raw.get(part):
                    failures.append(f"Original slide {position} ({part}) is not raw-identical")
        payload = {"before": str(before_path), "before_sha256": file_hash(before_path),
                   "after": str(after_path), "after_sha256": file_hash(after_path),
                   "before_slide_count": len(before), "after_slide_count": len(after),
                   "slides": records, "master_layout_theme_changes": protected_changes,
                   "preservation_failures": failures}
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        markdown = [f"# Slide diff", "", f"- Before: `{before_path}`", f"- After: `{after_path}`",
                    f"- Slides: {len(before)} → {len(after)}",
                    f"- Master/layout/theme changed parts: {len(protected_changes)}", ""]
        counts: dict[str, int] = {}
        for record in records:
            counts[record["status"]] = counts.get(record["status"], 0) + 1
        markdown.append("- Page statuses: " + ", ".join(f"{key}={value}" for key, value in sorted(counts.items())))
        for record in records:
            if record["status"] == "unchanged":
                continue
            markdown.extend(["", f"## {record['part']} — {record['status']}", "",
                             f"Positions: {record['before_position']} → {record['after_position']}", ""])
            if record["text_diff"]:
                markdown.extend(["```diff", record["text_diff"], "```"])
            if record["notes_diff"]:
                markdown.extend(["", "Notes:", "", "```diff", record["notes_diff"], "```"])
        markdown_path = args.out.with_suffix(".md")
        markdown_path.write_text("\n".join(markdown) + "\n", encoding="utf-8")
        print(json.dumps({"status": "diff_failed" if failures else "diffed",
                          "page_statuses": counts, "master_layout_theme_changes": len(protected_changes),
                          "preservation_failures": failures, "json": str(args.out),
                          "markdown": str(markdown_path)}, indent=2))
        return 1 if failures else 0
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
