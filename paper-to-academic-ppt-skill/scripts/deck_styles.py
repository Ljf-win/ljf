#!/usr/bin/env python3
"""Conservative font-size inheritance from real slide/master OOXML."""
from __future__ import annotations

from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.oxml.ns import qn


def _size_from_paragraph_properties(parent, level: int = 1):
    if parent is None:
        return None
    for candidate_level in (level, 1):
        props = parent.find(qn(f"a:lvl{candidate_level}pPr"))
        if props is None:
            continue
        default = props.find(qn("a:defRPr"))
        if default is not None and default.get("sz"):
            return int(default.get("sz")) / 100.0
    return None


def _same_placeholder(placeholders, index):
    for shape in placeholders:
        if shape.placeholder_format.idx == index:
            return shape
    return None


def inherited_font_size_pt(slide, shape, paragraph=None, default: float = 20.0) -> float:
    """Resolve direct, layout-list, master-list and master text-style font size.

    This is a bounded OOXML lookup, not a font-render engine. Actual PDF/PNG review
    remains necessary because themes and renderer substitution affect final glyphs.
    """
    paragraphs = shape.text_frame.paragraphs if getattr(shape, "has_text_frame", False) else []
    paragraph = paragraph or (paragraphs[0] if paragraphs else None)
    if paragraph is not None:
        for run in paragraph.runs:
            if run.font.size:
                return run.font.size.pt
        if paragraph.font.size:
            return paragraph.font.size.pt
    level = (paragraph.level + 1) if paragraph is not None else 1
    if getattr(shape, "has_text_frame", False):
        list_style = shape.text_frame._txBody.find(qn("a:lstStyle"))
        size = _size_from_paragraph_properties(list_style, level)
        if size:
            return size
    placeholder_type = None
    if getattr(shape, "is_placeholder", False):
        placeholder_type = shape.placeholder_format.type
        index = shape.placeholder_format.idx
        for owner in (slide.slide_layout, slide.slide_layout.slide_master):
            parent_shape = _same_placeholder(owner.placeholders, index)
            if parent_shape is not None and getattr(parent_shape, "has_text_frame", False):
                parent_paragraphs = parent_shape.text_frame.paragraphs
                if parent_paragraphs and parent_paragraphs[0].font.size:
                    return parent_paragraphs[0].font.size.pt
                list_style = parent_shape.text_frame._txBody.find(qn("a:lstStyle"))
                size = _size_from_paragraph_properties(list_style, level)
                if size:
                    return size
    style_name = "otherStyle"
    if placeholder_type in {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}:
        style_name = "titleStyle"
    elif placeholder_type not in {PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.SUBTITLE}:
        style_name = "bodyStyle"
    tx_styles = slide.slide_layout.slide_master.element.find(qn("p:txStyles"))
    style = tx_styles.find(qn(f"p:{style_name}")) if tx_styles is not None else None
    size = _size_from_paragraph_properties(style, level)
    return size or float(default)
