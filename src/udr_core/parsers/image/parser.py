# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Image parser: single image file -> ``PictureItem`` + ``Asset``.

The whole source is treated as one picture: format and dimensions are
sniffed from magic bytes, EXIF orientation (JPEG) is noted in
metadata, and the bytes are stored via ``assets_dir`` or a ``data:``
URI. Unsupported/undecodable images still produce an asset + picture
with whatever metadata could be sniffed.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path
from typing import BinaryIO, ClassVar

from pydantic import BaseModel

from udr_core.models.assets import Asset
from udr_core.models.document import Document
from udr_core.models.elements import PictureItem
from udr_core.parsers.base import (
    BaseParser,
    ParserContext,
    ParserMetadata,
)
from udr_core.parsers.image.options import ImageOptions
from udr_core.parsers.image.sniff import sniff

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")

_MEDIA_TYPES = [
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/bmp",
    "image/webp",
    "image/tiff",
    "image/x-icon",
    "image/avif",
    "image/heic",
]
_EXTENSIONS = [
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".webp",
    ".tif",
    ".tiff",
    ".ico",
    ".avif",
    ".heic",
]


class ImageParser(BaseParser):
    """Parse a single image file into a one-picture ``Document``.

    ``Asset`` records carry ``sha256``/``byte_size``/dimensions; the
    ``PictureItem`` references the asset. EXIF orientation (JPEG) is
    reported in ``metadata.exif_orientation`` — the stored bytes are
    never re-encoded, so renderers must apply it if they care.
    """

    metadata: ClassVar[ParserMetadata] = ParserMetadata(
        name="image",
        version="0.1.0",
        media_types=_MEDIA_TYPES,
        extensions=_EXTENSIONS,
        priority=10,
        description="Raster image ingestion (sniffed dimensions)",
    )
    options_model: ClassVar[type[BaseModel]] = ImageOptions

    def parse(
        self,
        source: BinaryIO,
        *,
        options: BaseModel,
        context: ParserContext,
    ) -> Document:
        assert isinstance(options, ImageOptions)
        data = self.read_source(source, context)
        source_record = self.make_source(
            context, data, media_type=self._media_type(context)
        )

        info = sniff(data)
        filename = Path(context.source_name).name
        digest = hashlib.sha256(data).hexdigest()
        asset_id = f"image-{digest[:16]}"

        media_type = (
            info.media_type
            if info is not None
            else (context.media_type or "application/octet-stream")
        )
        uri = self._store(context, data, filename or f"image-{digest[:8]}")
        asset = Asset(
            id=asset_id,
            uri=uri,
            media_type=media_type,
            filename=filename or None,
            sha256=digest,
            byte_size=len(data),
            width=info.width if info else None,
            height=info.height if info else None,
        )

        picture = PictureItem(asset_id=asset.id)
        picture.provenance.append(
            self.provenance(
                source_record.id,
                method="image",
            )
        )
        picture.metadata = {
            "part": "image",
            "format": info.format_name if info else "unknown",
        }

        doc_metadata: dict[str, object] = {
            "parser": self.metadata.name,
            "parser_version": self.metadata.version,
            "media_type": media_type,
            "format": info.format_name if info else "unknown",
        }
        if info is not None:
            if info.width is not None:
                doc_metadata["width"] = info.width
            if info.height is not None:
                doc_metadata["height"] = info.height
            if info.exif_orientation is not None:
                doc_metadata["exif_orientation"] = info.exif_orientation
        else:
            doc_metadata["warnings"] = [
                {
                    "code": "unrecognized-image",
                    "message": "Could not sniff image format; "
                    "stored as opaque asset",
                }
            ]

        return Document(
            title=Path(context.source_name).stem or None,
            metadata=doc_metadata,
            sources=[source_record],
            assets=[asset],
            items=[picture],
            body=[picture.id],
        )

    @staticmethod
    def _media_type(context: ParserContext) -> str | None:
        if context.media_type:
            return context.media_type.split(";", 1)[0].strip()
        return None

    @staticmethod
    def _store(context: ParserContext, blob: bytes, filename: str) -> str:
        """Persist ``blob`` under ``assets_dir`` or return a ``data:`` URI."""
        safe = _SAFE_NAME.sub("_", filename) or "image.bin"
        if context.assets_dir is not None:
            directory = Path(context.assets_dir)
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
        media_type = _media_type_for_filename(safe)
        encoded = base64.b64encode(blob).decode("ascii")
        return f"data:{media_type};base64,{encoded}"


def _media_type_for_filename(filename: str) -> str:
    lowered = filename.lower()
    for ext, media_type in {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        ".webp": "image/webp",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
        ".ico": "image/x-icon",
        ".avif": "image/avif",
        ".heic": "image/heic",
    }.items():
        if lowered.endswith(ext):
            return media_type
    return "application/octet-stream"
