# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Inline conversion: ``w:p`` XML -> (text, TextRuns, references).

Walks the paragraph XML directly (not ``paragraph.runs``) so tracked
changes (``w:ins``/``w:del``/``w:moveFrom``/``w:moveTo``), hyperlinks,
fields, drawings, footnote/endnote references, and comment anchors are
all visible. Revision handling follows ``DocxOptions.revisions``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from docx.oxml.ns import qn

from udr_core.models.inline import TextRun
from udr_core.parsers.docx import assets
from udr_core.parsers.docx.ooxml import (
    BLIP,
    BR,
    COMMENT_REFERENCE,
    CR,
    DEL,
    DEL_TEXT,
    DOC_PR,
    DRAWING,
    ENDNOTE_REF,
    FOOTNOTE_REF,
    HYPERLINK,
    IMAGEDATA,
    INS,
    MOVE_FROM,
    MOVE_TO,
    NO_BREAK_HYPHEN,
    OBJECT,
    PICT,
    RPR,
    SDT,
    SDT_CONTENT,
    SOFT_HYPHEN,
    TAB,
    R,
    T,
    on_off,
)

if TYPE_CHECKING:
    from udr_core.parsers.docx.parser import _State

RevisionMode = Literal["accept", "reject", "preserve"]

# Character-style ids that imply direct formatting when the style
# definition cannot be resolved cheaply.
_STYLE_HINTS = {
    "strong": {"bold"},
    "emphasis": {"italic"},
    "intense": {"bold"},
    "subtle": set(),
    "quote": {"italic"},
}


@dataclass(frozen=True)
class _Style:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    code: bool = False
    link: tuple[str, str | None] | None = None
    footnote: str | None = None
    image: str | None = None
    image_alt: str | None = None

    def merge(self, other: _Style) -> _Style:
        return _Style(
            bold=self.bold or other.bold,
            italic=self.italic or other.italic,
            underline=self.underline or other.underline,
            strike=self.strike or other.strike,
            code=self.code or other.code,
            link=other.link or self.link,
            footnote=other.footnote or self.footnote,
            image=other.image or self.image,
            image_alt=other.image_alt or self.image_alt,
        )


@dataclass
class InlineResult:
    text: str
    runs: list[TextRun] | None
    page_break: bool = False
    comment_ids: list[str] = field(default_factory=list)
    unsupported: set[str] = field(default_factory=set)


@dataclass
class _Out:
    segments: list[tuple[str, _Style]] = field(default_factory=list)
    page_break: bool = False
    comment_ids: list[str] = field(default_factory=list)
    unsupported: set[str] = field(default_factory=set)


def paragraph_inline(
    paragraph: Any,
    *,
    part: Any,
    state: _State,
) -> InlineResult:
    """Convert a ``w:p`` element to text plus optional runs."""
    out = _Out()
    _walk_children(paragraph, _Style(), out, part, state)
    runs = _build_runs(out.segments)
    text = "".join(seg for seg, _style in out.segments)
    return InlineResult(
        text=text,
        runs=runs,
        page_break=out.page_break,
        comment_ids=list(out.comment_ids),
        unsupported=set(out.unsupported),
    )


def _walk_children(
    parent: Any,
    style: _Style,
    out: _Out,
    part: Any,
    state: _State,
    *,
    deleted: bool = False,
) -> None:
    for child in parent:
        _walk(child, style, out, part, state, deleted=deleted)


