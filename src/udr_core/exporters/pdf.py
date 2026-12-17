# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""PDF exporter: render a ``Document`` to PDF bytes (M6).

Wraps ``udr_core.renderers.pdf.render_pdf`` in the exporter plugin
contract so ``udr-export --exporter pdf`` (or a ``.pdf`` output
suffix) produces PDF output.
"""

from __future__ import annotations

from typing import BinaryIO, ClassVar

from udr_core.exporters.base import BaseExporter
from udr_core.exporters.registry import ExporterError
from udr_core.models.document import Document
from udr_core.renderers.pdf.options import PdfRenderOptions
from udr_core.renderers.pdf.renderer import render_pdf


class PdfExporter(BaseExporter[PdfRenderOptions]):
    """Exporter plugin producing PDF 1.4 output."""

    name: ClassVar[str] = "pdf"
    options_model: ClassVar[type[PdfRenderOptions]] = PdfRenderOptions

    def export(
        self,
        document: Document,
        destination: BinaryIO,
        *,
        options: PdfRenderOptions,
    ) -> None:
        try:
            destination.write(render_pdf(document, options=options))
        except Exception as exc:
            raise ExporterError(
                "exporter-error",
                f"{type(exc).__name__}: {exc}",
                exporter=self.name,
            ) from exc
