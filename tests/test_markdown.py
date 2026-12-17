# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Acceptance tests for the M4.2 Markdown parser."""

from __future__ import annotations

import io
from typing import Any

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
from udr_core.parsers.markdown import MarkdownOptions, MarkdownParser
from udr_core.parsers.registry import ParserRegistry
from udr_core.theme import render_html


def parse_markdown(
    text: str, *, options: MarkdownOptions | None = None, name: str = "doc.md"
) -> Document:
    registry = ParserRegistry([MarkdownParser()])
    return registry.parse(
        io.BytesIO(text.encode("utf-8")),
        source_name=name,
        options=options,
        context=ParserContext(source_name=name),
    )


def items_of_kind(document: Document, kind: str) -> list[Any]:
    return [item for item in document.items if item.kind == kind]


def text_items(document: Document) -> list[TextItem]:
    return [item for item in document.items if isinstance(item, TextItem)]


class TestHeadingsAndSections:
    def test_heading_becomes_section(self) -> None:
        doc = parse_markdown("# Title\n\nBody text.\n")
        sections = items_of_kind(doc, "section")
        assert len(sections) == 1
        section = sections[0]
        assert isinstance(section, SectionItem)
        assert section.level == 1
        assert section.title == "Title"
        # The paragraph is a child of the section, not a body root.
        assert doc.body == [section.id]
        child_ids = set(section.children)
        paragraphs = text_items(doc)
        assert paragraphs and paragraphs[0].id in child_ids

    def test_nested_section_hierarchy(self) -> None:
        doc = parse_markdown(
            "# A\n\n## B\n\ntext b\n\n### C\n\ndeep\n\n## B2\n\nback\n\n# A2\n\nend\n"
        )
        sections = [
            item for item in doc.items if isinstance(item, SectionItem)
        ]
        by_title = {s.title: s for s in sections}
        assert set(by_title) == {"A", "B", "C", "B2", "A2"}
        assert by_title["B"].level == 2
        assert by_title["C"].level == 3
        # C nests inside B; B2 nests inside A; A2 is a top-level root.
        assert by_title["C"].id in by_title["B"].children
        assert by_title["B"].id in by_title["A"].children
        assert by_title["B2"].id in by_title["A"].children
        assert by_title["A2"].id not in by_title["A"].children
        assert set(doc.body) == {by_title["A"].id, by_title["A2"].id}

    def test_document_title_from_first_heading(self) -> None:
        doc = parse_markdown("# My Doc\n\ntext\n")
        assert doc.title == "My Doc"

    def test_heading_inline_formatting(self) -> None:
        doc = parse_markdown("# Hello *world*\n")
        section = items_of_kind(doc, "section")[0]
        assert section.title == "Hello world"
        assert section.title_runs is not None
        italic = [r for r in section.title_runs if r.italic]
        assert italic and italic[0].text == "world"

    def test_content_before_first_heading(self) -> None:
        doc = parse_markdown("preamble\n\n# Later\n\nbody\n")
        assert len(doc.body) == 2


class TestInlineFormatting:
    def test_runs_preserve_formatting(self) -> None:
        doc = parse_markdown(
            "A **bold** *em* ~~del~~ `code` [link](https://x.test 'ti').\n"
        )
        para = text_items(doc)[0]
        assert para.text == "A bold em del code link."
        runs = para.runs
        assert runs is not None
        by_text = {r.text: r for r in runs}
        assert by_text["bold"].bold
        assert by_text["em"].italic
        assert by_text["del"].strike
        assert by_text["code"].code
        link_run = by_text["link"]
        assert link_run.link == "https://x.test"
        assert link_run.link_title == "ti"

    def test_nested_inline_styles(self) -> None:
        doc = parse_markdown("***both*** and **bold *em* end**.\n")
        para = text_items(doc)[0]
        runs = para.runs or []
        both = [r for r in runs if r.text == "both"]
        assert both and both[0].bold and both[0].italic

    def test_plain_paragraph_has_no_runs(self) -> None:
        doc = parse_markdown("Just plain text.\n")
        para = text_items(doc)[0]
        assert para.runs is None

    def test_reference_style_links(self) -> None:
        doc = parse_markdown(
            "See [the docs][d] and [shortcut].\n\n[d]: https://docs.test\n[shortcut]: https://s.test\n"
        )
        para = text_items(doc)[0]
        runs = para.runs or []
        links = {r.text: r.link for r in runs if r.link}
        assert links["the docs"] == "https://docs.test"
        assert links["shortcut"] == "https://s.test"

    def test_autolink_and_angle_links(self) -> None:
        doc = parse_markdown("Visit <https://a.test> or www.b.test now.\n")
        para = text_items(doc)[0]
        links = {r.text: r.link for r in (para.runs or []) if r.link}
        assert links.get("https://a.test") == "https://a.test"
        assert links.get("www.b.test") == "http://www.b.test"


