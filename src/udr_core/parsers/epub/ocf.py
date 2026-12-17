# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""OPF/OCF package-document parsing.

Extracts what UDR needs from ``META-INF/container.xml`` and the OPF
package document: metadata (title, language, creators, publisher,
identifier, date), the manifest (id -> href/media-type/properties), the
spine (ordered idrefs), and cover-image references.
"""

from __future__ import annotations

import posixpath
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from urllib.parse import unquote

from udr_core.parsers.epub.xml import (
    attr,
    child_named,
    children_named,
    local_name,
)

CONTAINER_MEMBER = "META-INF/container.xml"
XHTML_MEDIA_TYPES = frozenset(
    {"application/xhtml+xml", "text/html", "application/xml", "text/xml"}
)


@dataclass(frozen=True)
class ManifestItem:
    id: str
    href: str
    media_type: str
    properties: frozenset[str]


@dataclass(frozen=True)
class OpfDocument:
    """Parsed OPF package document."""

    title: str | None
    language: str | None
    creators: tuple[str, ...]
    publisher: str | None
    identifier: str | None
    date: str | None
    manifest: dict[str, ManifestItem]
    spine: tuple[str, ...]  # ordered manifest ids
    cover_id: str | None
    # EPUB2 spine ``toc`` attribute -> NCX manifest idref.
    toc_idref: str | None = None
    # OPF3 ``meta refines`` titles keyed by manifest id.
    item_titles: dict[str, str] = field(default_factory=dict)


def container_opf_path(root: ET.Element) -> str | None:
    """Return the rootfile ``full-path`` from ``container.xml``."""
    for element in root.iter():
        if local_name(element.tag) != "rootfile":
            continue
        path = attr(element, "full-path")
        if path:
            return path.lstrip("/")
    return None


def parse_opf(root: ET.Element) -> OpfDocument:
    """Parse an OPF package document element."""
    metadata_el = child_named(root, "metadata")
    manifest_el = child_named(root, "manifest")
    spine_el = child_named(root, "spine")

    title = language = publisher = identifier = date = None
    creators: list[str] = []
    item_titles: dict[str, str] = {}
    cover_id: str | None = None

    if metadata_el is not None:
        for child in metadata_el:
            name = local_name(child.tag)
            if name == "title" and title is None and child.text:
                title = child.text.strip() or None
            elif name == "language" and language is None and child.text:
                language = child.text.strip() or None
            elif name == "creator" and child.text:
                creators.append(child.text.strip())
            elif name == "publisher" and publisher is None and child.text:
                publisher = child.text.strip() or None
            elif name == "identifier" and identifier is None and child.text:
                identifier = child.text.strip() or None
            elif name == "date" and date is None and child.text:
                date = child.text.strip() or None
            elif name == "meta":
                refines = attr(child, "refines")
                prop = attr(child, "property")
                meta_name = attr(child, "name")
                # OPF3 meta values may be a ``content`` attribute or the
                # element text.
                content = attr(child, "content") or (
                    child.text.strip() if child.text else None
                )
                if refines and prop == "title" and content:
                    item_titles[refines.lstrip("#")] = content
                elif meta_name == "cover" and content:
                    cover_id = content.lstrip("#")
                elif prop == "cover" and refines and content:
                    cover_id = content

    manifest: dict[str, ManifestItem] = {}
    if manifest_el is not None:
        for item in children_named(manifest_el, "item"):
            item_id = attr(item, "id")
            href = attr(item, "href")
            if not item_id or not href:
                continue
            props = frozenset(
                p for p in (attr(item, "properties") or "").split() if p
            )
            manifest[item_id] = ManifestItem(
                id=item_id,
                href=href,
                media_type=attr(item, "media-type") or "",
                properties=props,
            )
            if "cover-image" in props and cover_id is None:
                cover_id = item_id

    spine: list[str] = []
    toc_idref: str | None = None
    if spine_el is not None:
        toc_idref = attr(spine_el, "toc") or None
        for itemref in children_named(spine_el, "itemref"):
            idref = attr(itemref, "idref")
            if idref:
                spine.append(idref)

    return OpfDocument(
        title=title,
        language=language,
        creators=tuple(creators),
        publisher=publisher,
        identifier=identifier,
        date=date,
        manifest=manifest,
        spine=tuple(spine),
        cover_id=cover_id,
        toc_idref=toc_idref,
        item_titles=item_titles,
    )


def member_path(opf_path: str, href: str) -> str:
    """Resolve a manifest ``href`` against the OPF member's directory."""
    href = unquote(href.strip())
    if href.startswith("/"):
        return posixpath.normpath(href.lstrip("/"))
    base = posixpath.dirname(opf_path)
    return posixpath.normpath(posixpath.join(base, href))
