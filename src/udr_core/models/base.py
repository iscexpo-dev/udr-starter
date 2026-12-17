# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class UDRModel(BaseModel):
    """Base for versioned UDR data contracts.

    Core models reject unknown fields. Plugin-defined data belongs in the
    namespaced ``extensions`` or ``ExtensionItem.data`` fields instead.
    """

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        validate_default=True,
        populate_by_name=True,
    )
