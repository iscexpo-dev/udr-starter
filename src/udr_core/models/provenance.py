# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from udr_core.models.base import UDRModel


class Source(UDRModel):
    """An original document or upstream source from which content was derived."""

    id: str = Field(min_length=1)
    uri: str | None = None
    filename: str | None = None
    media_type: str | None = None
    sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")


class TextRange(UDRModel):
    start: int = Field(ge=0)
    end: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_range(self) -> TextRange:
        if self.end < self.start:
            raise ValueError("TextRange.end must be greater than or equal to start")
        return self


class ProvenanceRecord(UDRModel):
    """Evidence connecting an item to an original source and extraction step."""

    source_id: str = Field(min_length=1)
    source_page: int | None = Field(default=None, ge=1)
    source_span: TextRange | None = None
    extraction_method: str | None = None
    extractor: str | None = None
    extractor_version: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    activity_id: UUID | None = None


class TransformationRecord(UDRModel):
    """Append-only record of a processing operation performed on a document."""

    id: UUID = Field(default_factory=uuid4)
    plugin_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    input_item_ids: list[UUID] = Field(default_factory=list)
    output_item_ids: list[UUID] = Field(default_factory=list)
    config_digest: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
