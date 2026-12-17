# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Hardened XML helpers for OPF/container parsing.

Uses stdlib ``xml.etree.ElementTree``: external entities are never
fetched, and the bundled expat enforces amplification limits so entity
bombs fail as parse errors rather than exhausting memory.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any


def parse_xml(blob: bytes, *, what: str) -> ET.Element:
    """Parse an XML part; raises ``ValueError`` on malformed input."""
    try:
        return ET.fromstring(blob)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed {what}: {exc}") from exc


def local_name(tag: Any) -> str:
    """Strip the ``{namespace}`` prefix from a Clark-notation tag."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def children_named(element: ET.Element, name: str) -> list[ET.Element]:
    """Direct children whose local name matches ``name``."""
    return [child for child in element if local_name(child.tag) == name]


def child_named(element: ET.Element, name: str) -> ET.Element | None:
    for child in element:
        if local_name(child.tag) == name:
            return child
    return None


def child_text(element: ET.Element, name: str) -> str | None:
    child = child_named(element, name)
    if child is None or child.text is None:
        return None
    text = child.text.strip()
    return text or None


def attr(element: ET.Element, name: str) -> str | None:
    """Attribute lookup ignoring namespaces (OPF attrs are unnamespaced)."""
    value = element.get(name)
    if value is not None:
        return value
    for key, val in element.attrib.items():
        if key.rsplit("}", 1)[-1] == name:
            return val
    return None
