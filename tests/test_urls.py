# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Central URL safety policy (A7) and its enforcement in emitters."""

from __future__ import annotations

import io

import pytest

from udr_core.exporters.html import HtmlExporter, HtmlOptions
from udr_core.exporters.markdown import MarkdownExporter, MarkdownOptions
from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import PictureItem, TextItem
from udr_core.models.inline import TextRun
from udr_core.urls import (
    is_safe_image_src,
    is_safe_link,
    safe_image_src,
    safe_link,
    url_scheme,
)


class TestSchemeDetection:
    @pytest.mark.parametrize(
        "url,scheme",
        [
            ("https://example.com", "https"),
            ("HTTP://EXAMPLE.COM", "http"),
            ("mailto:a@b.c", "mailto"),
            ("ftp://h/f", "ftp"),
            ("tel:+123", "tel"),
            ("/relative/path", None),
            ("../up", None),
            ("#fragment", None),
            ("?query=1", None),
            ("//cdn.example.com/x.png", None),
            ("img/pic.png", None),
            ("C:\\Users\\x\\img.png", None),  # drive letter, not a scheme
        ],
    )
    def test_url_scheme(self, url: str, scheme: str | None) -> None:
        assert url_scheme(url) == scheme

    @pytest.mark.parametrize(
        "url",
        [
            "javascript:alert(1)",
            "JaVaScRiPt:alert(1)",
            "java\tscript:alert(1)",
            "java\nscript:alert(1)",
            " javascript:alert(1)",
            "vbscript:msgbox(1)",
            "data:text/html,<script>alert(1)</script>",
            "file:///etc/passwd",
        ],
    )
    def test_unsafe_links(self, url: str) -> None:
        assert not is_safe_link(url)
        assert safe_link(url) is None

    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com",
            "http://example.com",
            "mailto:a@b.c",
            "tel:+123456",
            "ftp://files.example.com/x",
            "/abs/path",
            "rel/path",
            "#frag",
            "//cdn.example.com/x",
            "",
        ],
    )
    def test_safe_links(self, url: str) -> None:
        assert is_safe_link(url)
        assert safe_link(url) == url


class TestImageSources:
    def test_raster_data_uris_allowed(self) -> None:
        for mime in ("png", "jpeg", "jpg", "gif", "webp", "bmp"):
            url = f"data:image/{mime};base64,iVBORw0KGgo="
            assert is_safe_image_src(url)
            assert safe_image_src(url) == url

    def test_svg_and_active_data_uris_blocked(self) -> None:
        for url in (
            "data:image/svg+xml,<svg onload=alert(1)>",
            "data:text/html,<b>x</b>",
            "data:application/octet-stream;base64,AAAA",
        ):
            assert not is_safe_image_src(url)
            assert safe_image_src(url) is None

    def test_link_schemes_apply_to_images(self) -> None:
        assert is_safe_image_src("https://example.com/x.png")
        assert not is_safe_image_src("javascript:alert(1)")
        assert not is_safe_image_src("file:///etc/passwd")


def _doc_with_runs(runs: list[TextRun]) -> Document:
    item = TextItem(text="".join(r.text for r in runs), runs=runs)
    return Document(title="t", items=[item], body=[item.id])


class TestEmitterEnforcement:
    def _export_html(self, doc: Document) -> str:
        out = io.BytesIO()
        HtmlExporter().export(doc, out, options=HtmlOptions(fragment=True))
        return out.getvalue().decode()

    def _export_md(self, doc: Document) -> str:
        out = io.BytesIO()
        MarkdownExporter().export(doc, out, options=MarkdownOptions())
        return out.getvalue().decode()

    def test_html_exporter_blocks_javascript_link(self) -> None:
        doc = _doc_with_runs(
            [TextRun(text="click", link="javascript:alert(1)")]
        )
        html = self._export_html(doc)
        assert "javascript:" not in html
        assert "<a " not in html
        assert "click" in html

    def test_html_exporter_allows_https_link(self) -> None:
        doc = _doc_with_runs(
            [TextRun(text="ok", link="https://example.com")]
        )
        assert 'href="https://example.com"' in self._export_html(doc)

    def test_html_exporter_blocks_svg_image(self) -> None:
        doc = _doc_with_runs(
            [
                TextRun(
                    text="",
                    image="data:image/svg+xml,<svg>",
                    image_alt="icon",
                )
            ]
        )
        html = self._export_html(doc)
        assert "<img" not in html
        assert "icon" in html

    def test_markdown_exporter_blocks_javascript_link(self) -> None:
        doc = _doc_with_runs(
            [TextRun(text="click", link="javascript:alert(1)")]
        )
        md = self._export_md(doc)
        assert "javascript:" not in md
        assert "click" in md

    def test_markdown_exporter_allows_link(self) -> None:
        doc = _doc_with_runs(
            [TextRun(text="ok", link="https://example.com")]
        )
        assert "[ok](https://example.com)" in self._export_md(doc)

    def test_picture_item_unsafe_uri_dropped(self) -> None:
        pic = PictureItem(
            asset_id="a1",
            caption="cap",
        )
        doc = Document(
            title="t",
            items=[pic],
            body=[pic.id],
            assets=[
                Asset(
                    id="a1",
                    uri="javascript:alert(1)",
                    media_type="image/png",
                )
            ],
        )
        html = self._export_html(doc)
        assert "<img" not in html
        assert "cap" in html
