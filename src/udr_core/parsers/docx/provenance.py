# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Provenance helpers for the DOCX parser.

Every item records the OOXML part it came from plus structural
location (paragraph/table index, cell coordinates, relationship id)
in ``metadata`` and a ``ProvenanceRecord`` pointing at the source.
"""

from __future__ import annotations

from typing import Any

from udr_core.models.provenance import ProvenanceRecord

DOCX_PART = "word/document.xml"


def record(
    source_id: str,
    extractor: str,
    extractor_version: str,
    *,
    page: int | None = None,
) -> ProvenanceRecord:
    """Build a DOCX provenance record (no char spans; XML has none)."""
    return ProvenanceRecord(
        source_id=source_id,
        extraction_method="docx",
        extractor=extractor,
        extractor_version=extractor_version,
    )


def location_metadata(
    part: str = DOCX_PART, **fields: Any
) -> dict[str, Any]:
    """Build the ``metadata`` fragment locating an item in the package."""
    meta: dict[str, Any] = {"part": part}
    meta.update({key: value for key, value in fields.items() if value is not None})
    return meta
