# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Acceptance tests for the M4.3 HTML parser."""

from __future__ import annotations

import io
from typing import Any

import pytest
from pydantic import ValidationError

from udr_core.models.document import Document
from udr_core.models.elements import (
    ExtensionItem,
    GroupItem,
    PictureItem,
    SectionItem,
    TableItem,
    TextItem,
)
from udr_core.parsers.base import ParserContext
from udr_core.parsers.html import HtmlOptions, HtmlParser
from udr_core.parsers.registry import ParserRegistry
from udr_core.theme import render_html


def parse_html(
    text: str,
    *,
    options: HtmlOptions | None = None,
    name: str = "doc.html",
) -> Document:
    registry = ParserRegistry([HtmlParser()])
    return registry.parse(
        io.BytesIO(text.encode("utf-8")),
        source_name=name,
        options=options,
        context=ParserContext(source_name=name),
    )


def by_id(document: Document) -> dict[Any, Any]:
    return {item.id: item for item in document.items}


def texts(document: Document) -> list[str]:
    return [
        item.text
        for item in document.items
        if isinstance(item, TextItem) and item.layer == "body"
    ]


class TestDocumentMetadata:
    def test_title_from_title_element(self) -> None:
        doc = parse_html("<html><head><title>My Page</title></head>"
                         "<body><p>x</p></body></html>")
        assert doc.title == "My Page"

    def test_title_falls_back_to_first_h1(self) -> None:
        doc = parse_html("<body><h1>Heading Title</h1><p>x</p></body>")
        assert doc.title == "Heading Title"

    def test_language_from_html_lang(self) -> None:
        doc = parse_html('<html lang="bn"><body><p>বাংলা</p></body></html>')
        assert doc.language == "bn"

    def test_head_content_is_not_body_content(self) -> None:
        doc = parse_html(
            "<html><head><title>T</title><style>p{color:red}</style>"
            "<script>evil()</script></head><body><p>visible</p></body></html>"
        )
        assert texts(doc) == ["visible"]


class TestSections:
    def test_h1_becomes_section(self) -> None:
        doc = parse_html("<body><h1>Title</h1><p>Body.</p></body>")
        sections = [i for i in doc.items if isinstance(i, SectionItem)]
        assert len(sections) == 1
        assert sections[0].level == 1
        assert sections[0].title == "Title"
        assert doc.body == [sections[0].id]

    def test_heading_hierarchy_nests(self) -> None:
        doc = parse_html(
            "<body><h1>A</h1><p>a</p><h2>B</h2><p>b</p><h3>C</h3><p>c</p>"
            "<h2>D</h2><p>d</p></body>"
        )
        sections = {i.title: i for i in doc.items if isinstance(i, SectionItem)}
        a, b, c, d = sections["A"], sections["B"], sections["C"], sections["D"]
        assert b.id in a.children and c.id in b.children
        assert d.id in a.children and d.id not in b.children
        # Content lands inside the innermost open section.
        c_text = next(i for i in doc.items if getattr(i, "text", "") == "c")
        assert c_text.id in c.children

    def test_headings_inside_section_element_become_sections(self) -> None:
        doc = parse_html(
            "<body><main><h1>Main</h1><section><h2>Sub</h2>"
            "<p>inner</p></section></main></body>"
        )
        sections = [i for i in doc.items if isinstance(i, SectionItem)]
        titles = {s.title for s in sections}
        assert titles == {"Main", "Sub"}
        sub = next(s for s in sections if s.title == "Sub")
        inner = next(i for i in doc.items if getattr(i, "text", "") == "inner")
        assert inner.id in sub.children

    def test_inline_formatting_in_heading(self) -> None:
        doc = parse_html("<body><h2>A <em>styled</em> head</h2></body>")
        section = next(i for i in doc.items if isinstance(i, SectionItem))
        assert section.title == "A styled head"
        assert section.title_runs is not None
        assert any(r.italic and r.text == "styled" for r in section.title_runs)


