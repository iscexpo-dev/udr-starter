# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Block-level conversion: HTML DOM -> UDR items.

Mirrors the Markdown converter's structure: a top-level driver places
items into body roots or the section stack, containers recurse through
``_convert_children``, and every item gets line/column provenance.
Furniture candidates (``header``/``footer``/``nav`` outside article-like
content) divert their subtree into ``Document.furniture`` with a
non-body layer.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar
from urllib.parse import urlparse
from uuid import UUID

from udr_core.models.assets import Asset
from udr_core.models.elements import (
    DocumentItem,
    ExtensionItem,
    GroupItem,
    PictureItem,
    SectionItem,
    TableCell,
    TableItem,
    TableRow,
    TextItem,
)
from udr_core.models.provenance import ProvenanceRecord
from udr_core.parsers.html.dom import DROP_TAGS, Node
from udr_core.parsers.html.extensions import (
    HTML_PLUGIN,
    HTML_PLUGIN_VERSION,
)
from udr_core.parsers.html.inline import inline_content, plain_text_of
from udr_core.parsers.html.options import HtmlOptions

ParagraphRole = Literal["paragraph", "quote", "list_item", "footnote"]

ItemT = TypeVar("ItemT", bound=DocumentItem)

INLINE_TAGS = frozenset(
    {
        "a", "abbr", "b", "bdi", "bdo", "br", "cite", "code", "data",
        "del", "dfn", "em", "font", "i", "img", "ins", "kbd", "mark",
        "q", "rp", "rt", "ruby", "s", "samp", "small", "span", "strike",
        "strong", "sub", "sup", "time", "u", "var", "wbr",
    }
)

# Containers that give their subtree GroupItem semantics.
_GROUP_TAGS = frozenset({"section", "article", "main", "aside", "details"})

# Ancestors that disqualify header/footer/nav from being page furniture.
_FURNITURE_BLOCKERS = frozenset(
    {"article", "section", "main", "aside", "figure", "td", "th", "li", "blockquote"}
)

_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_SKIP_TAGS = DROP_TAGS | frozenset(
    {"head", "title", "meta", "link", "base", "html", "body", "script"}
)

_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
}
_ALIGN_RE = re.compile(r"text-align\s*:\s*(left|right|center)")


@dataclass
class _State:
    options: HtmlOptions
    source_id: str
    extractor: str
    extractor_version: str
    items: list[DocumentItem] = field(default_factory=list)
    assets: dict[str, Asset] = field(default_factory=dict)
    body: list[UUID] = field(default_factory=list)
    furniture: list[UUID] = field(default_factory=list)
    section_stack: list[SectionItem] = field(default_factory=list)
    document_title: str | None = None
    language: str | None = None
    layer: str = "body"


def convert(root: Node, state: _State) -> None:
    """Convert the document tree; fills ``state`` roots/title/language."""
    _scan_document_metadata(root, state)
    content = _content_root(root)
    _convert_flow_children(content, state, allow_sections=True)


def _scan_document_metadata(root: Node, state: _State) -> None:
    for node in _walk_all(root):
        if node.tag == "html":
            lang = node.attr("lang")
            if lang:
                state.language = lang
        elif node.tag == "title" and state.document_title is None:
            text = plain_text_of(node)
            if text:
                state.document_title = text
        elif node.tag == "h1" and state.document_title is None:
            # Fallback when no <title>: first h1 text.
            state.document_title = plain_text_of(node) or None


def _walk_all(node: Node) -> Iterator[Node]:
    yield node
    for child in node.children:
        if isinstance(child, Node):
            yield from _walk_all(child)


def _content_root(root: Node) -> Node:
    """Return the node whose children form the document flow."""
    for node in _walk_all(root):
        if node.tag == "body":
            return node
    for node in _walk_all(root):
        if node.tag == "html":
            # Skip the head element; keep everything else.
            return _WithoutHead(node)
    return root


