# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""YAML-ish front matter extraction for Markdown (M9).

Documents may open with a ``---`` fenced block of ``key: value``
pairs (optionally ``...`` as the closing fence). When found, the
block is masked out of the text handed to the Markdown engine —
replaced by whitespace while preserving newlines — so token line
numbers and provenance stay aligned with the original source.

The supported subset is deliberately small: flat scalar keys,
``#`` comments, blank lines, inline ``[a, b]`` lists, and scalar
coercion (bool/int/float/null). Nested YAML is out of scope; unknown
lines are ignored rather than fatal.
"""

from __future__ import annotations

import re
from typing import Any

_MAX_FM_LINES = 200
_MAX_FM_BYTES = 64 * 1024

_FENCE_RE = re.compile(r"^---[ \t]*$")
_END_RE = re.compile(r"^(?:---|\.\.\.)[ \t]*$")
_KV_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$")
_INLINE_LIST_RE = re.compile(r"^\[(.*)\]$")


def _coerce(value: str) -> Any:
    """Coerce a scalar string to bool/int/float/None when unambiguous."""
    v = value.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1]
    low = v.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none", "~"):
        return None
    if _INLINE_LIST_RE.match(v):
        inner = _INLINE_LIST_RE.match(v)
        assert inner is not None
        items = [
            _coerce(part) for part in inner.group(1).split(",")
            if part.strip()
        ]
        return items
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        pass
    return v


def _parse_fm_lines(lines: list[str]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if line[:1].isspace():
            continue  # nested YAML unsupported — ignore indented lines
        match = _KV_RE.match(stripped)
        if match is None:
            continue
        key, raw = match.group(1), match.group(2)
        data[key] = _coerce(raw)
    return data


def extract_front_matter(
    text: str,
) -> tuple[dict[str, Any], str] | None:
    """Extract front matter; returns ``(data, masked_text)`` or ``None``.

    ``masked_text`` has the front-matter region blanked to whitespace
    (newlines preserved) so downstream line numbers are unchanged.
    """
    # Allow an optional BOM before the opening fence.
    body = text
    prefix = ""
    if body.startswith("\ufeff"):
        prefix, body = "\ufeff", body[1:]
    lines = body.split("\n")
    if not lines or not _FENCE_RE.match(lines[0]):
        return None
    if len("".join(lines[: _MAX_FM_LINES + 2])) > _MAX_FM_BYTES:
        return None

    end_index: int | None = None
    for i in range(1, min(len(lines), _MAX_FM_LINES + 1)):
        if _END_RE.match(lines[i]):
            end_index = i
            break
    if end_index is None:
        return None  # unterminated — treat as ordinary Markdown

    data = _parse_fm_lines(lines[1:end_index])

    # Mask characters in the fenced region, preserving newlines and
    # everything after the closing fence line.
    chars = list(body)
    pos = 0
    for i in range(end_index + 1):
        line_len = len(lines[i])
        for j in range(pos, pos + line_len):
            if chars[j] != "\r":
                chars[j] = " "
        pos += line_len + 1  # skip the '\n'
    masked = "".join(chars)
    return data, prefix + masked