def _walk(
    el: Any,
    style: _Style,
    out: _Out,
    part: Any,
    state: _State,
    *,
    deleted: bool = False,
) -> None:
    tag = el.tag
    if not isinstance(tag, str):
        return
    if tag == R:
        _walk_run(el, style, out, part, state, deleted=deleted)
    elif tag == HYPERLINK:
        _walk_hyperlink(el, style, out, part, state)
    elif tag in (INS, MOVE_TO):
        if state.options.revisions != "reject":
            _walk_children(el, style, out, part, state)
    elif tag in (DEL, MOVE_FROM):
        mode = state.options.revisions
        if mode == "reject":
            _walk_children(el, style, out, part, state, deleted=True)
        elif mode == "preserve":
            struck = _Style(strike=True).merge(style)
            _walk_children(el, struck, out, part, state, deleted=True)
        # "accept" drops deleted content entirely.
    elif tag == SDT:
        content = el.find(SDT_CONTENT)
        if content is not None:
            _walk_children(content, style, out, part, state, deleted=deleted)
        else:
            _walk_children(el, style, out, part, state, deleted=deleted)
    elif tag in (qn("w:tbl"), qn("w:tr"), qn("w:tc")):
        # Block-level markup cannot nest inside w:p; ignore defensively.
        return
    elif tag in (qn("w:pPr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd"),
                 qn("w:proofErr"), qn("w:permStart"), qn("w:permEnd"),
                 qn("w:commentRangeStart"), qn("w:commentRangeEnd")):
        return
    else:
        # Transparent containers: fldSimple, smartTag, customXml, etc.
        _walk_children(el, style, out, part, state, deleted=deleted)


def _walk_hyperlink(
    el: Any, style: _Style, out: _Out, part: Any, state: _State
) -> None:
    rel_id = el.get(qn("r:id"))
    url: str | None = None
    title = el.get(qn("w:tooltip"))
    if rel_id:
        rel = part.rels.get(rel_id)
        if rel is not None:
            if rel.is_external:
                url = rel.target_ref
            else:
                state.warn(
                    "internal-hyperlink",
                    f"Hyperlink {rel_id!r} targets an internal part",
                )
        else:
            state.warn(
                "missing-relationship",
                f"Hyperlink relationship {rel_id!r} not found",
            )
    anchor = el.get(qn("w:anchor"))
    if url is None and anchor:
        url = f"#{anchor}"
    link_style = (
        _Style(link=(url, title)).merge(style)
        if url
        else style
    )
    _walk_children(el, link_style, out, part, state)


def _run_style(rpr: Any, style: _Style, rstyle_id: str | None) -> _Style:
    if rpr is None:
        return style
    new = style
    if on_off(rpr, qn("w:b")):
        new = _Style(bold=True).merge(new)
    if on_off(rpr, qn("w:i")):
        new = _Style(italic=True).merge(new)
    underline = rpr.find(qn("w:u"))
    if underline is not None:
        val = underline.get(qn("w:val"), "single")
        if val not in ("none", "0", "false", "off"):
            new = _Style(underline=True).merge(new)
    if on_off(rpr, qn("w:strike")) or on_off(rpr, qn("w:dstrike")):
        new = _Style(strike=True).merge(new)
    if on_off(rpr, qn("w:vanish")):
        pass  # hidden text: still emitted; themes decide
    vert = rpr.find(qn("w:vertAlign"))
    if vert is not None and vert.get(qn("w:val")) in ("superscript", "subscript"):
        # No TextRun field for super/subscript; keep the text, note it.
        pass
    if rstyle_id:
        hints = _STYLE_HINTS.get(rstyle_id.lower())
        if hints:
            new = _Style(
                bold="bold" in hints, italic="italic" in hints
            ).merge(new)
    return new