class _WithoutHead(Node):
    """View of <html> that hides the <head> subtree from flow conversion."""

    def __init__(self, node: Node) -> None:
        super().__init__(
            tag=node.tag,
            attrs=node.attrs,
            children=[
                child
                for child in node.children
                if not (isinstance(child, Node) and child.tag == "head")
            ],
            parent=node.parent,
            line=node.line,
            column=node.column,
        )


def _is_inline(node: Node | str) -> bool:
    if isinstance(node, str):
        return bool(node.strip())
    return node.tag in INLINE_TAGS


def _is_furniture_candidate(node: Node, state: _State) -> bool:
    if node.tag not in state.options.furniture_tags:
        return False
    return not node.has_ancestor(_FURNITURE_BLOCKERS)


# -- top-level flow ---------------------------------------------------------


def _convert_flow_children(
    parent: Node, state: _State, *, allow_sections: bool
) -> None:
    """Convert children of ``parent`` into body roots / section children."""
    children = parent.children
    i = 0
    while i < len(children):
        child = children[i]
        if isinstance(child, str) or _is_inline(child):
            run: list[Node | str] = []
            j = i
            while j < len(children) and (
                isinstance(children[j], str) or _is_inline(children[j])
            ):
                run.append(children[j])
                j += 1
            item = _paragraph_from_nodes(run, parent, state)
            if item is not None:
                _place(item, state)
            i = j
            continue
        if child.tag in _SKIP_TAGS or child.tag in DROP_TAGS:
            i += 1
            continue
        if child.tag in _HEADINGS and allow_sections:
            i = _heading_block(child, state, children, i)
            continue
        if _is_furniture_candidate(child, state):
            _convert_furniture(child, state)
            i += 1
            continue
        for item in _convert_node(child, state):
            _place(item, state)
        i += 1


def _place(item: DocumentItem, state: _State) -> None:
    if state.section_stack:
        state.section_stack[-1].children.append(item.id)
    else:
        state.body.append(item.id)


def _heading_block(
    node: Node, state: _State, siblings: list[Any], index: int
) -> int:
    level = int(node.tag[1])
    text, runs = inline_content(node, base_url=state.options.base_url)
    while state.section_stack and state.section_stack[-1].level >= level:
        state.section_stack.pop()
    section = SectionItem(
        level=level, title=text.strip() or None, title_runs=runs
    )
    _register(section, node, state)
    _place(section, state)
    state.section_stack.append(section)
    if state.document_title is None and text.strip():
        state.document_title = text.strip()
    return index + 1


def _convert_furniture(node: Node, state: _State) -> None:
    """Convert a furniture subtree; items land in ``state.furniture``."""
    layer = node.tag
    previous_layer = state.layer
    state.layer = layer
    try:
        for item in _convert_children(node, state):
            state.furniture.append(item.id)
    finally:
        state.layer = previous_layer


# -- generic children conversion (nested contexts) ---------------------------


def _convert_children(
    parent: Node,
    state: _State,
    *,
    quote: bool = False,
    paragraph_role: ParagraphRole = "paragraph",
    allow_sections: bool = False,
) -> list[DocumentItem]:
    """Convert children to this container's top-level items.

    When ``allow_sections`` is set, headings create ``SectionItem``
    hierarchies using a stack local to this container, so sections nest
    correctly without leaking into sibling flows.
    """
    items: list[DocumentItem] = []
    stack: list[SectionItem] = []

    def place(item: DocumentItem) -> None:
        if stack:
            stack[-1].children.append(item.id)
        else:
            items.append(item)

    children = parent.children
    i = 0
    while i < len(children):
        child = children[i]
        if isinstance(child, str) or _is_inline(child):
            run: list[Node | str] = []
            j = i
            while j < len(children) and (
                isinstance(children[j], str) or _is_inline(children[j])
            ):
                run.append(children[j])
                j += 1
            item = _paragraph_from_nodes(run, parent, state, role=paragraph_role)
            if item is not None:
                place(item)
            i = j
            continue
        if child.tag in _SKIP_TAGS or child.tag in DROP_TAGS:
            i += 1
            continue
        if child.tag in _HEADINGS and allow_sections:
            _heading_in_container(child, state, stack, place)
            i += 1
            continue
        for produced in _convert_node(
            child, state, paragraph_role=paragraph_role
        ):
            if (
                quote
                and isinstance(produced, TextItem)
                and produced.role == "paragraph"
            ):
                produced.role = "quote"
            place(produced)
        i += 1
    return items


