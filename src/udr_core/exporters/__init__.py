# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Exporter plugin infrastructure (M5).

Exporters turn a validated ``Document`` into a target format. They are
named plugins registered in ``ExporterRegistry``; built-ins cover
Markdown, HTML, plain text, and PDF. Exporters must not mutate the
input document and must document their fidelity limits.
"""

from udr_core.exporters.html import HtmlExporter
from udr_core.exporters.markdown import MarkdownExporter
from udr_core.exporters.pdf import PdfExporter
from udr_core.exporters.plaintext import PlaintextExporter
from udr_core.exporters.registry import ExporterError, ExporterRegistry

__all__ = [
    "ExporterError",
    "ExporterRegistry",
    "HtmlExporter",
    "MarkdownExporter",
    "PdfExporter",
    "PlaintextExporter",
]