def _walk_run(
    run: Any,
    style: _Style,
    out: _Out,
    part: Any,
    state: _State,
    *,
    deleted: bool,
) -> None:
    rpr = run.find(RPR)
    rstyle_node = rpr.find(qn("w:rStyle")) if rpr is not None else None
    rstyle_id = (
        rstyle_node.get(qn("w:val")) if rstyle_node is not None else None
    )
    run_style = _run_style(rpr, style, rstyle_id)

    for child in run:
        tag = child.tag
        if tag == T:
            text = child.text or ""
            out.segments.append((text, run_style))
        elif tag == DEL_TEXT:
            if deleted:
                out.segments.append((child.text or "", run_style))
        elif tag == TAB:
            out.segments.append(("\t", run_style))
        elif tag == BR:
            if child.get(qn("w:type")) == "page":
                out.page_break = True
            else:
                out.segments.append(("\n", run_style))
        elif tag == CR:
            out.segments.append(("\n", run_style))
        elif tag == NO_BREAK_HYPHEN:
            out.segments.append(("-", run_style))
        elif tag == SOFT_HYPHEN:
            continue
        elif tag == FOOTNOTE_REF:
            ref_id = child.get(qn("w:id"))
            if ref_id:
                label = state.footnote_labels.get(ref_id, ref_id)
                out.segments.append(
                    (label, _Style(footnote=label).merge(run_style))
                )
        elif tag == ENDNOTE_REF:
            ref_id = child.get(qn("w:id"))
            if ref_id:
                label = state.endnote_labels.get(ref_id, ref_id)
                out.segments.append(
                    (
                        label,
                        _Style(footnote=f"endnote:{label}").merge(run_style),
                    )
                )
        elif tag == COMMENT_REFERENCE:
            ref_id = child.get(qn("w:id"))
            if ref_id:
                out.comment_ids.append(ref_id)
        elif tag in (DRAWING, PICT):
            _walk_image(child, run_style, out, part, state)
        elif tag == OBJECT:
            out.unsupported.add("ole-object")
        elif tag in (qn("w:fldChar"), qn("w:instrText"), qn("w:fldSimple")):
            if tag == qn("w:fldSimple"):
                _walk_children(child, run_style, out, part, state)
            continue
        elif tag == qn("w:sym"):
            out.unsupported.add("symbol")
        # Unknown run children are ignored (never fatal).


def _walk_image(
    container: Any, style: _Style, out: _Out, part: Any, state: _State
) -> None:
    """Find image relationship ids inside ``w:drawing``/``w:pict``."""
    rel_ids: list[str] = []
    for node in container.iter():
        if node.tag in (BLIP, IMAGEDATA):
            rel_id = node.get(qn("r:embed")) or node.get(qn("r:id"))
            if rel_id:
                rel_ids.append(rel_id)
    if not rel_ids:
        return
    alt_text = None
    for node in container.iter():
        if node.tag == DOC_PR:
            alt_text = node.get("descr") or node.get("name") or node.get("title")
            break
    for rel_id in rel_ids:
        uri = assets.resolve_image(rel_id, part.rels, state, alt_text=alt_text)
        if uri is None:
            continue
        out.segments.append(
            (alt_text or "", _Style(image=uri, image_alt=alt_text).merge(style))
        )


def _build_runs(segments: list[tuple[str, _Style]]) -> list[TextRun] | None:
    """Merge adjacent same-style segments into ``TextRun``s."""
    runs: list[TextRun] = []
    for text, style in segments:
        if not text and not (style.image or style.footnote):
            continue
        prev = runs[-1] if runs else None
        if (
            prev is not None
            and prev.text
            and not prev.image
            and not prev.footnote
            and not style.image
            and not style.footnote
            and (prev.bold, prev.italic, prev.underline, prev.code,
                 prev.strike, prev.link, prev.link_title)
            == (style.bold, style.italic, style.underline, style.code,
                style.strike,
                style.link[0] if style.link else None,
                style.link[1] if style.link else None)
        ):
            prev.text += text
            continue
        runs.append(
            TextRun(
                text=text,
                bold=style.bold,
                italic=style.italic,
                underline=style.underline,
                code=style.code,
                strike=style.strike,
                link=style.link[0] if style.link else None,
                link_title=style.link[1] if style.link else None,
                footnote=style.footnote,
                image=style.image,
                image_alt=style.image_alt,
            )
        )
    if not runs:
        return None
    if all(
        not run.bold and not run.italic and not run.underline
        and not run.code and not run.strike and run.link is None
        and run.image is None and run.footnote is None
        for run in runs
    ):
        return None
    return runs
