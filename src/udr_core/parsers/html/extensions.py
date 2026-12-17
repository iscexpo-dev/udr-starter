# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Payload schemas for ``udr.html`` extension items.

HTML constructs without a core UDR kind (preformatted blocks, horizontal
rules) are emitted as ``ExtensionItem`` payloads under the ``udr.html``
plugin namespace.
"""

from __future__ import annotations

from udr_core.models.base import UDRModel
from udr_core.registry import UDRRegistry

HTML_PLUGIN = "udr.html"
HTML_PLUGIN_VERSION = "0.1.0"


class CodeBlockPayload(UDRModel):
    code: str
    language: str | None = None


class ThematicBreakPayload(UDRModel):
    """Empty payload; presence of the item is the signal."""


def register_html_extensions(registry: UDRRegistry) -> None:
    """Register ``udr.html`` payload schemas (idempotent)."""
    registered = set(registry.registered_extensions())
    for name, model in (
        ("code_block", CodeBlockPayload),
        ("thematic_break", ThematicBreakPayload),
    ):
        if (HTML_PLUGIN, name) not in registered:
            registry.register_extension_model(
                plugin=HTML_PLUGIN, name=name, model=model
            )
