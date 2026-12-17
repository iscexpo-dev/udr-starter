# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""EPUB ingestion: OCF package -> spine-ordered UDR ``Document``.

An EPUB is a ZIP containing ``META-INF/container.xml`` (which points at
the OPF package document), the OPF manifest/spine, and XHTML content
documents. Each spine item is parsed with the HTML parser so all HTML
semantics (headings, lists, tables, figures, furniture) carry over;
chapters are wrapped in ``SectionItem``s in spine order. OPF metadata
maps to ``Document`` fields, and embedded images are materialized into
``Asset`` records exactly like the DOCX parser.
"""

from udr_core.parsers.epub.options import EpubOptions
from udr_core.parsers.epub.parser import EpubParser

__all__ = ["EpubOptions", "EpubParser"]
