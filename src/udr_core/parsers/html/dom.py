# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Minimal DOM built on stdlib ``html.parser``.

``html.parser`` never raises on malformed markup and reports the line and
column of every tag via ``getpos()``, which gives us real source-location
provenance without a third-party dependency. The tree builder applies
practical recovery rules (auto-closing ``<p>``, ``<li>``, table cells and
rows) so real-world broken HTML still produces a usable tree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

VOID_TAGS = frozenset(
    {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }
)

# Tags whose content is raw text (handled by HTMLParser's CDATA mode).
RAW_TEXT_TAGS = frozenset({"script", "style"})

# Elements dropped entirely during conversion (never rendered as content).
DROP_TAGS = frozenset(
    {
        "script", "style", "iframe", "object", "embed", "applet",
        "template", "noscript", "svg", "math", "canvas", "portal",
    }
)

# Implied-end-tag scopes (HTML5 "has an element in scope" rules).
# Searching upward for a target stops at these boundary elements.
_SCOPE_BASE = frozenset(
    {
        "applet", "caption", "html", "table", "td", "th", "marquee",
        "object", "template", "mi", "mo", "mn", "ms", "mtext",
        "annotation-xml",
    }
)
_DEFAULT_SCOPE = _SCOPE_BASE
_LIST_SCOPE = _SCOPE_BASE | {"ol", "ul"}
_TABLE_SCOPE = _SCOPE_BASE | {"table"}
_BUTTON_SCOPE = _SCOPE_BASE | {"button"}

# Block-level tags that implicitly close an open <p>.
_P_CLOSERS = frozenset(
    {
        "address", "article", "aside", "blockquote", "details", "dialog",
        "div", "dl", "fieldset", "figcaption", "figure", "footer",
        "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hgroup",
        "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table",
        "ul", "tr", "td", "th", "tbody", "thead", "tfoot", "caption",
        "dt", "dd", "body", "html",
    }
)

# start_tag -> (tags auto-closed innermost-first, scope boundaries)
_AUTO_CLOSE: dict[str, tuple[tuple[str, ...], frozenset[str]]] = {
    "li": (("li",), _LIST_SCOPE),
    "dt": (("dt", "dd"), _DEFAULT_SCOPE),
    "dd": (("dt", "dd"), _DEFAULT_SCOPE),
    "td": (("td", "th"), _TABLE_SCOPE),
    "th": (("td", "th"), _TABLE_SCOPE),
    "tr": (("td", "th", "tr"), _TABLE_SCOPE),
    "tbody": (("td", "th", "tr", "tbody"), _TABLE_SCOPE),
    "thead": (("td", "th", "tr", "thead"), _TABLE_SCOPE),
    "tfoot": (("td", "th", "tr", "tfoot"), _TABLE_SCOPE),
    "option": (("option",), frozenset()),
    "optgroup": (("option", "optgroup"), frozenset()),
}

# end_tag -> ((tags auto-closed innermost-first, scope boundaries), ...)
_END_CLOSE: dict[str, tuple[tuple[tuple[str, ...], frozenset[str]], ...]] = {
    "li": ((("li",), _LIST_SCOPE),),
    "tr": ((("td", "th"), _TABLE_SCOPE),),
    "tbody": ((("td", "th", "tr"), _TABLE_SCOPE),),
    "thead": ((("td", "th", "tr"), _TABLE_SCOPE),),
    "tfoot": ((("td", "th", "tr"), _TABLE_SCOPE),),
    "table": (
        (("td", "th", "tr", "tbody", "thead", "tfoot", "caption"), _TABLE_SCOPE),
    ),
    "ul": ((("li",), _LIST_SCOPE),),
    "ol": ((("li",), _LIST_SCOPE),),
    "dl": ((("dt", "dd"), _DEFAULT_SCOPE),),
    "select": ((("option", "optgroup"), frozenset()),),
}