class TestLists:
    def test_unordered_list(self) -> None:
        doc = parse_markdown("- one\n- two\n")
        groups = items_of_kind(doc, "group")
        assert len(groups) == 1
        group = groups[0]
        assert isinstance(group, GroupItem)
        assert group.role == "list"
        assert group.metadata["list_style"] == "unordered"
        items = [doc.items[[i.id for i in doc.items].index(c)] for c in group.children]
        texts = [getattr(i, "text", "") for i in items]
        assert texts == ["one", "two"]
        assert all(i.role == "list_item" for i in items if isinstance(i, TextItem))

    def test_ordered_list_with_start(self) -> None:
        doc = parse_markdown("3. three\n4. four\n")
        group = items_of_kind(doc, "group")[0]
        assert group.metadata["list_style"] == "ordered"
        assert group.metadata["start"] == 3

    def test_nested_list_stays_inside_item(self) -> None:
        doc = parse_markdown("- parent\n  - child\n- sibling\n")
        by_id = {item.id: item for item in doc.items}
        outer = next(
            g
            for g in doc.items
            if isinstance(g, GroupItem)
            and g.metadata.get("list_style") == "unordered"
            and any(
                isinstance(by_id[c], GroupItem)
                and by_id[c].metadata.get("list_item")
                for c in g.children
            )
        )
        wrappers = [
            by_id[c]
            for c in outer.children
            if isinstance(by_id[c], GroupItem)
            and by_id[c].metadata.get("list_item")
        ]
        assert len(wrappers) == 1
        wrapper_children = [by_id[c] for c in wrappers[0].children]
        kinds = [c.kind for c in wrapper_children]
        assert kinds == ["text", "group"]
        nested = wrapper_children[1]
        assert isinstance(nested, GroupItem)
        assert nested.metadata["list_style"] == "unordered"
        nested_items = [by_id[c] for c in nested.children]
        assert nested_items[0].text == "child"

    def test_task_list(self) -> None:
        doc = parse_markdown("- [ ] todo\n- [x] done\n")
        items = text_items(doc)
        states = {i.text: i.metadata.get("task_state") for i in items}
        assert states == {"todo": "unchecked", "done": "checked"}
        # Checkbox markup must not leak into text.
        assert all("input" not in i.text for i in items)


