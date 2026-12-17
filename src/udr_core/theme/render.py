# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""HTML renderer: Document + ResolvedTheme -> HTML string.

The renderer never mutates the input ``Document``. Themes supply templates;
the renderer supplies a context of helpers and dispatches each item to a
template by ``kind``.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from udr_core.design.export import to_css_variables
from udr_core.design.models import DesignSystem
from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import DocumentItem, children_of
from udr_core.theme.errors import RenderError, ThemeError
from udr_core.theme.loader import ResolvedTheme, ThemeResolver
from udr_core.theme.template import SafeHTML, TemplateEngine
from udr_core.urls import safe_image_src, safe_link

_KIND_TEMPLATES = {
    "text": "text",
    "table": "table",
    "picture": "picture",
    "section": "section",
    "group": "group",
    "extension": "extension",
}
_FALLBACK_TEMPLATE = "item"


class HTMLRenderer:
    """Renders a ``Document`` with a resolved theme to a full HTML page."""

    def __init__(self, theme: ResolvedTheme) -> None:
        self.theme = theme
        sources: dict[str, str] = {}
        for key, path in theme.template_paths.items():
            sources[key] = path.read_text(encoding="utf-8")
        self.engine = TemplateEngine(sources)

    def render(
        self, document: Document, *, design_system: str | None = None
    ) -> str:
        if not self.engine.has("document"):
            raise RenderError(f"Theme {self.theme.name!r} has no 'document' template")
        if self.theme.manifest.design_systems:
            system, variant_key = self.theme.design_system(design_system)
        else:
            system, variant_key = None, design_system or "none"
        context = self._context(document, system, variant_key)
        return self.engine.render("document", context)

    def _context(
        self, document: Document, system: DesignSystem | None, variant_key: str
    ) -> dict[str, Any]:
        item_by_id = {item.id: item for item in document.items}
        asset_by_id = {asset.id: asset for asset in document.assets}
        ctx: dict[str, Any] = {}

        def item_list(ids: list[Any]) -> list[DocumentItem]:
            return [item_by_id[item_id] for item_id in ids]

        def children(item: DocumentItem) -> list[DocumentItem]:
            return [item_by_id[child_id] for child_id in children_of(item)]

        def render_item(item: DocumentItem) -> SafeHTML:
            return SafeHTML(self._render_item(item, ctx))

        def render_children(item: DocumentItem) -> SafeHTML:
            return SafeHTML(
                "".join(self._render_item(child, ctx) for child in children(item))
            )

        def furniture_by_layer(layer: str) -> list[DocumentItem]:
            return [
                item for item in item_list(document.furniture) if item.layer == layer
            ]

        def asset(asset_id: str) -> Asset | None:
            return asset_by_id.get(asset_id)

        def render_runs(runs: Any, text: Any) -> SafeHTML:
            return SafeHTML(_render_runs(runs, text))

        ctx.update(
            {
                "document": document,
                "title": document.title or "Untitled document",
                "language": document.language,
                "body_items": item_list(document.body),
                "furniture_items": item_list(document.furniture),
                "unplaced_items": item_list(document.unplaced),
                "children": children,
                "render_item": render_item,
                "render_children": render_children,
                "furniture_by_layer": furniture_by_layer,
                "asset": asset,
                "render_runs": render_runs,
                "design_css": SafeHTML(to_css_variables(system) if system else ""),
                "design_system_name": system.name if system else "none",
                "design_system_variant": variant_key,
                "theme_name": self.theme.manifest.name,
                "theme_version": self.theme.manifest.version,
                "theme_tokens": self.theme.manifest.tokens,
            }
        )
        return ctx

    def _render_item(self, item: DocumentItem, context: dict[str, Any]) -> str:
        key = self._template_key(item)
        return self.engine.render(key, {**context, "item": item})

    def _template_key(self, item: DocumentItem) -> str:
        kind_key = _KIND_TEMPLATES.get(item.kind, item.kind)
        if self.engine.has(kind_key):
            return kind_key
        if self.engine.has(_FALLBACK_TEMPLATE):
            return _FALLBACK_TEMPLATE
        raise RenderError(
            f"No template for item kind {item.kind!r} (item {item.id}); "
            f"theme {self.theme.name!r} provides neither {kind_key!r} nor "
            f"{_FALLBACK_TEMPLATE!r}"
        )


def _render_runs(runs: Any, text: Any) -> str:
    """Render optional ``TextRun`` inline formatting to safe HTML.

    ``runs`` may be ``None`` (plain text) or a list of run-like objects
    with ``text`` plus formatting flags. All text is HTML-escaped; only
    the markup wrappers added here are raw.
    """
    if not runs:
        return html.escape("" if text is None else str(text), quote=True)
    out: list[str] = []
    for run in runs:
        content = html.escape(str(getattr(run, "text", "") or ""), quote=True)
        if getattr(run, "code", False):
            content = f"<code>{content}</code>"
        if getattr(run, "bold", False):
            content = f"<strong>{content}</strong>"
        if getattr(run, "italic", False):
            content = f"<em>{content}</em>"
        if getattr(run, "underline", False):
            content = f"<u>{content}</u>"
        if getattr(run, "strike", False):
            content = f"<del>{content}</del>"
        link = getattr(run, "link", None)
        safe_href = safe_link(str(link)) if link else None
        if safe_href is not None:
            title = getattr(run, "link_title", None)
            title_attr = (
                f' title="{html.escape(str(title), quote=True)}"' if title else ""
            )
            content = (
                f'<a href="{html.escape(safe_href, quote=True)}"{title_attr}>'
                f"{content}</a>"
            )
        footnote = getattr(run, "footnote", None)
        if footnote:
            content = (
                f'<sup class="udr-footnote-ref">'
                f"{html.escape(str(footnote), quote=True)}</sup>"
            )
        image = getattr(run, "image", None)
        safe_src = safe_image_src(str(image)) if image else None
        if safe_src is not None:
            alt = getattr(run, "image_alt", None) or ""
            content += (
                f'<img class="udr-inline-image" src="'
                f'{html.escape(safe_src, quote=True)}" alt="'
                f'{html.escape(str(alt), quote=True)}">'
            )
        out.append(content)
    return "".join(out)


def render_html(
    document: Document,
    theme: str | Path | ResolvedTheme = "udr-default",
    *,
    design_system: str | None = None,
    resolver: ThemeResolver | None = None,
) -> str:
    """Render ``document`` to HTML with ``theme`` (name, path, or resolved).

    ``design_system`` selects a variant key from the theme manifest;
    ``None`` uses the theme's default design system.
    """
    if isinstance(theme, ResolvedTheme):
        resolved = theme
    else:
        resolved = (resolver or ThemeResolver.default()).resolve(theme)
    try:
        return HTMLRenderer(resolved).render(document, design_system=design_system)
    except ThemeError:
        raise
    except Exception as exc:
        raise RenderError(f"Failed to render document: {exc}") from exc


def load_theme(
    name_or_path: str | Path, *, resolver: ThemeResolver | None = None
) -> ResolvedTheme:
    """Convenience wrapper around ``ThemeResolver.resolve``."""
    return (resolver or ThemeResolver.default()).resolve(name_or_path)
