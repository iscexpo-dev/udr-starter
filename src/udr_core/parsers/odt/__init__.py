# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""ODT ingestion: ODF text document -> UDR ``Document``.

``content.xml`` block content becomes items: ``text:h`` headings build
a ``SectionItem`` hierarchy by ``text:outline-level``, ``text:p``
paragraphs become styled ``TextItem``s (``text:span``/``text:a`` ->
``TextRun`` formatting and links), ``text:list`` becomes nested
``GroupItem(role=list)``, ``table:table`` becomes ``TableItem`` with
row/column spans and header rows, ``draw:frame`` pictures materialize
into ``Asset`` records, and ``office:footnote``/``office:endnote``
bodies become ``role="footnote"`` items. ``styles.xml`` supplies
character/paragraph/table styles, list-style kind, master-page
headers/footers (-> ``furniture``) and page-layout names (->
metadata). ``meta.xml`` supplies the document title.
"""

from udr_core.parsers.odt.options import OdtOptions
from udr_core.parsers.odt.parser import OdtParser

__all__ = ["OdtOptions", "OdtParser"]