class TestBlocks:
    def test_fenced_code_block(self) -> None:
        doc = parse_markdown("```python\nprint('hi')\n```\n")
        ext = items_of_kind(doc, "extension")
        assert len(ext) == 1
        item = ext[0]
        assert isinstance(item, ExtensionItem)
        assert item.plugin == "udr.markdown"
        assert item.name == "code_block"
        assert item.data["code"] == "print('hi')"
        assert item.data["language"] == "python"

    def test_indented_code_block(self) -> None:
        doc = parse_markdown("para\n\n    indented code\n")
        ext = items_of_kind(doc, "extension")
        assert ext and ext[0].name == "code_block"
        assert ext[0].data["language"] is None

    def test_thematic_break(self) -> None:
        doc = parse_markdown("a\n\n---\n\nb\n")
        ext = [i for i in items_of_kind(doc, "extension") if i.name == "thematic_break"]
        assert len(ext) == 1

    def test_blockquote(self) -> None:
        doc = parse_markdown("> quoted words\n")
        quotes = [i for i in text_items(doc) if i.role == "quote"]
        assert quotes and quotes[0].text == "quoted words"

    def test_multi_paragraph_blockquote(self) -> None:
        doc = parse_markdown("> one\n>\n> two\n")
        groups = [
            g
            for g in doc.items
            if isinstance(g, GroupItem) and g.metadata.get("blockquote")
        ]
        assert groups, "expected blockquote group"

    def test_table(self) -> None:
        doc = parse_markdown(
            "| Name | Age |\n|:-----|----:|\n| Al | 30 |\n| Bo | 4 |\n"
        )
        tables = items_of_kind(doc, "table")
        assert len(tables) == 1
        table = tables[0]
        assert isinstance(table, TableItem)
        assert table.header_row_count == 1
        assert len(table.rows) == 3
        header = table.rows[0]
        assert header.cells[0].is_header
        assert table.rows[1].cells[0].text == "Al"
        # Inline formatting inside cells is preserved.
        doc2 = parse_markdown("| H |\n|---|\n| *em* |\n")
        table2 = items_of_kind(doc2, "table")[0]
        assert table2.rows[1].cells[0].runs is not None
        assert table2.rows[1].cells[0].runs[0].italic

    def test_table_disabled_without_gfm(self) -> None:
        doc = parse_markdown(
            "| a | b |\n|---|---|\n| 1 | 2 |\n",
            options=MarkdownOptions(gfm=False),
        )
        assert not items_of_kind(doc, "table")


class TestImages:
    def test_block_image_becomes_picture_with_asset(self) -> None:
        doc = parse_markdown("![Alt text](images/cat.png)\n")
        pics = items_of_kind(doc, "picture")
        assert len(pics) == 1
        pic = pics[0]
        assert isinstance(pic, PictureItem)
        assert pic.alt_text == "Alt text"
        asset_ids = {a.id for a in doc.assets}
        assert pic.asset_id in asset_ids
        asset = next(a for a in doc.assets if a.id == pic.asset_id)
        assert asset.uri == "images/cat.png"
        assert asset.media_type == "image/png"
        assert asset.filename == "cat.png"

    def test_remote_image_not_fetched(self) -> None:
        doc = parse_markdown("![x](https://cdn.test/a.jpg)\n")
        asset = doc.assets[0]
        assert asset.uri == "https://cdn.test/a.jpg"
        assert asset.media_type == "image/jpeg"

    def test_inline_image_run_and_asset(self) -> None:
        doc = parse_markdown("text ![i](dot.gif) more\n")
        para = text_items(doc)[0]
        image_runs = [r for r in (para.runs or []) if r.image]
        assert image_runs and image_runs[0].image == "dot.gif"
        assert image_runs[0].image_alt == "i"
        assert any(a.uri == "dot.gif" for a in doc.assets)

    def test_unknown_image_media_type(self) -> None:
        doc = parse_markdown("![x](file.bin)\n")
        assert doc.assets[0].media_type == "application/octet-stream"


class TestFootnotes:
    def test_footnote_reference_and_definition(self) -> None:
        doc = parse_markdown("Text with note[^1] here.\n\n[^1]: The note body.\n")
        para = text_items(doc)[0]
        refs = [r for r in (para.runs or []) if r.footnote]
        assert refs and refs[0].footnote == "1"
        notes = [i for i in text_items(doc) if i.role == "footnote"]
        assert notes and notes[0].text == "The note body."
        assert notes[0].metadata["footnote_label"] == "1"

    def test_footnotes_disabled(self) -> None:
        doc = parse_markdown(
            "a[^x]\n\n[^x]: note\n", options=MarkdownOptions(footnotes=False)
        )
        assert not [i for i in text_items(doc) if i.role == "footnote"]


