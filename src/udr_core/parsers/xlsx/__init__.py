# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""XLSX ingestion: OOXML spreadsheet -> UDR ``Document``.

Each visible worksheet becomes a ``TableItem`` wrapped in a
``SectionItem`` named after the sheet. Merged cells map to
``row_span``/``column_span``; shared strings, inline strings,
booleans, errors, formulas (cached values), and styled dates are
resolved to text. Stdlib ``zipfile`` + ``ElementTree`` only.
"""

from udr_core.parsers.xlsx.options import XlsxOptions
from udr_core.parsers.xlsx.parser import XlsxParser

__all__ = ["XlsxOptions", "XlsxParser"]
