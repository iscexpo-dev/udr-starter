# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Central URL safety policy.

Every component that turns a ``TextRun.link``/``image`` or asset URI into
markup or a PDF link annotation must pass it through this module first.
Escaping prevents attribute injection but does not stop dangerous schemes
(``javascript:``, ``data:``, ``vbscript:``); this module is the single
place that decides which targets are allowed.

Policy:

- Relative URLs, fragments (``#…``), query strings, and protocol-relative
  URLs (``//host/…``) are allowed — they inherit a safe context.
- Absolute URLs are allowed only for schemes in ``ALLOWED_URL_SCHEMES``.
- ASCII whitespace and control characters are ignored when detecting the
  scheme, so ``java\\tscript:`` is treated as ``javascript:``.
- ``data:`` image sources are allowed only for raster image MIME types
  (``data:image/png``, ``jpeg``, ``gif``, ``webp``, ``bmp``); SVG and
  other active content are rejected.
"""

from __future__ import annotations

import re

#: URL schemes permitted in link targets and image sources.
ALLOWED_URL_SCHEMES = frozenset(
    {"http", "https", "mailto", "tel", "ftp"}
)

_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
_CONTROL_RE = re.compile(r"[\x00-\x20\x7f]")
_SAFE_RASTER_DATA_RE = re.compile(
    r"^data:image/(?:png|jpe?g|gif|webp|bmp)[;,]", re.IGNORECASE
)


def _head(url: str) -> str:
    """URL with ASCII whitespace/control chars removed (scheme check)."""
    return _CONTROL_RE.sub("", url.strip())


def url_scheme(url: str) -> str | None:
    """Return the lowercased URL scheme, or ``None`` for relative targets.

    Whitespace and control characters inside the scheme are stripped
    before matching, matching browser behavior for obfuscated schemes
    such as ``java\\tscript:``.
    """
    match = _SCHEME_RE.match(_head(url))
    if match is None:
        return None
    scheme = match.group(1).lower()
    # A single-letter "scheme" is a Windows drive prefix (``C:\…``),
    # not a real scheme — treat it as a relative path.
    if len(scheme) == 1:
        return None
    return scheme


def is_safe_link(url: str) -> bool:
    """True if ``url`` may become a clickable link target."""
    scheme = url_scheme(url)
    return scheme is None or scheme in ALLOWED_URL_SCHEMES


def is_safe_image_src(url: str) -> bool:
    """True if ``url`` may become an ``<img src>`` / image target."""
    if _SAFE_RASTER_DATA_RE.match(_head(url)):
        return True
    return is_safe_link(url)


def safe_link(url: str) -> str | None:
    """Return ``url`` when safe to link to, else ``None``."""
    return url if is_safe_link(url) else None


def safe_image_src(url: str) -> str | None:
    """Return ``url`` when safe as an image source, else ``None``."""
    return url if is_safe_image_src(url) else None
