# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options schema for the image parser."""

from __future__ import annotations

from udr_core.parsers.base import ParserOptions


class ImageOptions(ParserOptions):
    """Configuration for ``ImageParser``.

    Reserved for future knobs (e.g. embedded-thumbnail extraction,
    DPI normalization). Dimension sniffing and EXIF orientation
    extraction are always on; they are cheap and side-effect free.
    """
