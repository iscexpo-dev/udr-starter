# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

from pydantic import Field

from udr_core.models.base import UDRModel


class Asset(UDRModel):
    """External or embedded media reference; binary data is not stored in UDR."""

    id: str = Field(min_length=1)
    uri: str | None = None
    media_type: str
    filename: str | None = None
    sha256: str | None = Field(default=None, pattern=r"^[a-fA-F0-9]{64}$")
    byte_size: int | None = Field(default=None, ge=0)
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