class TestInlineFormatting:
    def test_runs_preserve_styles(self) -> None:
        doc = parse_html(
            "<body><p>plain <strong>bold</strong> <em>it</em> "
            "<code>c()</code> <del>gone</del></p></body>"
        )
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert para.runs is not None
        by_text = {r.text: r for r in para.runs}
        assert by_text["bold"].bold
        assert by_text["it"].italic
        assert by_text["c()"].code
        assert by_text["gone"].strike

    def test_nested_styles_combine(self) -> None:
        doc = parse_html("<body><p><strong>bold <em>both</em></strong></p></body>")
        para = next(i for i in doc.items if isinstance(i, TextItem))
        runs = {r.text: r for r in (para.runs or [])}
        assert runs["both"].bold and runs["both"].italic

    def test_links_resolve_against_base_url(self) -> None:
        doc = parse_html(
            '<body><p><a href="page.html">rel</a> '
            '<a href="https://x.test/a">abs</a></p></body>',
            options=HtmlOptions(base_url="https://ex.com/docs/"),
        )
        para = next(i for i in doc.items if isinstance(i, TextItem))
        links = {r.text: r.link for r in (para.runs or []) if r.link}
        assert links["rel"] == "https://ex.com/docs/page.html"
        assert links["abs"] == "https://x.test/a"

    def test_link_title_preserved(self) -> None:
        doc = parse_html(
            '<body><p><a href="/x" title="hint">t</a></p></body>'
        )
        para = next(i for i in doc.items if isinstance(i, TextItem))
        run = next(r for r in (para.runs or []) if r.link)
        assert run.link_title == "hint"

    def test_plain_paragraph_has_no_runs(self) -> None:
        doc = parse_html("<body><p>just text</p></body>")
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert para.runs is None

    def test_whitespace_collapses(self) -> None:
        doc = parse_html("<body><p>a\n   b\t\tc</p></body>")
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert para.text == "a b c"

    def test_br_produces_newline(self) -> None:
        doc = parse_html("<body><p>line one<br>line two</p></body>")
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert para.text == "line one\nline two"

    def test_unknown_inline_elements_are_transparent(self) -> None:
        doc = parse_html("<body><p>a <custom-el>b</custom-el> c</p></body>")
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert "a b c" in para.text


class TestSecurity:
    def test_script_and_style_never_reach_document(self) -> None:
        doc = parse_html(
            "<body><p>ok</p><script>alert(1)</script>"
            "<style>body{display:none}</style>"
            "<p>after</p><script src='evil.js'></script></body>"
        )
        assert "alert" not in " ".join(texts(doc))
        assert "display" not in " ".join(texts(doc))
        assert texts(doc) == ["ok", "after"]

    def test_event_handler_attributes_ignored(self) -> None:
        doc = parse_html(
            '<body><p onclick="steal()">x</p>'
            '<img src="a.png" onerror="steal()"></body>'
        )
        assert "steal" not in " ".join(texts(doc))

    def test_javascript_links_become_plain_text(self) -> None:
        doc = parse_html(
            '<body><p><a href="javascript:alert(1)">click</a></p></body>'
        )
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert para.text == "click"
        assert para.runs is None or all(r.link is None for r in para.runs)

    def test_javascript_link_with_embedded_tab_blocked(self) -> None:
        doc = parse_html(
            '<body><p><a href="java\tscript:alert(1)">x</a></p></body>'
        )
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert all(r.link is None for r in (para.runs or []))

    def test_data_uri_link_blocked_but_image_asset_kept(self) -> None:
        doc = parse_html(
            '<body><p><a href="data:text/html,<script>">x</a> '
            '<img src="data:image/png;base64,AAA"></p></body>'
        )
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert all(r.link is None for r in (para.runs or []))
        images = [r for r in (para.runs or []) if r.image]
        assert images and images[0].image.startswith("data:image/png")

    def test_no_remote_fetching(self) -> None:
        doc = parse_html(
            '<body><img src="https://evil.test/track.png">'
            '<p><a href="https://evil.test/x">l</a></p></body>'
        )
        # Assets record URIs only; nothing is fetched during parse.
        assert all(a.uri.startswith("https://evil.test/") for a in doc.assets)


