# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Image ingestion: raster/vector image files -> ``PictureItem`` + ``Asset``.

Dimensions and media type are sniffed from magic bytes (no decoding
dependencies); EXIF orientation is extracted for JPEG where present.
Image bytes are stored via ``ParserContext.assets_dir`` or embedded as
``data:`` URIs, matching the DOCX/EPUB asset convention.
"""

from udr_core.parsers.image.options import ImageOptions
from udr_core.parsers.image.parser import ImageParser

__all__ = ["ImageOptions", "ImageParser"]
