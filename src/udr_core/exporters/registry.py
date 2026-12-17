# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Deterministic exporter registry (M5).

Mirrors ``ProcessorRegistry``: named ``ExporterPlugin``s are registered
explicitly; ``export`` selects by name (or the single registered
default), validates options against the exporter's ``options_model``,
and writes to a binary destination.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, BinaryIO

from pydantic import BaseModel, ValidationError

from udr_core.exporters.base import BaseExporter
from udr_core.models.document import Document
from udr_core.sandbox import SandboxError, SandboxPolicy, coerce_policy


def _export_to_bytes(
    exporter: BaseExporter[Any],
    document: Document,
    options: BaseModel,
) -> bytes:
    """Sandbox child entry: export to an in-memory buffer."""
    import io

    buffer = io.BytesIO()
    exporter.export(document, buffer, options=options)
    return buffer.getvalue()


class ExporterError(Exception):
    """Structured exporter failure."""

    def __init__(self, code: str, message: str, *, exporter: str | None = None):
        self.code = code
        self.message = message
        self.exporter = exporter
        super().__init__(message)


class ExporterRegistry:
    """Registry of exporter plugins."""

    def __init__(self, exporters: tuple[BaseExporter[Any], ...] = ()) -> None:
        self._exporters: dict[str, BaseExporter[Any]] = {}
        for exporter in exporters:
            self.register(exporter)

    @classmethod
    def builtin(cls) -> ExporterRegistry:
        """Registry with UDR's built-in exporters."""
        from udr_core.exporters.html import HtmlExporter
        from udr_core.exporters.markdown import MarkdownExporter
        from udr_core.exporters.pdf import PdfExporter
        from udr_core.exporters.plaintext import PlaintextExporter

        return cls((
            MarkdownExporter(),
            HtmlExporter(),
            PlaintextExporter(),
            PdfExporter(),
        ))

    def register(self, exporter: BaseExporter[Any], *, replace: bool = False) -> None:
        name = exporter.name
        if name in self._exporters and not replace:
            raise ValueError(f"Exporter already registered: {name}")
        self._exporters[name] = exporter

    def get(self, name: str) -> BaseExporter[Any]:
        try:
            return self._exporters[name]
        except KeyError as exc:
            raise ExporterError(
                "unknown-exporter",
                f"No exporter registered with name {name!r}",
                exporter=name,
            ) from exc

    def exporters(self) -> tuple[str, ...]:
        return tuple(sorted(self._exporters))

    def export(
        self,
        document: Document,
        destination: BinaryIO,
        *,
        exporter_name: str | None = None,
        options: Mapping[str, Any] | BaseModel | None = None,
        sandbox: SandboxPolicy | Mapping[str, Any] | None = None,
    ) -> None:
        """Export ``document`` to ``destination`` (binary stream).

        ``sandbox`` accepts a ``SandboxPolicy`` or mapping; when
        enabled the exporter runs in a child process and the result
        bytes are written to ``destination`` by the parent.
        """
        if exporter_name is None:
            if len(self._exporters) == 1:
                exporter_name = next(iter(self._exporters))
            else:
                raise ExporterError(
                    "exporter-required",
                    "Multiple exporters registered; specify exporter_name",
                )
        exporter = self.get(exporter_name)
        try:
            validated = _validate_options(exporter, options)
        except (ValueError, TypeError) as exc:
            raise ExporterError(
                "invalid-options",
                f"Invalid options for exporter {exporter.name!r}: {exc}",
                exporter=exporter_name,
            ) from exc
        policy = coerce_policy(sandbox)
        try:
            if policy.enabled:
                from udr_core.sandbox import run_sandboxed

                blob = run_sandboxed(
                    _export_to_bytes,
                    (exporter, document, validated),
                    policy=policy,
                )
                destination.write(blob)
                return
            exporter.export(document, destination, options=validated)
        except ExporterError:
            raise
        except SandboxError as exc:
            raise ExporterError(
                exc.code, exc.message, exporter=exporter_name
            ) from exc
        except Exception as exc:
            raise ExporterError(
                "exporter-error",
                f"{type(exc).__name__}: {exc}",
                exporter=exporter_name,
            ) from exc


def _validate_options(
    exporter: BaseExporter[Any], options: Mapping[str, Any] | BaseModel | None
) -> BaseModel:
    model: type[BaseModel] = exporter.options_model
    if options is None:
        return model()
    if isinstance(options, model):
        return options
    if isinstance(options, BaseModel):
        raise ValueError(
            f"Options for exporter {exporter.name!r} must be "
            f"{model.__name__}, got {type(options).__name__}"
        )
    if isinstance(options, Mapping):
        try:
            return model.model_validate(dict(options))
        except ValidationError as exc:
            raise ValueError(str(exc)) from exc
    raise ValueError(
        f"Options for exporter {exporter.name!r} must be a mapping "
        "or a BaseModel instance"
    )


def guess_exporter_for_path(path: str | Path) -> str | None:
    """Best-effort exporter name from an output filename suffix."""
    suffix = Path(path).suffix.lower()
    return {
        ".md": "markdown",
        ".markdown": "markdown",
        ".html": "html",
        ".htm": "html",
        ".txt": "plaintext",
        ".pdf": "pdf",
    }.get(suffix)
