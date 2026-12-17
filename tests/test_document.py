# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from uuid import uuid4

import pytest
from pydantic import ValidationError

from udr_core import (
    Asset,
    Document,
    ExtensionItem,
    Page,
    PictureItem,
    ProvenanceRecord,
    SectionItem,
    Source,
    TableCell,
    TableItem,
    TableRow,
    TextItem,
)
from udr_core.models.layout import BoundingBox, LayoutReference


def make_document() -> Document:
    page_id = uuid4()
    section_id = uuid4()
    heading_id = uuid4()
    paragraph_id = uuid4()
    table_id = uuid4()
    picture_id = uuid4()
    header_id = uuid4()
    footer_id = uuid4()

    return Document(
        title="Example report",
        sources=[
            Source(
                id="source-1",
                filename="report.pdf",
                media_type="application/pdf",
            )
        ],
        assets=[Asset(id="image-1", media_type="image/png", uri="assets/chart.png")],
        pages=[Page(id=page_id, page_number=1, width=612, height=792, unit="pt")],
        items=[
            SectionItem(
                id=section_id,
                title="Overview",
                level=1,
                children=[heading_id, paragraph_id, table_id, picture_id],
            ),
            TextItem(
                id=heading_id,
                text="Overview",
                role="heading",
                heading_level=1,
                layout=[
                    LayoutReference(
                        page_id=page_id,
                        bbox=BoundingBox(x=72, y=72, width=300, height=24),
                    )
                ],
                provenance=[
                    ProvenanceRecord(
                        source_id="source-1",
                        source_page=1,
                        extraction_method="pdf-text",
                    )
                ],
            ),
            TextItem(id=paragraph_id, text="This is the main body."),
            TableItem(
                id=table_id,
                rows=[
                    TableRow(
                        cells=[
                            TableCell(text="Metric", is_header=True),
                            TableCell(text="Value", is_header=True),
                        ]
                    ),
                    TableRow(cells=[TableCell(text="Revenue"), TableCell(text="100")]),
                ],
                header_row_count=1,
            ),
            PictureItem(id=picture_id, asset_id="image-1", alt_text="Revenue chart"),
            TextItem(id=header_id, text="Company Confidential", layer="header"),
            TextItem(id=footer_id, text="Page 1", layer="footer"),
        ],
        body=[section_id],
        furniture=[header_id, footer_id],
    )


def test_document_round_trip_preserves_content_and_tree() -> None:
    document = make_document()
    restored = Document.model_validate_json(document.model_dump_json())

    assert restored.title == "Example report"
    assert restored.body == document.body
    assert restored.furniture == document.furniture
    assert len(restored.items) == 7


def test_furniture_is_distinct_from_body() -> None:
    document = make_document()
    items = {item.id: item for item in document.items}

    assert items[document.furniture[0]].layer == "header"
    assert items[document.furniture[1]].layer == "footer"
    assert items[document.body[0]].layer == "body"


def test_unknown_child_reference_is_rejected() -> None:
    section_id = uuid4()
    with pytest.raises(ValidationError, match="unknown item"):
        Document(
            items=[SectionItem(id=section_id, children=[uuid4()])],
            body=[section_id],
        )


def test_tree_cycle_is_rejected() -> None:
    first_id, second_id = uuid4(), uuid4()
    with pytest.raises(ValidationError, match="cycle"):
        Document(
            items=[
                SectionItem(id=first_id, children=[second_id]),
                SectionItem(id=second_id, children=[first_id]),
            ],
            body=[first_id],
        )


def test_layer_mismatch_is_rejected() -> None:
    section_id, header_id = uuid4(), uuid4()
    with pytest.raises(ValidationError, match="expected 'body'"):
        Document(
            items=[
                SectionItem(id=section_id, children=[header_id]),
                TextItem(id=header_id, text="Header", layer="header"),
            ],
            body=[section_id],
        )


def test_every_item_must_be_placed_or_marked_unplaced() -> None:
    item_id = uuid4()
    with pytest.raises(ValidationError, match="Every item must be reachable"):
        Document(items=[TextItem(id=item_id, text="orphan")])


def test_extension_envelope_is_supported() -> None:
    extension_id = uuid4()
    document = Document(
        items=[
            ExtensionItem(
                id=extension_id,
                plugin="org.example.math",
                name="equation",
                version="1.0.0",
                data={"latex": "E = mc^2"},
            )
        ],
        body=[extension_id],
    )
    assert document.items[0].kind == "extension"


def test_multiple_parent_reference_is_rejected() -> None:
    first_id, second_id, child_id = uuid4(), uuid4(), uuid4()
    with pytest.raises(ValidationError, match="referenced more than once"):
        Document(
            items=[
                SectionItem(id=first_id, children=[child_id]),
                SectionItem(id=second_id, children=[child_id]),
                TextItem(id=child_id, text="shared"),
            ],
            body=[first_id, second_id],
        )


def test_page_coordinate_layout_requires_page_reference() -> None:
    from udr_core.models.layout import LayoutReference

    with pytest.raises(ValidationError, match="requires page_id"):
        LayoutReference(
            bbox=BoundingBox(x=0, y=0, width=10, height=10),
            coordinate_space="page",
            unit="pt",
        )


def test_plugin_defined_layers_are_permitted() -> None:
    item_id = uuid4()
    document = Document(
        items=[TextItem(id=item_id, text="Watermark", layer="org.example.watermark")],
        furniture=[item_id],
    )
    assert document.items[0].layer == "org.example.watermark"
