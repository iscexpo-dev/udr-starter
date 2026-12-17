# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Options schema for the XLSX parser."""

from __future__ import annotations

from pydantic import Field

from udr_core.parsers.base import ParserOptions


class XlsxOptions(ParserOptions):
    """Configuration for ``XlsxParser``.

    ``include_hidden`` controls whether sheets marked ``hidden`` or
    ``veryHidden`` in the workbook are parsed (default: skipped with a
    warning). ``max_sheets``/``max_cells`` bound output size;
    ``max_member_bytes`` caps any single ZIP member read.
    """

    include_hidden: bool = False
    max_sheets: int = Field(default=100, ge=1, le=10_000)
    max_cells: int = Field(default=200_000, ge=1, le=10_000_000)
    max_member_bytes: int = Field(default=64 * 1024 * 1024, ge=1)