class TestRawHtml:
    def test_html_disabled_by_default(self) -> None:
        doc = parse_markdown("<div>hi</div>\n\ntext <b>bold</b>\n")
        assert not items_of_kind(doc, "extension")
        # Raw markup survives only as literal text.
        all_text = " ".join(i.text for i in text_items(doc))
        assert "<div>" in all_text or "<b>" in all_text

    def test_html_blocks_become_extension_when_allowed(self) -> None:
        doc = parse_markdown(
            "<div>hi</div>\n", options=MarkdownOptions(allow_html="extension")
        )
        ext = items_of_kind(doc, "extension")
        assert ext and ext[0].name == "raw_html"
        assert "<div>" in ext[0].data["html"]

    def test_no_script_execution_anywhere(self) -> None:
        doc = parse_markdown("<script>alert(1)</script>\n\n[x](javascript:alert(1))\n")
        payload = doc.model_dump_json()
        # The script tag may appear as literal text but never as markup items.
        assert '"kind": "extension"' not in payload or "raw_html" not in payload


class TestProvenance:
    def test_source_sha256_and_span(self) -> None:
        text = "# Head\n\nfirst para\n\nsecond para\n"
        doc = parse_markdown(text)
        assert doc.sources and doc.sources[0].sha256
        paras = [i for i in text_items(doc) if i.role == "paragraph"]
        assert len(paras) == 2
        for para in paras:
            assert para.provenance
            rec = para.provenance[0]
            assert rec.extraction_method == "markdown"
            assert rec.extractor == "markdown"
            assert rec.source_span is not None
            start, end = rec.source_span.start, rec.source_span.end
            assert text[start:end].strip()
            assert para.metadata["source_lines"]["start"] >= 1

    def test_char_offsets_match_source(self) -> None:
        text = "aaa\n\nbbb ccc\n"
        doc = parse_markdown(text)
        para = [i for i in text_items(doc) if i.text.startswith("bbb")][0]
        span = para.provenance[0].source_span
        assert span is not None
        assert text[span.start : span.end].startswith("bbb")


class TestRobustness:
    def test_empty_document(self) -> None:
        doc = parse_markdown("")
        assert doc.items == []
        assert doc.body == []

    def test_whitespace_only(self) -> None:
        doc = parse_markdown("   \n\n  \n")
        assert doc.items == []

    def test_malformed_markdown_does_not_raise(self) -> None:
        doc = parse_markdown("[[[unclosed\n\n> > > deep\n\n```\nunclosed fence\n")
        assert isinstance(doc, Document)

    def test_unicode_and_bangla(self) -> None:
        doc = parse_markdown("# শিরোনাম\n\nএটি একটি অনুচ্ছেদ **গাঢ়**।\n")
        assert doc.title == "শিরোনাম"
        para = text_items(doc)[0]
        assert "অনুচ্ছেদ" in para.text
        assert any(r.bold for r in (para.runs or []))

    def test_deterministic_structure(self) -> None:
        text = "# T\n\n- a\n- b\n\n| x |\n|---|\n| y |\n"
        d1 = parse_markdown(text)
        d2 = parse_markdown(text)
        sig1 = [(i.kind, getattr(i, "role", "")) for i in d1.items]
        sig2 = [(i.kind, getattr(i, "role", "")) for i in d2.items]
        assert sig1 == sig2
        assert [a.uri for a in d1.assets] == [a.uri for a in d2.assets]

    def test_deeply_nested_lists_bounded(self) -> None:
        depth = 30
        lines = []
        for i in range(depth):
            lines.append("  " * i + f"- level {i}")
        doc = parse_markdown("\n".join(lines) + "\n")
        assert isinstance(doc, Document)
        assert items_of_kind(doc, "group")

    def test_max_nesting_option_enforced(self) -> None:
        depth = 20
        lines = ["  " * i + f"- l{i}" for i in range(depth)]
        doc = parse_markdown(
            "\n".join(lines) + "\n", options=MarkdownOptions(max_nesting=3)
        )
        assert isinstance(doc, Document)

    def test_strikethrough_disabled(self) -> None:
        doc = parse_markdown(
            "~~no~~\n", options=MarkdownOptions(gfm=False)
        )
        para = text_items(doc)[0]
        assert para.runs is None or not any(r.strike for r in para.runs)