class TestLists:
    def test_unordered_list(self) -> None:
        doc = parse_html("<body><ul><li>a</li><li>b</li></ul></body>")
        group = next(i for i in doc.items if isinstance(i, GroupItem)
                     and i.role == "list")
        assert group.metadata["list_style"] == "unordered"
        items = by_id(doc)
        texts_in_list = [items[c].text for c in group.children]
        assert texts_in_list == ["a", "b"]
        assert all(items[c].role == "list_item" for c in group.children)

    def test_ordered_list_with_start(self) -> None:
        doc = parse_html('<body><ol start="5"><li>a</li><li>b</li></ol></body>')
        group = next(i for i in doc.items if isinstance(i, GroupItem)
                     and i.role == "list")
        assert group.metadata["list_style"] == "ordered"
        assert group.metadata["start"] == 5

    def test_nested_list_stays_inside_item(self) -> None:
        doc = parse_html(
            "<body><ul><li>one</li><li>two<ul><li>deep</li></ul></li></ul></body>"
        )
        items = by_id(doc)
        lists = [i for i in doc.items if isinstance(i, GroupItem)
                 and i.role == "list"]
        outer = max(lists, key=lambda g: len(g.children))
        wrapper = items[outer.children[1]]
        assert isinstance(wrapper, GroupItem)
        inner_list = next(c for c in (items[c] for c in wrapper.children)
                          if isinstance(c, GroupItem) and c.role == "list")
        deep = items[inner_list.children[0]]
        assert deep.text == "deep"

    def test_task_list_checkboxes(self) -> None:
        doc = parse_html(
            '<body><ul>'
            '<li><input type="checkbox" checked> done</li>'
            '<li><input type="checkbox"> todo</li>'
            "</ul></body>"
        )
        states = {
            item.text: item.metadata.get("task_state")
            for item in doc.items
            if isinstance(item, TextItem)
        }
        assert states["done"] == "checked"
        assert states["todo"] == "unchecked"

    def test_malformed_nested_li_does_not_escape_list(self) -> None:
        # Missing </li> before nested <ul>: scope rules keep 'deep' inside.
        doc = parse_html(
            "<body><ul><li>one<li>two<ul><li>deep</ul></body>"
        )
        lists = [i for i in doc.items
                 if isinstance(i, GroupItem) and i.role == "list"]
        assert len(lists) == 2
        outer = max(lists, key=lambda g: len(g.children))
        # 'deep' must be reachable only through the nested list.
        deep = next(i for i in doc.items if getattr(i, "text", "") == "deep")
        inner = next(g for g in lists if g is not outer)
        assert deep.id in inner.children
        assert inner.id not in outer.children


class TestTables:
    def test_simple_table_with_header(self) -> None:
        doc = parse_html(
            "<body><table><thead><tr><th>Name</th><th>Age</th></tr></thead>"
            "<tbody><tr><td>Ada</td><td>36</td></tr></tbody></table></body>"
        )
        table = next(i for i in doc.items if isinstance(i, TableItem))
        assert table.header_row_count == 1
        assert len(table.rows) == 2
        head = table.rows[0].cells
        assert all(c.is_header for c in head)
        assert [c.text for c in head] == ["Name", "Age"]

    def test_rowspan_and_colspan(self) -> None:
        doc = parse_html(
            "<body><table><tr><td rowspan='2'>a</td>"
            "<td colspan='2'>b</td></tr>"
            "<tr><td>c</td><td>d</td></tr></table></body>"
        )
        table = next(i for i in doc.items if isinstance(i, TableItem))
        first = table.rows[0].cells
        assert first[0].row_span == 2
        assert first[1].column_span == 2

    def test_column_alignment(self) -> None:
        doc = parse_html(
            "<body><table><tr><td align='left'>a</td>"
            "<td style='text-align: center'>b</td></tr></table></body>"
        )
        table = next(i for i in doc.items if isinstance(i, TableItem))
        assert table.metadata["column_align"] == ["left", "center"]

    def test_table_caption(self) -> None:
        doc = parse_html(
            "<body><table><caption>My cap</caption>"
            "<tr><td>x</td></tr></table></body>"
        )
        table = next(i for i in doc.items if isinstance(i, TableItem))
        assert table.caption == "My cap"

    def test_table_cell_inline_runs(self) -> None:
        doc = parse_html(
            "<body><table><tr><td><strong>bold</strong> cell</td></tr></table></body>"
        )
        table = next(i for i in doc.items if isinstance(i, TableItem))
        cell = table.rows[0].cells[0]
        assert cell.runs is not None
        assert any(r.bold for r in cell.runs)


