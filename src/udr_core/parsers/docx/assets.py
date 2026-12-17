# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Image asset extraction for the DOCX parser.

Embedded media lives inside the package (``word/media/*``). Bytes are
written to ``ParserContext.assets_dir`` when provided; otherwise they are
embedded as ``data:`` URIs so the document stays self-contained. External
image relationships are recorded as warnings and never fetched.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from udr_core.models.assets import Asset
from udr_core.parsers.docx.ooxml import RT_IMAGE

if TYPE_CHECKING:
    from udr_core.parsers.docx.parser import _State

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def resolve_image(
    rel_id: str,
    rels: Any,
    state: _State,
    *,
    alt_text: str | None = None,
) -> str | None:
    """Return the asset URI for relationship ``rel_id``, or ``None``.

    ``rels`` is the relationships mapping of the part that owns the
    image reference (document body, header, footer, footnote, …).
    """
    try:
        rel = rels[rel_id]
    except (KeyError, TypeError):
        state.warn("missing-relationship", f"Image relationship {rel_id!r} not found")
        return None
    if rel.is_external:
        state.warn(
            "external-relationship",
            f"External image relationship {rel_id!r} was not fetched",
        )
        return None
    partname = str(getattr(rel.target_part, "partname", ""))
    cached = state.assets_by_part.get(partname)
    if cached is not None:
        return cached.uri

    try:
        blob = rel.target_part.blob
    except Exception:
        state.warn("missing-image-part", f"Image part {partname!r} unreadable")
        return None
    if not blob:
        state.warn("missing-image-part", f"Image part {partname!r} is empty")
        return None

    digest = hashlib.sha256(blob).hexdigest()
    asset_id = f"docx-asset-{digest[:16]}"
    media_type = _media_type_for(partname, blob)
    filename = Path(partname).name or None

    uri = _store_bytes(state, blob, filename or f"image-{digest[:8]}")
    asset = Asset(
        id=asset_id,
        uri=uri,
        media_type=media_type,
        filename=filename,
        sha256=digest,
        byte_size=len(blob),
    )
    state.assets[asset_id] = asset
    state.assets_by_part[partname] = asset
    return asset.uri


def _store_bytes(state: _State, blob: bytes, filename: str) -> str:
    """Persist ``blob`` under ``assets_dir`` or return a data URI."""
    safe = _SAFE_NAME.sub("_", filename) or "image.bin"
    if state.context.assets_dir is not None:
        directory = Path(state.context.assets_dir)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / safe
        # Avoid clobbering distinct images that share a filename.
        if target.exists() and target.read_bytes() != blob:
            stem, dot, suffix = safe.rpartition(".")
            counter = 1
            while True:
                candidate = (
                    directory / f"{stem}-{counter}.{suffix}"
                    if dot
                    else directory / f"{safe}-{counter}"
                )
                if not candidate.exists() or candidate.read_bytes() == blob:
                    target = candidate
                    break
                counter += 1
        if not target.exists():
            target.write_bytes(blob)
        return str(target)
    encoded = base64.b64encode(blob).decode("ascii")
    return f"data:{_media_type_for('', blob)};base64,{encoded}"


def _media_type_for(partname: str, blob: bytes) -> str:
    lowered = partname.lower()
    for suffix, media_type in {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".bmp": "image/bmp",
        ".emf": "image/x-emf",
        ".wmf": "image/x-wmf",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
    }.items():
        if lowered.endswith(suffix):
            return media_type
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if blob[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if blob[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "application/octet-stream"


def is_image_rel(rel: object) -> bool:
    return getattr(rel, "reltype", "") == RT_IMAGE or str(
        getattr(rel, "reltype", "")
    ).endswith("/image")
