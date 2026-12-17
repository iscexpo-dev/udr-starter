# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Materialize EPUB package members into UDR ``Asset`` records.

Image bytes live inside the EPUB ZIP. When ``ParserContext.assets_dir``
is set they are written there; otherwise they are embedded as ``data:``
URIs. Missing members degrade to a warning — the asset record keeps its
resolved URI so the reference is never silently dropped.
"""

from __future__ import annotations

import base64
import hashlib
import posixpath
import re
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

from udr_core.models.assets import Asset

if TYPE_CHECKING:
    pass

#: Exceptions ``ZipFile.read``/``open`` can raise on corrupt members —
#: encrypted data (``RuntimeError``), bad structure (``BadZipFile``),
#: deflate failures (``zlib.error``), truncation (``EOFError``), and
#: unsupported compression methods (``NotImplementedError``).
ZIP_MEMBER_ERRORS = (
    RuntimeError,
    zipfile.BadZipFile,
    zlib.error,
    EOFError,
    NotImplementedError,
)

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")

_MEDIA_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
    ".css": "text/css",
    ".opf": "application/oebps-package+xml",
    ".ncx": "application/x-dtbncx+xml",
    ".html": "application/xhtml+xml",
    ".xhtml": "application/xhtml+xml",
}


def member_for_uri(uri: str) -> str | None:
    """Map an HTML-resolved asset URI back to a ZIP member path.

    Returns ``None`` for ``data:`` URIs, absolute URLs, and anchors —
    those are not package members.
    """
    if not uri or uri.startswith(("data:", "#")):
        return None
    if "://" in uri or uri.startswith("//"):
        return None
    path = unquote(urlsplit(uri).path or uri)
    return posixpath.normpath(path) or None


def media_type_for(member: str, blob: bytes) -> str:
    suffix = posixpath.splitext(member)[1].lower()
    if suffix in _MEDIA_BY_SUFFIX:
        return _MEDIA_BY_SUFFIX[suffix]
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if blob[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if blob[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "application/octet-stream"


def materialize(
    archive: zipfile.ZipFile,
    member: str,
    asset: Asset,
    *,
    assets_dir: Path | None,
    max_member_bytes: int,
    warn: Callable[[str, str], None],
    stored: dict[str, str],
) -> str | None:
    """Read ``member`` from the archive and return the asset's final URI.

    ``stored`` caches member -> final URI so identical members referenced
    from several chapters share one stored copy. The ``Asset`` record is
    updated in place (sha256, byte_size, media_type, filename).
    """
    cached = stored.get(member)
    if cached is not None:
        asset.uri = cached
        return cached

    try:
        info = archive.getinfo(member)
    except KeyError:
        warn("missing-asset", f"Asset member {member!r} not found in package")
        return asset.uri
    if info.file_size > max_member_bytes:
        warn(
            "asset-too-large",
            f"Asset {member!r} exceeds {max_member_bytes} bytes; skipped",
        )
        return asset.uri
    if info.flag_bits & 0x1:
        warn("encrypted-entry", f"Asset {member!r} is encrypted; skipped")
        return asset.uri
    try:
        blob = archive.read(member)
    except ZIP_MEMBER_ERRORS as exc:
        warn("asset-unreadable", f"Asset {member!r} unreadable: {exc}")
        return asset.uri
    if len(blob) > max_member_bytes:
        warn(
            "asset-too-large",
            f"Asset {member!r} exceeds {max_member_bytes} bytes; skipped",
        )
        return asset.uri

    digest = hashlib.sha256(blob).hexdigest()
    if not asset.sha256:
        asset.sha256 = digest
    if not asset.byte_size:
        asset.byte_size = len(blob)
    if asset.media_type in (None, "", "application/octet-stream"):
        asset.media_type = media_type_for(member, blob)
    if asset.filename is None:
        asset.filename = posixpath.basename(member) or None

    uri = _store(assets_dir, blob, asset.filename or f"asset-{digest[:8]}")
    asset.uri = uri
    stored[member] = uri
    return uri


def _store(assets_dir: Path | None, blob: bytes, filename: str) -> str:
    """Persist ``blob`` under ``assets_dir`` or return a ``data:`` URI."""
    safe = _SAFE_NAME.sub("_", filename) or "asset.bin"
    if assets_dir is not None:
        directory = Path(assets_dir)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / safe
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
    media_type = media_type_for(filename, blob)
    encoded = base64.b64encode(blob).decode("ascii")
    return f"data:{media_type};base64,{encoded}"
