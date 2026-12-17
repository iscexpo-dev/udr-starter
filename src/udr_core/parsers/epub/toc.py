# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Table-of-contents extraction for EPUB (M9).

Supports both EPUB2 NCX (``toc.ncx``) and EPUB3 navigation documents
(XHTML ``<nav>``). Entries keep the *raw* href from the source; the
parser resolves them against the TOC document's package path.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.parse import unquote, urlsplit

from udr_core.parsers.epub.xml import attr, local_name, parse_xml


@dataclass(frozen=True)
class TocEntry:
    """One TOC entry; ``href`` is the raw (unresolved) link target."""

    title: str
    href: str
    depth: int


def split_href(href: str) -> tuple[str, str | None]:
    """Split ``chapter.xhtml#sec`` into ``(path, fragment)``."""
    parts = urlsplit(href.strip())
    path = unquote(parts.path)
    fragment = parts.fragment or None
    return path, fragment


def resolve_member(base_member: str, href: str) -> tuple[str, str | None]:
    """Resolve ``href`` against ``base_member``'s directory.

    Returns ``(member_path, fragment)``. Absolute ``/`` hrefs resolve
    from the package root.
    """
    path, fragment = split_href(href)
    if not path:
        return posixpath.basename(base_member), fragment
    if path.startswith("/"):
        return posixpath.normpath(path.lstrip("/")), fragment
    base = posixpath.dirname(base_member)
    return posixpath.normpath(posixpath.join(base, path)), fragment


# -- NCX (EPUB2) ---------------------------------------------------------------


def _ncx_points(
    nav_point: Any, depth: int, out: list[TocEntry]
) -> None:
    label_el = None
    content_el = None
    for child in nav_point:
        name = local_name(child.tag)
        if name == "navLabel":
            label_el = child
        elif name == "content":
            content_el = child
    title = ""
    if label_el is not None:
        title = "".join(label_el.itertext()).strip()
    src = attr(content_el, "src") if content_el is not None else None
    if title or src:
        out.append(TocEntry(title=title, href=src or "", depth=depth))
    for child in nav_point:
        if local_name(child.tag) == "navPoint":
            _ncx_points(child, depth + 1, out)


def parse_ncx(blob: bytes) -> list[TocEntry]:
    """Parse an NCX document into TOC entries (document order)."""
    root = parse_xml(blob, what="NCX document")
    entries: list[TocEntry] = []
    for element in root.iter():
        if local_name(element.tag) == "navMap":
            for child in element:
                if local_name(child.tag) == "navPoint":
                    _ncx_points(child, 0, entries)
            break
    return entries


# -- EPUB3 nav document -----------------------------------------------------------


class _NavParser(HTMLParser):
    """Collect ``<a href>`` entries inside ``<nav>`` with list depth."""

    def __init__(self, *, strict_toc: bool) -> None:
        super().__init__(convert_charrefs=True)
        self.strict_toc = strict_toc
        self.in_nav = False
        self.epub_type_toc = False
        self.collecting = False
        self.list_depth = 0
        self.entries: list[TocEntry] = []
        self._anchor: dict[str, Any] | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        if tag == "nav" and not self.in_nav:
            self.in_nav = True
            etype = attr_map.get("epub:type") or attr_map.get("role") or ""
            self.epub_type_toc = "toc" in etype
            self.collecting = not self.strict_toc or self.epub_type_toc
        elif self.collecting and tag in ("ol", "ul"):
            self.list_depth += 1
        elif self.collecting and tag == "a" and self._anchor is None:
            href = attr_map.get("href")
            if href:
                self._anchor = {"href": href}
                self._text = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav" and self.in_nav:
            self.in_nav = False
            self.collecting = False
        elif self.collecting and tag in ("ol", "ul") and self.list_depth:
            self.list_depth -= 1
        elif tag == "a" and self._anchor is not None:
            title = "".join(self._text).strip()
            self.entries.append(
                TocEntry(
                    title=title,
                    href=self._anchor["href"],
                    depth=max(self.list_depth - 1, 0),
                )
            )
            self._anchor = None
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._anchor is not None:
            self._text.append(data)


def parse_nav_document(blob: bytes) -> list[TocEntry]:
    """Parse an EPUB3 navigation XHTML document into TOC entries.

    Prefers a ``<nav epub:type="toc">``; falls back to the first
    ``<nav>`` when none is marked.
    """
    text = blob.decode("utf-8", errors="replace")
    strict = _NavParser(strict_toc=True)
    strict.feed(text)
    strict.close()
    if strict.entries:
        return strict.entries
    loose = _NavParser(strict_toc=False)
    loose.feed(text)
    loose.close()
    return loose.entries