def _heading_in_container(
    node: Node,
    state: _State,
    stack: list[SectionItem],
    place: Any,
) -> None:
    level = int(node.tag[1]) if node.tag[1:].isdigit() else 1
    text, runs = inline_content(node, base_url=state.options.base_url)
    while stack and stack[-1].level >= level:
        stack.pop()
    section = SectionItem(level=level, title=text.strip() or None, title_runs=runs)
    _register(section, node, state)
    place(section)
    stack.append(section)
    if state.document_title is None and text.strip():
        state.document_title = text.strip()


def _paragraph_from_nodes(
    nodes: list[Node | str],
    block: Node | None,
    state: _State,
    *,
    role: ParagraphRole = "paragraph",
) -> DocumentItem | None:
    """Build a TextItem (or PictureItem) from inline-level siblings."""
    wrapper = Node(tag="[inline]", attrs={})
    wrapper.children = list(nodes)
    picture = _sole_image(nodes)
    if picture is not None:
        src = picture.attr("src") or ""
        if src:
            resolved = _resolve_url(src, state.options.base_url)
            asset = asset_for(state, resolved)
            item = PictureItem(
                asset_id=asset.id,
                alt_text=picture.attr("alt") or None,
                caption=None,
            )
            return _register(item, picture, state)
    text, runs = inline_content(wrapper, base_url=state.options.base_url)
    if not text.strip() and runs is None:
        return None
    _register_image_assets(state, runs)
    prov = block
    if prov is None:
        prov = next((n for n in nodes if isinstance(n, Node)), wrapper)
    return _register(TextItem(text=text, role=role, runs=runs), prov, state)


def _sole_image(nodes: list[Node | str]) -> Node | None:
    meaningful = [
        n
        for n in nodes
        if not (isinstance(n, str) and not n.strip())
        and not (isinstance(n, Node) and n.tag == "br")
    ]
    if (
        len(meaningful) == 1
        and isinstance(meaningful[0], Node)
        and meaningful[0].tag == "img"
    ):
        return meaningful[0]
    return None


def _register_image_assets(state: _State, runs: Any) -> None:
    if not runs:
        return
    for run in runs:
        if run.image:
            asset_for(state, run.image)


def _heading_text_item(node: Node, state: _State) -> TextItem:
    text, runs = inline_content(node, base_url=state.options.base_url)
    level = int(node.tag[1]) if node.tag[1:].isdigit() else None
    item = TextItem(
        text=text,
        role="heading",
        heading_level=level,
        runs=runs,
    )
    return _register(item, node, state)


# -- block node dispatch ------------------------------------------------------


