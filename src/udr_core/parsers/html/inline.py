# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Inline conversion: DOM nodes -> (plain text, TextRuns).

Whitespace is collapsed the way browsers do for normal flow content
(runs of whitespace become one space); ``<pre>`` is handled at block
level so inline code keeps literal text. Unknown inline elements are
traversed transparently so their text is preserved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from udr_core.models.inline import TextRun
from udr_core.parsers.html.dom import DROP_TAGS, Node

_WS_RE = re.compile(r"\s+")

_BOLD_TAGS = frozenset({"strong", "b"})
_ITALIC_TAGS = frozenset({"em", "i"})
_STRIKE_TAGS = frozenset({"del", "s", "strike"})
_SKIP_TAGS = DROP_TAGS | frozenset({"head", "title", "meta", "link", "base"})


@dataclass
class _Style:
    bold: bool = False
    italic: bool = False
    strike: bool = False
    code: bool = False
    link: tuple[str, str | None] | None = None


@dataclass
class _Builder:
    style: _Style = field(default_factory=_Style)
    text: str = ""
    runs: list[TextRun] = field(default_factory=list)
    base_url: str | None = None

    def flush(self) -> None:
        if not self.text:
            return
        style = self.style
        self.runs.append(
            TextRun(
                text=self.text,
                bold=style.bold,
                italic=style.italic,
                code=style.code,
                strike=style.strike,
                link=style.link[0] if style.link else None,
                link_title=style.link[1] if style.link else None,
            )
        )
        self.text = ""

    def emit(self, run: TextRun) -> None:
        self.flush()
        self.runs.append(run)

    def append(self, text: str) -> None:
        self.text += text


def inline_content(
    node: Node, *, base_url: str | None = None
) -> tuple[str, list[TextRun] | None]:
    """Convert a node's inline content to ``(plain_text, runs)``.

    ``runs`` is ``None`` for unformatted content. Block-level descendants
    are traversed transparently so their text is not lost.
    """
    builder = _Builder(base_url=base_url)
    for child in node.children:
        _walk(child, builder)
    builder.flush()
    _normalize(builder.runs)
    plain = "".join(run.text for run in builder.runs)
    if all(
        not run.bold
        and not run.italic
        and not run.code
        and not run.strike
        and run.link is None
        and run.footnote is None
        and run.image is None
        for run in builder.runs
    ):
        return plain, None
    return plain, builder.runs or None


def _normalize(runs: list[TextRun]) -> None:
    """Trim edge whitespace and merge adjacent identical-style runs."""
    if not runs:
        return
    # Trim leading whitespace of the first text-bearing run and trailing of
    # the last, then drop runs that became empty.
    for index, run in enumerate(runs):
        if index == 0:
            run.text = run.text.lstrip()
        if index == len(runs) - 1:
            run.text = run.text.rstrip()
    merged: list[TextRun] = []
    for run in runs:
        if not run.text and run.image is None and run.footnote is None:
            continue
        prev = merged[-1] if merged else None
        if (
            prev is not None
            and prev.text
            and not prev.image
            and not prev.footnote
            and not run.image
            and not run.footnote
            and (prev.bold, prev.italic, prev.code, prev.strike, prev.link,
                 prev.link_title)
            == (run.bold, run.italic, run.code, run.strike, run.link,
                run.link_title)
        ):
            prev.text += run.text
            continue
        merged.append(run)
    runs[:] = merged


def _walk(node: Node | str, builder: _Builder) -> None:
    if isinstance(node, str):
        collapsed = _WS_RE.sub(" ", node)
        if collapsed:
            builder.append(collapsed)
        return
    tag = node.tag
    if tag in _SKIP_TAGS:
        return
    if tag == "br":
        builder.flush()
        builder.append("\n")
        return
    if tag == "wbr":
        return
    if tag == "img":
        src = _resolve(node.attr("src") or "", builder.base_url)
        if not src:
            # No usable source: keep the alt text as plain content.
            builder.append(node.attr("alt") or "")
            return
        style = builder.style
        builder.emit(
            TextRun(
                text=node.attr("alt") or "",
                image=src,
                image_alt=node.attr("alt") or None,
                bold=style.bold,
                italic=style.italic,
                strike=style.strike,
                code=style.code,
                link=style.link[0] if style.link else None,
                link_title=style.link[1] if style.link else None,
            )
        )
        return
    if tag == "input":
        # Only checkboxes inside list items matter; handled at block level.
        return
    if tag == "hr":
        builder.append(" ")
        return

    child_style = _child_style(tag, node, builder)
    if child_style is None:
        # Transparent element: recurse without style change.
        for child in node.children:
            _walk(child, builder)
        return
    previous = builder.style
    builder.flush()
    builder.style = child_style
    for child in node.children:
        _walk(child, builder)
    builder.flush()
    builder.style = previous


def _child_style(tag: str, node: Node, builder: _Builder) -> _Style | None:
    style = builder.style
    if tag in _BOLD_TAGS:
        return _Style(
            bold=True,
            italic=style.italic,
            strike=style.strike,
            code=style.code,
            link=style.link,
        )
    if tag in _ITALIC_TAGS:
        return _Style(
            bold=style.bold,
            italic=True,
            strike=style.strike,
            code=style.code,
            link=style.link,
        )
    if tag in _STRIKE_TAGS:
        return _Style(
            bold=style.bold,
            italic=style.italic,
            strike=True,
            code=style.code,
            link=style.link,
        )
    if tag == "code":
        return _Style(
            bold=style.bold,
            italic=style.italic,
            strike=style.strike,
            code=True,
            link=style.link,
        )
    if tag == "a":
        href = node.attr("href")
        if href is None:
            return None
        resolved = _resolve(href, builder.base_url)
        if _unsafe_link_scheme(resolved):
            return None
        return _Style(
            bold=style.bold,
            italic=style.italic,
            strike=style.strike,
            code=style.code,
            link=(resolved, node.attr("title")),
        )
    return None


_UNSAFE_LINK_SCHEMES = ("javascript:", "vbscript:", "data:")
_CONTROL_RE = re.compile(r"[\x00-\x20\x7f]")


def _unsafe_link_scheme(url: str) -> bool:
    """True for link targets that must never become clickable markup.

    Browsers ignore ASCII whitespace and control characters inside URL
    schemes, so ``java\\tscript:`` is as dangerous as ``javascript:``.
    """
    head = _CONTROL_RE.sub("", url.lower())
    return head.startswith(_UNSAFE_LINK_SCHEMES)


def _resolve(url: str, base_url: str | None) -> str:
    url = url.strip()
    if not url:
        return url
    if base_url and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url):
        return urljoin(base_url, url)
    return url


def has_meaningful_content(text: str) -> bool:
    return bool(text.strip())


def plain_text_of(node: Node) -> str:
    """Whitespace-collapsed text content of a node (for captions/titles)."""
    text, _runs = inline_content(node)
    return text.strip()
