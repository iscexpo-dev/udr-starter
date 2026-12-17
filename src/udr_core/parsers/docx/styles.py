# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Paragraph/character style-name mapping for the DOCX parser.

Built-in style names are localized in real documents; ``outlineLvl``
in paragraph properties is the locale-independent signal and takes
precedence when present.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from docx.oxml.ns import qn

_HEADING_RE = re.compile(r"^heading\s+(\d+)$", re.IGNORECASE)

ParagraphRole = Literal[
    "paragraph", "title", "caption", "quote", "footnote", "other"
]

# Built-in style names (English) -> UDR text role for non-heading text.
_STYLE_ROLES: dict[str, ParagraphRole] = {
    "title": "title",
    "subtitle": "title",
    "caption": "caption",
    "quote": "quote",
    "intense quote": "quote",
    "footnote text": "footnote",
    "endnote text": "footnote",
}


def outline_level(p_pr: object) -> int | None:
    """Return ``w:outlineLvl`` (0-based) from paragraph properties."""
    if p_pr is None:
        return None
    node = p_pr.find(qn("w:outlineLvl"))  # type: ignore[attr-defined]
    if node is None:
        return None
    try:
        return int(node.get(qn("w:val"), "0")) + 1
    except ValueError:
        return None


def style_id(p_element: object) -> str | None:
    """Return the ``w:pStyle`` style id of a paragraph element."""
    p_pr = p_element.find(qn("w:pPr"))  # type: ignore[attr-defined]
    if p_pr is None:
        return None
    node = p_pr.find(qn("w:pStyle"))
    if node is None:
        return None
    value = node.get(qn("w:val"))
    return value if isinstance(value, str) else None


def heading_level_from_style(style_name: str | None) -> int | None:
    """Map a style display name like ``Heading 2`` to a level."""
    if not style_name:
        return None
    match = _HEADING_RE.match(style_name.strip())
    if match:
        level = int(match.group(1))
        return level if 1 <= level <= 9 else None
    return None


def role_from_style(style_name: str | None) -> ParagraphRole:
    """Map a style display name to a text role (non-heading styles)."""
    if not style_name:
        return "paragraph"
    return _STYLE_ROLES.get(style_name.strip().lower(), "paragraph")


@dataclass(frozen=True)
class StyleInfo:
    """Resolved facts about one ``w:style`` entry."""

    style_id: str
    name: str | None
    outline_level: int | None  # 1-based, from w:outlineLvl


class StyleMap:
    """styleId -> StyleInfo, built once from ``word/styles.xml``."""

    def __init__(self, styles_element: object | None) -> None:
        self._styles: dict[str, StyleInfo] = {}
        if styles_element is None or not hasattr(styles_element, "findall"):
            return
        for style in styles_element.findall(qn("w:style")):
            if style.get(qn("w:type")) != "paragraph":
                continue
            style_id = style.get(qn("w:styleId"))
            if not style_id:
                continue
            name = None
            name_node = style.find(qn("w:name"))
            if name_node is not None:
                name = name_node.get(qn("w:val"))
            outline = None
            p_pr = style.find(qn("w:pPr"))
            if p_pr is not None:
                outline_node = p_pr.find(qn("w:outlineLvl"))
                if outline_node is not None:
                    try:
                        outline = int(outline_node.get(qn("w:val"), "0")) + 1
                    except ValueError:
                        outline = None
            self._styles[style_id] = StyleInfo(
                style_id=style_id, name=name, outline_level=outline
            )

    def get(self, style_id: str | None) -> StyleInfo | None:
        if style_id is None:
            return None
        return self._styles.get(style_id)

    def name_of(self, style_id: str | None) -> str | None:
        info = self.get(style_id)
        return info.name if info else None


def paragraph_style(p_element: object) -> str | None:
    """Return the ``w:pStyle`` id of a paragraph element."""
    return style_id(p_element)


def paragraph_heading_level(
    p_element: object, style_map: StyleMap
) -> tuple[int | None, str | None, ParagraphRole]:
    """Resolve ``(heading_level, style_name, role)`` for a paragraph.

    ``w:outlineLvl`` (direct or via the paragraph style) wins; then the
    style display name (``Heading N``); otherwise a role mapping.
    """
    p_pr = p_element.find(qn("w:pPr"))  # type: ignore[attr-defined]
    direct = outline_level(p_pr) if p_pr is not None else None
    sid = style_id(p_element)
    info = style_map.get(sid)
    style_level = info.outline_level if info else None
    level = direct or style_level
    name = info.name if info else None
    if level is None:
        level = heading_level_from_style(name)
    if level is not None:
        return (level if 1 <= level <= 9 else None, name, "other")
    return (None, name, role_from_style(name))