def _convert_node(
    node: Node,
    state: _State,
    *,
    paragraph_role: ParagraphRole = "paragraph",
) -> list[DocumentItem]:
    tag = node.tag

    if tag == "p":
        item = _paragraph_from_nodes(
            list(node.children), node, state, role=paragraph_role
        )
        return [item] if item is not None else []

    if tag in _HEADINGS:
        return [_heading_text_item(node, state)]

    if tag == "pre":
        return [_code_block(node, state)]

    if tag == "hr":
        item = ExtensionItem(
            plugin=HTML_PLUGIN,
            name="thematic_break",
            version=HTML_PLUGIN_VERSION,
            data={},
        )
        return [_register(item, node, state)]

    if tag == "blockquote":
        inner = _convert_children(node, state, quote=True)
        if len(inner) == 1 and isinstance(inner[0], TextItem):
            return [inner[0]]
        group = GroupItem(
            role="generic",
            metadata={"blockquote": True},
            children=[item.id for item in inner],
        )
        return [_register(group, node, state)]

    if tag in ("ul", "ol"):
        return [_convert_list(node, state)]

    if tag == "dl":
        return [_convert_deflist(node, state)]

    if tag == "table":
        return [_convert_table(node, state)]

    if tag == "figure":
        return _convert_figure(node, state)

    if tag == "img":
        return [_picture_item(node, state)]

    if tag == "figcaption":
        text, runs = inline_content(node, base_url=state.options.base_url)
        if not text.strip():
            return []
        return [
            _register(
                TextItem(text=text, role="caption", runs=runs), node, state
            )
        ]

    if tag == "caption":
        text, runs = inline_content(node, base_url=state.options.base_url)
        if not text.strip():
            return []
        return [
            _register(TextItem(text=text, role="caption", runs=runs), node, state)
        ]

    if tag == "li":
        inner = _convert_children(node, state, paragraph_role="list_item")
        if len(inner) == 1:
            return [inner[0]]
        if inner:
            group = GroupItem(
                role="generic",
                metadata={"list_item": True},
                children=[item.id for item in inner],
            )
            return [_register(group, node, state)]
        return []

    if tag in _GROUP_TAGS:
        inner = _convert_children(node, state, allow_sections=True)
        if not inner:
            return []
        group = GroupItem(
            role="generic",
            metadata={"tag": tag},
            children=[item.id for item in inner],
        )
        return [_register(group, node, state)]

    # Transparent containers and unknown blocks: splice children into flow.
    return _convert_children(
        node, state, paragraph_role=paragraph_role, allow_sections=True
    )


# -- code / pictures ---------------------------------------------------------


def _code_block(node: Node, state: _State) -> ExtensionItem:
    code_node = _find_first(node, "code")
    language = None
    if code_node is not None:
        for css_class in (code_node.attr("class") or "").split():
            if css_class.startswith("language-"):
                language = css_class[len("language-") :]
                break
            if css_class.startswith("lang-"):
                language = css_class[len("lang-") :]
                break
    text = node.iter_text()
    if text.endswith("\n"):
        text = text[:-1]
    item = ExtensionItem(
        plugin=HTML_PLUGIN,
        name="code_block",
        version=HTML_PLUGIN_VERSION,
        data={"code": text, "language": language},
    )
    return _register(item, node, state)


def _find_first(node: Node, tag: str) -> Node | None:
    for child in node.children:
        if isinstance(child, Node):
            if child.tag == tag:
                return child
            found = _find_first(child, tag)
            if found is not None:
                return found
    return None


def _picture_item(
    node: Node, state: _State, *, caption: str | None = None
) -> DocumentItem:
    src = _resolve_url(node.attr("src") or "", state.options.base_url)
    if not src:
        # No usable source: keep alt text as a text item instead.
        text = node.attr("alt") or ""
        return _register(TextItem(text=text, role="other"), node, state)
    asset = asset_for(state, src)
    metadata: dict[str, Any] = {}
    title = node.attr("title")
    if title:
        metadata["image_title"] = title
    item = PictureItem(
        asset_id=asset.id,
        alt_text=node.attr("alt") or None,
        caption=caption,
        metadata=metadata,
    )
    return _register(item, node, state)


def _convert_figure(node: Node, state: _State) -> list[DocumentItem]:
    inner = _convert_children(node, state)
    pictures = [i for i in inner if isinstance(i, PictureItem)]
    captions = [i for i in inner if isinstance(i, TextItem) and i.role == "caption"]
    if len(pictures) == 1 and len(captions) == 1 and len(inner) == 2:
        # A lone image + figcaption collapses to a single PictureItem.
        pictures[0].caption = captions[0].text
        state.items = [item for item in state.items if item is not captions[0]]
        return [pictures[0]]
    if not inner:
        return []
    group = GroupItem(
        role="figure",
        children=[item.id for item in inner],
    )
    return [_register(group, node, state)]


