# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Asset storage contract and built-in resolutions.

Parsers never embed binary payloads in the ``Document``; they store
bytes under ``ParserContext.assets_dir`` or as ``data:`` URIs and
reference them through ``Asset`` records. ``AssetStore`` implementations
resolve those records back to bytes or filesystem paths — used by
processors (OCR), reporters, and exporters.

Two built-ins ship with UDR:

- ``FileUriAssetStore`` — resolves absolute/relative paths, ``file://``
  URIs, and ``data:`` URIs. Remote URLs are never fetched.
- ``DirectoryAssetStore`` — resolves assets by ``filename`` (or URI
  basename) inside a single directory, for documents whose assets were
  extracted elsewhere.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from urllib.parse import unquote, urlparse

from udr_core.models.assets import Asset


class AssetError(Exception):
    """Structured asset-resolution failure."""

    def __init__(self, code: str, message: str, *, asset_id: str | None = None):
        self.code = code
        self.message = message
        self.asset_id = asset_id
        super().__init__(message)


@runtime_checkable
class AssetStore(Protocol):
    """Resolve ``Asset`` records to bytes or local paths."""

    name: str

    def read(self, asset: Asset) -> bytes:
        """Return the asset's bytes; raise ``AssetError`` if unavailable."""
        ...

    def path(self, asset: Asset) -> Path | None:
        """Return a local filesystem path when one exists, else ``None``."""
        ...


_REMOTE_SCHEMES = frozenset({"http", "https", "ftp", "ftps"})


def _split_data_uri(uri: str) -> bytes | None:
    """Decode a ``data:`` URI payload, or ``None`` when not decodable."""
    header, _, payload = uri.partition(",")
    if ";base64" not in header:
        return None
    try:
        return base64.b64decode(payload)
    except (binascii.Error, ValueError):
        return None


def _local_path(uri: str) -> Path | None:
    """Map a URI to a local ``Path``; ``None`` for remote/unsupported."""
    parsed = urlparse(uri)
    if parsed.scheme in _REMOTE_SCHEMES:
        return None
    if parsed.scheme == "data":
        return None
    if parsed.scheme == "file":
        return Path(unquote(parsed.path))
    if parsed.scheme:
        return None
    return Path(unquote(uri))


class FileUriAssetStore:
    """Resolve assets whose ``uri`` is a path, ``file://``, or ``data:``."""

    name = "file-uri"

    def read(self, asset: Asset) -> bytes:
        if asset.uri is None:
            raise AssetError(
                "asset-no-uri",
                f"Asset {asset.id!r} has no URI",
                asset_id=asset.id,
            )
        if asset.uri.startswith("data:"):
            blob = _split_data_uri(asset.uri)
            if blob is None:
                raise AssetError(
                    "asset-undecodable",
                    f"Asset {asset.id!r} data URI is not base64",
                    asset_id=asset.id,
                )
            return blob
        path = _local_path(asset.uri)
        if path is None:
            raise AssetError(
                "asset-remote",
                f"Asset {asset.id!r} URI scheme is not locally resolvable",
                asset_id=asset.id,
            )
        try:
            return path.read_bytes()
        except OSError as exc:
            raise AssetError(
                "asset-unreadable",
                f"Asset {asset.id!r} unreadable: {exc}",
                asset_id=asset.id,
            ) from exc

    def path(self, asset: Asset) -> Path | None:
        if asset.uri is None:
            return None
        if asset.uri.startswith("data:"):
            return None
        parsed = urlparse(asset.uri)
        if parsed.scheme in _REMOTE_SCHEMES or parsed.scheme == "data":
            return None
        if parsed.scheme and parsed.scheme != "file":
            return None
        candidate = _local_path(asset.uri)
        if candidate is None or not candidate.is_file():
            return None
        return candidate


class DirectoryAssetStore:
    """Resolve assets by filename inside a single directory.

    Intended for documents parsed on another machine (or before
    ``assets_dir`` was supplied): ``asset.filename`` or the URI basename
    is looked up under ``root``. ``data:`` URIs decode inline.
    """

    name = "directory"

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def read(self, asset: Asset) -> bytes:
        if asset.uri is not None and asset.uri.startswith("data:"):
            blob = _split_data_uri(asset.uri)
            if blob is not None:
                return blob
        path = self.path(asset)
        if path is None:
            raise AssetError(
                "asset-not-found",
                f"Asset {asset.id!r} not found under {self.root}",
                asset_id=asset.id,
            )
        try:
            return path.read_bytes()
        except OSError as exc:
            raise AssetError(
                "asset-unreadable",
                f"Asset {asset.id!r} unreadable: {exc}",
                asset_id=asset.id,
            ) from exc

    def path(self, asset: Asset) -> Path | None:
        if asset.uri is not None and asset.uri.startswith("data:"):
            return None
        name = asset.filename
        if not name and asset.uri:
            name = Path(unquote(urlparse(asset.uri).path)).name or None
        if not name:
            return None
        # Guard against path traversal from hostile filenames.
        safe = Path(name).name
        candidate = self.root / safe
        return candidate if candidate.is_file() else None


def default_store() -> FileUriAssetStore:
    """The standard store: paths, ``file://``, and ``data:`` URIs."""
    return FileUriAssetStore()


def resolve_asset_bytes(
    asset: Asset, *, store: AssetStore | None = None
) -> bytes | None:
    """Best-effort asset resolution; ``None`` instead of raising."""
    try:
        return (store or default_store()).read(asset)
    except AssetError:
        return None


def populate_checksums(
    document: Any, *, store: AssetStore | None = None
) -> int:
    """Fill ``sha256``/``byte_size`` on assets whose bytes resolve.

    Returns the number of assets updated. Already-populated fields are
    never overwritten — parser-reported values win.
    """
    resolver = store or default_store()
    updated = 0
    for asset in document.assets:
        if asset.sha256 and asset.byte_size is not None:
            continue
        try:
            blob = resolver.read(asset)
        except AssetError:
            continue
        if not asset.sha256:
            asset.sha256 = hashlib.sha256(blob).hexdigest()
        if asset.byte_size is None:
            asset.byte_size = len(blob)
        updated += 1
    return updated
