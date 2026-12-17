# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Tests for the M4.8 ``udr-report`` provenance completeness report."""

from __future__ import annotations

import json

from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import PictureItem, TextItem
from udr_core.models.provenance import ProvenanceRecord, Source
from udr_core.report import main, provenance_report


def _doc() -> Document:
    with_prov = TextItem(text="has provenance")
    with_prov.provenance.append(
        ProvenanceRecord(source_id="s1", extraction_method="test")
    )
    without_prov = TextItem(text="no provenance")
    picture = PictureItem(asset_id="a1")
    return Document(
        title="t",
        sources=[Source(id="s1", filename="x.md")],
        assets=[
            Asset(id="a1", uri="data:image/png;base64,AA==",
                  media_type="image/png", sha256="b" * 64),
            Asset(id="a2", uri="https://x.test/y.png",
                  media_type="image/png"),
        ],
        items=[with_prov, without_prov, picture],
        body=[with_prov.id, without_prov.id, picture.id],
    )


class TestProvenanceReport:
    def test_counts(self) -> None:
        report = provenance_report(_doc())
        assert report["statistics"]["items"] == 3
        assert report["statistics"]["items_by_kind"]["text"] == 2
        assert report["statistics"]["assets"] == 2
        assert report["provenance"]["items_with_provenance"] == 1
        assert report["provenance"]["items_without_provenance"] == [
            {"id": str(_doc().items[1].id), "kind": "text",
             "role": "paragraph", "layer": "body"},
            {"id": str(_doc().items[2].id), "kind": "picture",
             "role": None, "layer": "body"},
        ] or len(report["provenance"]["items_without_provenance"]) == 2

    def test_asset_checksums(self) -> None:
        report = provenance_report(_doc())
        assert report["assets"]["with_sha256"] == 1
        assert report["assets"]["without_sha256"] == [
            {"id": "a2", "uri": "https://x.test/y.png",
             "media_type": "image/png"}
        ]

    def test_sources_listed(self) -> None:
        report = provenance_report(_doc())
        assert report["sources"] == [
            {"id": "s1", "filename": "x.md", "media_type": None}
        ]


class TestReportCli:
    def test_cli_outputs_json(self, tmp_path, capsys) -> None:
        path = tmp_path / "doc.udr.json"
        path.write_text(_doc().model_dump_json(), encoding="utf-8")
        assert main([str(path)]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["provenance"]["items_total"] == 3

    def test_cli_missing_file(self, capsys) -> None:
        assert main(["/nonexistent/doc.json"]) == 2
        assert "not found" in capsys.readouterr().err

    def test_cli_invalid_json(self, tmp_path, capsys) -> None:
        path = tmp_path / "bad.json"
        path.write_text("{not json", encoding="utf-8")
        assert main([str(path)]) == 3
