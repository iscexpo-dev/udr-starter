# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Payload schemas for ``udr.docx`` extension items.

Word comments have no core UDR kind; they are emitted as
``ExtensionItem`` payloads anchored to the paragraph that referenced
them.
"""

from __future__ import annotations

from udr_core.models.base import UDRModel
from udr_core.registry import UDRRegistry

DOCX_PLUGIN = "udr.docx"
DOCX_PLUGIN_VERSION = "0.1.0"


class CommentPayload(UDRModel):
    author: str | None = None
    initials: str | None = None
    date: str | None = None
    text: str
    anchor_paragraph: int | None = None


def register_docx_extensions(registry: UDRRegistry) -> None:
    """Register ``udr.docx`` payload schemas (idempotent)."""
    registered = set(registry.registered_extensions())
    if (DOCX_PLUGIN, "comment") not in registered:
        registry.register_extension_model(
            plugin=DOCX_PLUGIN, name="comment", model=CommentPayload
        )
