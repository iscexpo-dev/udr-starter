# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""PPTX ingestion: OOXML presentation -> spatial UDR ``Document``.

Each slide becomes a ``SectionItem`` containing shape-derived items
in z-order with slide-space ``LayoutReference`` geometry (EMU -> pt).
Text boxes yield styled ``TextItem``s, ``a:tbl`` frames yield
``TableItem``s, pictures materialize into ``Asset`` records, and
speaker notes land in section metadata. Charts/SmartArt warn + skip.
"""

from udr_core.parsers.pptx.options import PptxOptions
from udr_core.parsers.pptx.parser import PptxParser

__all__ = ["PptxOptions", "PptxParser"]
