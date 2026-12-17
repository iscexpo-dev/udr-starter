# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from udr_core.models.base import UDRModel


class BoundingBox(UDRModel):
    """Axis-aligned rectangle in the declared coordinate space.

    ``x`` and ``y`` identify the top-left corner unless the associated Page
    declares another origin. Negative positions are permitted for clipped or
    transformed geometry; dimensions must be positive.
    """

    x: float
    y: float
    width: float = Field(gt=0)
    height: float = Field(gt=0)


class LayoutReference(UDRModel):
    """One physical placement for an item; an item may have several regions."""

    page_id: UUID | None = None
    bbox: BoundingBox
    coordinate_space: Literal["page", "document", "normalized"] = "page"
    unit: Literal["pt", "px", "in", "mm", "cm", "normalized"] = "pt"
    reading_order: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_coordinate_contract(self) -> LayoutReference:
        if self.coordinate_space == "page" and self.page_id is None:
            raise ValueError("page-coordinate layout requires page_id")
        if self.coordinate_space == "normalized" and self.unit != "normalized":
            raise ValueError("normalized coordinate space requires unit='normalized'")
        if self.coordinate_space != "normalized" and self.unit == "normalized":
            raise ValueError("unit='normalized' requires normalized coordinate space")
        return self


class Page(UDRModel):
    id: UUID
    page_number: int = Field(ge=1)
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    unit: Literal["pt", "px", "in", "mm", "cm"] = "pt"
    coordinate_origin: Literal["top-left", "bottom-left"] = "top-left"
    rotation: Literal[0, 90, 180, 270] = 0
