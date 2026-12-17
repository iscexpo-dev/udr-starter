# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Deterministic processor registry.

Mirrors ``ParserRegistry``'s shape at smaller scale: named
``ProcessorPlugin``s are registered explicitly, and ``process`` selects
by name (or the single registered default) and returns the transformed
``Document``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from udr_core.models.document import Document
from udr_core.plugins import ProcessorPlugin
from udr_core.sandbox import SandboxError, SandboxPolicy, coerce_policy


class ProcessorError(Exception):
    """Structured processor failure."""

    def __init__(self, code: str, message: str, *, processor: str | None = None):
        self.code = code
        self.message = message
        self.processor = processor
        super().__init__(message)


class ProcessorRegistry:
    """Registry of processor plugins."""

    def __init__(self, processors: tuple[ProcessorPlugin, ...] = ()) -> None:
        self._processors: dict[str, ProcessorPlugin] = {}
        for processor in processors:
            self.register(processor)

    @classmethod
    def builtin(cls) -> ProcessorRegistry:
        """Registry with UDR's built-in processors."""
        from udr_core.processors.ocr import OcrProcessor

        return cls((OcrProcessor(),))

    def register(self, processor: ProcessorPlugin, *, replace: bool = False) -> None:
        name = processor.name
        if name in self._processors and not replace:
            raise ValueError(f"Processor already registered: {name}")
        self._processors[name] = processor

    def get(self, name: str) -> ProcessorPlugin:
        try:
            return self._processors[name]
        except KeyError as exc:
            raise ProcessorError(
                "unknown-processor",
                f"No processor registered with name {name!r}",
                processor=name,
            ) from exc

    def processors(self) -> tuple[str, ...]:
        return tuple(sorted(self._processors))

    def process(
        self,
        document: Document,
        *,
        processor_name: str | None = None,
        options: Mapping[str, Any] | None = None,
        sandbox: SandboxPolicy | Mapping[str, Any] | None = None,
    ) -> Document:
        """Run a processor over ``document`` and return the result.

        ``sandbox`` accepts a ``SandboxPolicy`` or mapping; when
        enabled the processor runs in a child process with the
        policy's time/memory/result limits.
        """
        if processor_name is None:
            if len(self._processors) == 1:
                processor_name = next(iter(self._processors))
            else:
                raise ProcessorError(
                    "processor-required",
                    "Multiple processors registered; specify processor_name",
                )
        processor = self.get(processor_name)
        policy = coerce_policy(sandbox)
        try:
            if policy.enabled:
                from udr_core.sandbox import run_sandboxed

                result = run_sandboxed(
                    processor.process,
                    (document,),
                    {"options": options},
                    policy=policy,
                )
            else:
                result = processor.process(document, options=options)
        except ProcessorError:
            raise
        except SandboxError as exc:
            raise ProcessorError(
                exc.code, exc.message, processor=processor_name
            ) from exc
        except Exception as exc:
            raise ProcessorError(
                "processor-error",
                f"{type(exc).__name__}: {exc}",
                processor=processor_name,
            ) from exc
        if not isinstance(result, Document):
            raise ProcessorError(
                "invalid-result",
                f"Processor {processor_name!r} did not return a Document",
                processor=processor_name,
            )
        return result