@dataclass
class Node:
    """One element or text node in the parsed tree."""

    tag: str
    attrs: dict[str, str]
    children: list[Node | str] = field(default_factory=list)
    parent: Node | None = None
    line: int = 1
    column: int = 1
    end_line: int | None = None
    self_closing: bool = False

    def attr(self, name: str) -> str | None:
        return self.attrs.get(name)

    def iter_text(self) -> str:
        parts: list[str] = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            else:
                parts.append(child.iter_text())
        return "".join(parts)

    def has_ancestor(self, tags: frozenset[str] | set[str]) -> bool:
        node = self.parent
        while node is not None:
            if node.tag in tags:
                return True
            node = node.parent
        return False


class _TreeBuilder(HTMLParser):
    """Builds a ``Node`` tree; tolerant of malformed markup."""

    def __init__(self, max_depth: int = 100) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node(tag="[document]", attrs={})
        self._stack: list[Node] = [self.root]
        self._max_depth = max_depth

    @property
    def current(self) -> Node:
        return self._stack[-1]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        line, col = self.getpos()
        self._auto_close_for_start(tag)
        if tag not in VOID_TAGS and len(self._stack) > self._max_depth:
            # Over the nesting budget: drop the element wrapper but keep
            # its content flowing into the parent.
            return
        node = Node(
            tag=tag,
            attrs={k: (v if v is not None else "") for k, v in attrs},
            parent=self.current,
            line=line,
            column=col,
        )
        self.current.children.append(node)
        if tag not in VOID_TAGS:
            self._stack.append(node)
        else:
            node.self_closing = True
            node.end_line = line

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        tag = tag.lower()
        line, col = self.getpos()
        node = Node(
            tag=tag,
            attrs={k: (v if v is not None else "") for k, v in attrs},
            parent=self.current,
            line=line,
            column=col,
            self_closing=True,
            end_line=line,
        )
        self.current.children.append(node)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        line, _col = self.getpos()
        # Close implicitly-open elements first (e.g. </p> inside <b>).
        for closers, scope in _END_CLOSE.get(tag, ()):
            for close_tag in closers:
                self._close_scoped(close_tag, line, scope)
        idx = self._find_open(tag)
        if idx is None:
            return
        while len(self._stack) > idx:
            node = self._stack.pop()
            node.end_line = line

    def handle_data(self, data: str) -> None:
        if data:
            self.current.children.append(data)

    def _find_open(self, tag: str) -> int | None:
        for idx in range(len(self._stack) - 1, 0, -1):
            if self._stack[idx].tag == tag:
                return idx
        return None

    def _close_if_open(self, tag: str, line: int) -> None:
        idx = self._find_open(tag)
        if idx is None:
            return
        while len(self._stack) > idx:
            node = self._stack.pop()
            node.end_line = line

    def _close_scoped(
        self, tag: str, line: int, boundaries: frozenset[str]
    ) -> None:
        """Close ``tag`` only if it is in scope (no boundary element above it)."""
        for idx in range(len(self._stack) - 1, 0, -1):
            node_tag = self._stack[idx].tag
            if node_tag == tag:
                while len(self._stack) > idx:
                    node = self._stack.pop()
                    node.end_line = line
                return
            if node_tag in boundaries:
                return

    def _auto_close_for_start(self, tag: str) -> None:
        line, _col = self.getpos()
        # An open <p> is closed by any block-level start tag.
        if tag in _P_CLOSERS:
            self._close_scoped("p", line, _BUTTON_SCOPE)
        spec = _AUTO_CLOSE.get(tag)
        if spec is not None:
            closers, scope = spec
            for close_tag in closers:
                self._close_scoped(close_tag, line, scope)


def parse_html(source: str, *, max_depth: int = 100) -> Node:
    """Parse ``source`` into a tolerant ``Node`` tree."""
    builder = _TreeBuilder(max_depth=max_depth)
    builder.feed(source)
    builder.close()
    # Close any tags left open by truncated input.
    while len(builder._stack) > 1:
        node = builder._stack.pop()
        node.end_line = node.line
    return builder.root


def attrs_of(node: Node) -> dict[str, Any]:
    return node.attrs