# -- lists -------------------------------------------------------------------


def _convert_list(node: Node, state: _State) -> GroupItem:
    ordered = node.tag == "ol"
    start = 1
    if ordered:
        try:
            start = int(node.attr("start") or "1")
        except ValueError:
            start = 1
    children: list[UUID] = []
    for child in node.children:
        if not isinstance(child, Node) or child.tag != "li":
            continue
        item_inner = _convert_children(child, state, paragraph_role="list_item")
        task_state = _task_state(child)
        if task_state is not None and item_inner:
            _merge_metadata(item_inner[0], {"task_state": task_state})
        if len(item_inner) == 1:
            children.append(item_inner[0].id)
        elif item_inner:
            wrapper = GroupItem(
                role="generic",
                metadata={"list_item": True},
                children=[item.id for item in item_inner],
            )
            _register(wrapper, child, state)
            children.append(wrapper.id)
    metadata: dict[str, Any] = {"list_style": "ordered" if ordered else "unordered"}
    if ordered and start != 1:
        metadata["start"] = start
    return _register(
        GroupItem(role="list", metadata=metadata, children=children), node, state
    )


def _task_state(li: Node) -> str | None:
    """Detect ``<input type=checkbox>`` leading a list item."""
    first = _first_meaningful(li)
    if (
        first is not None
        and isinstance(first, Node)
        and first.tag == "input"
        and (first.attr("type") or "").lower() == "checkbox"
    ):
        return "checked" if first.attr("checked") is not None else "unchecked"
    return None


def _first_meaningful(node: Node) -> Node | str | None:
    """First non-whitespace descendant in document order."""
    for child in node.children:
        if isinstance(child, str):
            if child.strip():
                return child
            continue
        if child.tag == "input":
            return child
        found = _first_meaningful(child)
        if found is not None:
            return found
    return None


# -- definition lists ---------------------------------------------------------


def _convert_deflist(node: Node, state: _State) -> GroupItem:
    children: list[UUID] = []
    for child in node.children:
        if not isinstance(child, Node):
            continue
        if child.tag == "dt":
            text, runs = inline_content(child, base_url=state.options.base_url)
            item = TextItem(
                text=text, role="other", runs=runs, metadata={"def_term": True}
            )
            children.append(_register(item, child, state).id)
        elif child.tag == "dd":
            inner = _convert_children(child, state, paragraph_role="paragraph")
            if len(inner) == 1:
                children.append(inner[0].id)
            else:
                for dd_item in inner:
                    children.append(dd_item.id)
    return _register(
        GroupItem(
            role="generic",
            metadata={"definition_list": True},
            children=children,
        ),
        node,
        state,
    )


# -- tables -------------------------------------------------------------------


def _convert_table(node: Node, state: _State) -> TableItem:
    caption_text = None
    head_rows: list[TableRow] = []
    body_rows: list[TableRow] = []
    foot_rows: list[TableRow] = []
    aligns: list[str | None] = []

    def collect(section: Node, target: list[TableRow], in_head: bool) -> None:
        for row_node in _element_children(section, "tr"):
            row, row_aligns = _convert_row(row_node, state, in_head=in_head)
            if row is not None:
                target.append(row)
                if not aligns:
                    aligns.extend(row_aligns)

    for child in node.children:
        if not isinstance(child, Node):
            continue
        if child.tag == "caption":
            caption_text = plain_text_of(child) or None
        elif child.tag == "thead":
            collect(child, head_rows, in_head=True)
        elif child.tag == "tbody":
            collect(child, body_rows, in_head=False)
        elif child.tag == "tfoot":
            collect(child, foot_rows, in_head=False)
        elif child.tag == "tr":
            row, row_aligns = _convert_row(child, state, in_head=False)
            if row is not None:
                body_rows.append(row)
                if not aligns:
                    aligns.extend(row_aligns)

    rows = head_rows + body_rows + foot_rows
    if not rows:
        rows = [TableRow(cells=[TableCell(text="")])]
    metadata: dict[str, Any] = {}
    if any(aligns):
        metadata["column_align"] = aligns
    return _register(
        TableItem(
            rows=rows,
            header_row_count=len(head_rows),
            caption=caption_text,
            metadata=metadata,
        ),
        node,
        state,
    )


