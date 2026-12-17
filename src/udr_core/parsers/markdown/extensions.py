# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Payload schemas for ``udr.markdown`` extension items.

Markdown constructs without a core UDR kind (fenced code blocks, raw HTML
blocks, thematic breaks) are emitted as ``ExtensionItem`` payloads under
the ``udr.markdown`` plugin namespace so the core schema stays untouched.
"""

from __future__ import annotations

from udr_core.models.base import UDRModel
from udr_core.registry import UDRRegistry

MARKDOWN_PLUGIN = "udr.markdown"
MARKDOWN_PLUGIN_VERSION = "0.1.0"


class CodeBlockPayload(UDRModel):
    code: str
    language: str | None = None
    info: str | None = None


class RawHtmlPayload(UDRModel):
    html: str


class ThematicBreakPayload(UDRModel):
    """Empty payload; presence of the item is the signal."""


def register_markdown_extensions(registry: UDRRegistry) -> None:
    """Register ``udr.markdown`` payload schemas (idempotent)."""
    registered = set(registry.registered_extensions())
    for name, model in (
        ("code_block", CodeBlockPayload),
        ("raw_html", RawHtmlPayload),
        ("thematic_break", ThematicBreakPayload),
    ):
        if (MARKDOWN_PLUGIN, name) not in registered:
            registry.register_extension_model(
                plugin=MARKDOWN_PLUGIN, name=name, model=model
            )