class TestFiguresAndImages:
    def test_figure_with_caption_merges(self) -> None:
        doc = parse_html(
            '<body><figure><img src="pic.png" alt="A">'
            "<figcaption>Cap</figcaption></figure></body>"
        )
        pic = next(i for i in doc.items if isinstance(i, PictureItem))
        assert pic.caption == "Cap"
        assert pic.alt_text == "A"

    def test_image_creates_asset_not_fetch(self) -> None:
        doc = parse_html('<body><img src="photos/cat.png"></body>')
        pic = next(i for i in doc.items if isinstance(i, PictureItem))
        asset = next(a for a in doc.assets if a.id == pic.asset_id)
        assert asset.uri == "photos/cat.png"
        assert asset.media_type == "image/png"

    def test_image_src_resolves_base_url(self) -> None:
        doc = parse_html(
            '<body><img src="/img/a.jpg"></body>',
            options=HtmlOptions(base_url="https://ex.com/site/"),
        )
        pic = next(i for i in doc.items if isinstance(i, PictureItem))
        asset = next(a for a in doc.assets if a.id == pic.asset_id)
        assert asset.uri == "https://ex.com/img/a.jpg"

    def test_data_uri_image_media_type(self) -> None:
        doc = parse_html(
            '<body><img src="data:image/webp;base64,AAA"></body>'
        )
        asset = doc.assets[0]
        assert asset.media_type == "image/webp"

    def test_inline_image_becomes_run(self) -> None:
        doc = parse_html(
            '<body><p>before <img src="i.png" alt="icon"> after</p></body>'
        )
        para = next(i for i in doc.items if isinstance(i, TextItem))
        images = [r for r in (para.runs or []) if r.image]
        assert len(images) == 1
        assert images[0].image_alt == "icon"

    def test_image_without_src_falls_back_to_alt_text(self) -> None:
        doc = parse_html('<body><img alt="no source"></body>')
        assert "no source" in texts(doc)

    def test_picture_in_paragraph_links_to_asset(self) -> None:
        doc = parse_html(
            '<body><figure><img src="a.png"><figcaption>C</figcaption>'
            "<p>extra</p></figure></body>"
        )
        group = next(i for i in doc.items if isinstance(i, GroupItem)
                     and i.role == "figure")
        assert len(group.children) >= 2


class TestFurniture:
    def test_header_footer_nav_become_furniture(self) -> None:
        doc = parse_html(
            "<body><header><p>top</p></header><main><p>body</p></main>"
            "<footer><p>bottom</p></footer><nav><p>menu</p></nav></body>"
        )
        layers = {i.layer for i in doc.items if isinstance(i, TextItem)}
        assert "header" in layers and "footer" in layers and "nav" in layers
        body_texts = [i.text for i in doc.items
                      if isinstance(i, TextItem) and i.layer == "body"]
        assert "body" in body_texts
        assert "top" not in body_texts and "bottom" not in body_texts

    def test_nav_inside_article_stays_body(self) -> None:
        doc = parse_html(
            "<body><article><nav><p>in-article nav</p></nav>"
            "<p>content</p></article></body>"
        )
        nav_text = next(i for i in doc.items
                        if getattr(i, "text", "") == "in-article nav")
        assert nav_text.layer == "body"

    def test_furniture_empty_when_disabled(self) -> None:
        doc = parse_html(
            "<body><header><p>top</p></header><p>body</p></body>",
            options=HtmlOptions(furniture_tags=()),
        )
        assert all(i.layer == "body" for i in doc.items)
        assert not doc.furniture

    def test_furniture_links_keep_runs(self) -> None:
        doc = parse_html(
            '<body><nav><a href="/home">Home</a></nav><p>x</p></body>'
        )
        link = next(i for i in doc.items
                    if isinstance(i, TextItem) and i.layer == "nav")
        assert link.runs and link.runs[0].link == "/home"


class TestBlocks:
    def test_blockquote(self) -> None:
        doc = parse_html("<body><blockquote><p>wise words</p></blockquote></body>")
        quoted = [i for i in doc.items if getattr(i, "text", "") == "wise words"]
        assert quoted and quoted[0].role == "quote"

    def test_pre_becomes_code_block_extension(self) -> None:
        doc = parse_html(
            '<body><pre><code class="language-python">x = 1\n</code></pre></body>'
        )
        ext = next(i for i in doc.items if isinstance(i, ExtensionItem))
        assert ext.plugin == "udr.html" and ext.name == "code_block"
        assert ext.data["code"] == "x = 1"
        assert ext.data["language"] == "python"

    def test_hr_becomes_thematic_break(self) -> None:
        doc = parse_html("<body><p>a</p><hr><p>b</p></body>")
        ext = next(i for i in doc.items if isinstance(i, ExtensionItem))
        assert ext.name == "thematic_break"

    def test_definition_list(self) -> None:
        doc = parse_html(
            "<body><dl><dt>Term</dt><dd>Def <em>one</em></dd></dl></body>"
        )
        group = next(i for i in doc.items if isinstance(i, GroupItem)
                     and i.metadata.get("definition_list"))
        term = next(i for i in doc.items if getattr(i, "text", "") == "Term")
        assert term.metadata.get("def_term") is True
        definition = next(i for i in doc.items
                          if getattr(i, "text", "") == "Def one")
        assert definition.id in group.children

    def test_div_is_transparent(self) -> None:
        doc = parse_html("<body><div><div><p>deep</p></div></div></body>")
        assert texts(doc) == ["deep"]

    def test_section_element_wraps_in_group(self) -> None:
        doc = parse_html(
            "<body><section><h2>T</h2><p>content</p></section></body>"
        )
        group = next(i for i in doc.items if isinstance(i, GroupItem)
                     and i.metadata.get("tag") == "section")
        assert group.children