def _element_children(node: Node, tag: str) -> list[Node]:
    return [
        child
        for child in node.children
        if isinstance(child, Node) and child.tag == tag
    ]


def _convert_row(
    row_node: Node, state: _State, *, in_head: bool
) -> tuple[TableRow | None, list[str | None]]:
    cells: list[TableCell] = []
    aligns: list[str | None] = []
    for cell_node in row_node.children:
        if not isinstance(cell_node, Node):
            continue
        if cell_node.tag not in ("td", "th"):
            continue
        is_header = cell_node.tag == "th" or in_head
        text, runs = inline_content(cell_node, base_url=state.options.base_url)
        row_span = _positive_int(cell_node.attr("rowspan"))
        col_span = _positive_int(cell_node.attr("colspan"))
        cells.append(
            TableCell(
                text=text,
                is_header=is_header,
                row_span=row_span,
                column_span=col_span,
                runs=runs,
            )
        )
        aligns.append(_cell_align(cell_node))
    if not cells:
        return None, aligns
    return TableRow(cells=cells), aligns


def _positive_int(value: str | None) -> int:
    if value is None:
        return 1
    try:
        return max(1, int(value))
    except ValueError:
        return 1


def _cell_align(node: Node) -> str | None:
    align = node.attr("align")
    if align in ("left", "right", "center"):
        return align
    style = node.attr("style")
    if style:
        match = _ALIGN_RE.search(style)
        if match:
            return match.group(1)
    return None


# -- shared helpers ------------------------------------------------------------


def _register(item: ItemT, node: Node, state: _State) -> ItemT:
    """Attach provenance/line metadata and record the item."""
    item.layer = state.layer
    end_line = node.end_line if node.end_line is not None else node.line
    item.metadata = {
        **item.metadata,
        "source_lines": {"start": node.line, "end": end_line},
        "source_column": node.column,
    }
    item.provenance.append(
        ProvenanceRecord(
            source_id=state.source_id,
            extraction_method="html",
            extractor=state.extractor,
            extractor_version=state.extractor_version,
        )
    )
    state.items.append(item)
    return item


def _merge_metadata(item: DocumentItem, extra: dict[str, Any]) -> None:
    item.metadata = {**item.metadata, **extra}


def _resolve_url(url: str, base_url: str | None) -> str:
    url = url.strip()
    if not url:
        return url
    has_scheme = re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url)
    if base_url and not has_scheme and not url.startswith("//"):
        from urllib.parse import urljoin

        return urljoin(base_url, url)
    return url


def asset_for(state: _State, src: str) -> Asset:
    """Return (creating if needed) the ``Asset`` for an image source."""
    existing = state.assets.get(src)
    if existing is not None:
        return existing
    digest = hashlib.sha256(src.encode("utf-8")).hexdigest()[:16]
    asset = Asset(
        id=f"html-asset-{digest}",
        uri=src,
        media_type=_media_type_for(src),
        filename=_filename_for(src),
    )
    state.assets[src] = asset
    return asset


def _media_type_for(src: str) -> str:
    lowered = src.lower()
    path = lowered.split("?", 1)[0].split("#", 1)[0]
    for suffix, media_type in _MEDIA_TYPES.items():
        if path.endswith(suffix):
            return media_type
    if lowered.startswith("data:image/"):
        head = lowered.split(",", 1)[0]
        mime = head[5:].split(";", 1)[0]
        if mime:
            return mime
    return "application/octet-stream"


def _filename_for(src: str) -> str | None:
    if src.startswith("data:"):
        return None
    path = urlparse(src).path if "://" in src else src.split("?", 1)[0]
    name = path.rsplit("/", 1)[-1]
    return name or None