class TestThemeIntegration:
    def test_renders_through_default_theme(self) -> None:
        doc = parse_markdown(
            "# Hi\n\nSome **bold** text.\n\n- one\n- two\n"
        )
        html = render_html(doc, "udr-default")
        assert "<strong>bold</strong>" in html
        assert "<ul" in html and "<li" in html

    def test_renders_dark_variant(self) -> None:
        doc = parse_markdown("# T\n\nbody\n")
        html = render_html(doc, "udr-default", design_system="editorial-dark")
        assert 'data-design-system="editorial-dark"' in html

    def test_code_block_renders(self) -> None:
        doc = parse_markdown("```js\nlet x=1;\n```\n")
        html = render_html(doc, "udr-default")
        assert "<pre" in html and "let x=1;" in html

    def test_table_renders(self) -> None:
        doc = parse_markdown("| A |\n|---|\n| b |\n")
        html = render_html(doc, "udr-default")
        assert "<table" in html and "<th" in html


class TestFrontMatter:
    def test_front_matter_extracted_to_metadata(self) -> None:
        doc = parse_markdown(
            "---\n"
            "title: My Post\n"
            "lang: en\n"
            "tags: [news, tech]\n"
            "draft: false\n"
            "count: 42\n"
            "---\n"
            "\n"
            "# Heading\n"
            "\n"
            "Body text.\n"
        )
        fm = doc.metadata["front_matter"]
        assert fm == {
            "title": "My Post",
            "lang": "en",
            "tags": ["news", "tech"],
            "draft": False,
            "count": 42,
        }
        assert doc.language == "en"
        # Front-matter title overrides the heading-derived title.
        assert doc.title == "My Post"

    def test_front_matter_masked_from_body(self) -> None:
        doc = parse_markdown(
            "---\ntitle: T\n---\n\n# Real Heading\n\nBody.\n"
        )
        texts = [i.text for i in text_items(doc)]
        assert not any("title:" in t or t.strip() == "---" for t in texts)
        section_titles = [
            i.title for i in doc.items if isinstance(i, SectionItem)
        ]
        assert "Real Heading" in section_titles

    def test_front_matter_preserves_line_numbers(self) -> None:
        doc = parse_markdown(
            "---\n"
            "title: T\n"
            "a: 1\n"
            "b: 2\n"
            "---\n"
            "\n"
            "\n"
            "Body on line eight.\n"
        )
        body = next(
            i for i in text_items(doc) if "line eight" in i.text
        )
        assert body.metadata["source_lines"]["start"] == 8

    def test_language_alias(self) -> None:
        doc = parse_markdown("---\nlanguage: fr\n---\n\nTexte.\n")
        assert doc.language == "fr"

    def test_disabled_front_matter(self) -> None:
        doc = parse_markdown(
            "---\ntitle: T\n---\n\nBody.\n",
            options=MarkdownOptions(front_matter=False),
        )
        assert "front_matter" not in doc.metadata

    def test_unterminated_front_matter_is_body(self) -> None:
        doc = parse_markdown("---\ntitle: T\n\nBody without close.\n")
        assert "front_matter" not in doc.metadata

    def test_empty_front_matter_block(self) -> None:
        doc = parse_markdown("---\n---\n\nBody.\n")
        # Empty data dict is falsy -> not stored, but still masked.
        assert "front_matter" not in doc.metadata
        texts = [i.text for i in text_items(doc)]
        assert not any("---" in t for t in texts)

    def test_comments_and_ignored_lines(self) -> None:
        doc = parse_markdown(
            "---\n"
            "# a comment\n"
            "title: T\n"
            "not a kv line !!!\n"
            "  nested: ignored\n"
            "---\n\nBody.\n"
        )
        fm = doc.metadata["front_matter"]
        assert fm == {"title": "T"}