class TestMalformedAndRobustness:
    def test_unclosed_tags_recover(self) -> None:
        doc = parse_html("<body><p>one<p>two<ul><li>a<li>b</ul></body>")
        assert "one" in texts(doc) and "two" in texts(doc)

    def test_stray_end_tags_ignored(self) -> None:
        doc = parse_html("<body></div></span><p>ok</p></body>")
        assert texts(doc) == ["ok"]

    def test_truncated_document(self) -> None:
        doc = parse_html("<body><div><p>cut off mid")
        assert "cut off mid" in texts(doc)

    def test_empty_document(self) -> None:
        doc = parse_html("")
        assert doc.items == []
        assert doc.body == []

    def test_fragment_without_html_body(self) -> None:
        doc = parse_html("<h1>Frag</h1><p>para</p>")
        assert doc.title == "Frag"
        assert any(isinstance(i, SectionItem) for i in doc.items)

    def test_pathological_nesting_recovers(self) -> None:
        doc = parse_html("<div>" * 5000 + "deep" + "</div>" * 5000)
        assert "deep" in texts(doc)

    def test_max_nesting_drops_deep_wrappers(self) -> None:
        doc = parse_html(
            "<div>" * 10 + "<span>leaf</span>" + "</div>" * 10,
            options=HtmlOptions(max_nesting=3),
        )
        # Content beyond the depth budget is preserved as flow text.
        assert "leaf" in texts(doc)

    def test_max_nesting_is_bounded(self) -> None:
        with pytest.raises(ValidationError):
            HtmlOptions(max_nesting=0)
        with pytest.raises(ValidationError):
            HtmlOptions(max_nesting=1000)

    def test_unicode_and_bangla(self) -> None:
        doc = parse_html("<body><p>বাংলা <strong>টেক্সট</strong> — café</p></body>")
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert "বাংলা" in para.text and "café" in para.text
        assert any(r.bold and "টেক্সট" in r.text for r in (para.runs or []))

    def test_entities_decoded(self) -> None:
        doc = parse_html("<body><p>fish &amp; chips &lt;ok&gt;</p></body>")
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert para.text == "fish & chips <ok>"

    def test_deterministic_across_runs(self) -> None:
        html = (
            "<body><h1>T</h1><p>a <b>b</b></p><ul><li>x</li></ul>"
            "<table><tr><td>1</td></tr></table></body>"
        )
        first = parse_html(html)
        second = parse_html(html)
        sig1 = [
            (i.kind, getattr(i, "role", ""), getattr(i, "text", ""))
            for i in first.items
        ]
        sig2 = [
            (i.kind, getattr(i, "role", ""), getattr(i, "text", ""))
            for i in second.items
        ]
        assert sig1 == sig2
        assert [a.uri for a in first.assets] == [a.uri for a in second.assets]

    def test_provenance_records_source_and_lines(self) -> None:
        doc = parse_html("<body>\n<p>para</p>\n</body>")
        para = next(i for i in doc.items if isinstance(i, TextItem))
        assert para.provenance
        record = para.provenance[0]
        assert record.source_id == doc.sources[0].id
        assert record.extractor == "html"
        assert record.extraction_method == "html"
        assert para.metadata["source_lines"]["start"] >= 1

    def test_source_sha256_present(self) -> None:
        doc = parse_html("<body><p>x</p></body>", name="page.html")
        source = doc.sources[0]
        assert len(source.sha256) == 64
        assert source.filename == "page.html"


class TestThemeRendering:
    def test_renders_through_default_theme(self) -> None:
        doc = parse_html(
            "<body><h1>Title</h1><p>Hello <strong>world</strong></p>"
            "<ul><li>item</li></ul></body>"
        )
        html = render_html(doc, "udr-default")
        assert "<h1" in html or "Title" in html
        assert "<strong>world</strong>" in html
        assert "<li" in html

    def test_renders_dark_variant(self) -> None:
        doc = parse_html("<body><h1>T</h1><p>x</p></body>")
        light = render_html(doc, "udr-default")
        dark = render_html(doc, "udr-default", design_system="editorial-dark")
        assert light != dark
        assert "dark" in dark.lower() or ":root" in dark
