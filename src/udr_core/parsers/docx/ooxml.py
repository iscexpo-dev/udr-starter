# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Shared OOXML constants and helpers for the DOCX parser.

All WordprocessingML access goes through these qualified names so the
rest of the package stays readable. ``qn`` comes from python-docx.
"""

from __future__ import annotations

from typing import Any

from docx.oxml import ns as _docx_ns
from docx.oxml.ns import qn

# VML namespace is not registered by python-docx but appears in legacy
# w:pict image markup.
_docx_ns.nsmap.setdefault("v", "urn:schemas-microsoft-com:vml")

# Relationship types we care about.
RT_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
RT_HYPERLINK = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
RT_HEADER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"
RT_FOOTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer"
RT_FOOTNOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
RT_ENDNOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes"
RT_COMMENTS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"

# Tags that carry run-level or block-level meaning.
P = qn("w:p")
TBL = qn("w:tbl")
TR = qn("w:tr")
TC = qn("w:tc")
R = qn("w:r")
RPR = qn("w:rPr")
PPR = qn("w:pPr")
T = qn("w:t")
DEL_TEXT = qn("w:delText")
TAB = qn("w:tab")
BR = qn("w:br")
CR = qn("w:cr")
NO_BREAK_HYPHEN = qn("w:noBreakHyphen")
SOFT_HYPHEN = qn("w:softHyphen")
HYPERLINK = qn("w:hyperlink")
INS = qn("w:ins")
DEL = qn("w:del")
MOVE_FROM = qn("w:moveFrom")
MOVE_TO = qn("w:moveTo")
DRAWING = qn("w:drawing")
PICT = qn("w:pict")
OBJECT = qn("w:object")
FOOTNOTE_REF = qn("w:footnoteReference")
ENDNOTE_REF = qn("w:endnoteReference")
COMMENT_REFERENCE = qn("w:commentReference")
SDT = qn("w:sdt")
SDT_CONTENT = qn("w:sdtContent")
SECTION_PROPS = qn("w:sectPr")
NUM_PR = qn("w:numPr")
ILVL = qn("w:ilvl")
NUM_ID = qn("w:numId")

# DrawingML / VML image references.
BLIP = qn("a:blip")
IMAGEDATA = qn("v:imagedata")
DOC_PR = qn("wp:docPr")


def on_off(el: Any, tag: str) -> bool:
    """OOXML on-off type: ``0``/``false``/``off``/``none`` disable it."""
    node = el.find(tag)
    if node is None:
        return False
    value = node.get(qn("w:val"))
    return value not in ("0", "false", "off", "none")


def tag_local(tag: str) -> str:
    """Return the local name of a Clark-notation tag."""
    return tag.rsplit("}", 1)[-1]
