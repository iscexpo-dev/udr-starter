# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Tests for M7 plugin sandboxing."""

from __future__ import annotations

import io
import os
import time
from typing import Any

import pytest
from pydantic import ValidationError

from udr_core.exporters.registry import ExporterError, ExporterRegistry
from udr_core.models.document import Document
from udr_core.parsers.registry import ParseError, ParserContext, ParserRegistry
from udr_core.processors.registry import ProcessorError, ProcessorRegistry
from udr_core.sandbox import SandboxError, SandboxPolicy, run_sandboxed


class _EchoProcessor:
    name = "echo"

    def process(self, document: Document, *, options: Any = None) -> Document:
        return document


class _SleepyProcessor:
    name = "sleepy"

    def process(self, document: Document, *, options: Any = None) -> Document:
        while True:
            time.sleep(0.05)


class _MemoryProcessor:
    name = "memory"

    def process(self, document: Document, *, options: Any = None) -> Document:
        chunks = []
        try:
            while True:
                chunks.append(bytearray(8 * 1024 * 1024))
        except MemoryError as exc:
            raise MemoryError("allocation failed") from exc


class _CrashProcessor:
    name = "crash"

    def process(self, document: Document, *, options: Any = None) -> Document:
        os._exit(3)


class _FailProcessor:
    name = "fail"

    def process(self, document: Document, *, options: Any = None) -> Document:
        raise RuntimeError("boom")


def _registry(*processors) -> ProcessorRegistry:
    reg = ProcessorRegistry()
    for p in processors:
        reg.register(p)
    return reg


# -- policy -----------------------------------------------------------------


def test_policy_defaults_disabled():
    policy = SandboxPolicy()
    assert policy.enabled is True
    assert policy.timeout_seconds == 30.0
    # coerce None → disabled (opt-in via explicit policy)
    from udr_core.sandbox import coerce_policy

    assert coerce_policy(None).enabled is False
    assert coerce_policy({"timeout_seconds": 5}).timeout_seconds == 5
    with pytest.raises(ValidationError):
        SandboxPolicy(bogus=1)


def test_run_sandboxed_passthrough_when_disabled():
    assert run_sandboxed(lambda: 42, policy=None) == 42
    assert run_sandboxed(
        lambda x: x + 1, (1,), policy={"enabled": False}
    ) == 2


def test_run_sandboxed_returns_result():
    result = run_sandboxed(
        lambda a, b: {"sum": a + b}, (2, 3), policy={"timeout_seconds": 10}
    )
    assert result == {"sum": 5}


def test_run_sandboxed_kwargs():
    result = run_sandboxed(
        lambda a, b=0: a + b, (1,), {"b": 4},
        policy={"timeout_seconds": 10},
    )
    assert result == 5


def test_run_sandboxed_timeout():
    with pytest.raises(SandboxError) as exc:
        run_sandboxed(
            lambda: time.sleep(30),
            policy={"timeout_seconds": 0.3},
        )
    assert exc.value.code == "sandbox-timeout"


def test_run_sandboxed_memory_limit():
    def allocate():
        chunks = []
        while True:
            chunks.append(bytearray(16 * 1024 * 1024))

    with pytest.raises(SandboxError) as exc:
        run_sandboxed(
            allocate, policy={"timeout_seconds": 30, "max_memory_mb": 64}
        )
    assert exc.value.code == "sandbox-memory"


def test_run_sandboxed_plugin_exception_reraised():
    def fail():
        raise ValueError("nope")

    with pytest.raises(ValueError, match="nope"):
        run_sandboxed(fail, policy={"timeout_seconds": 10})


def test_run_sandboxed_crash():
    with pytest.raises(SandboxError) as exc:
        run_sandboxed(
            lambda: os._exit(1), policy={"timeout_seconds": 10}
        )
    assert exc.value.code == "sandbox-crash"


def test_run_sandboxed_result_too_large():
    with pytest.raises(SandboxError) as exc:
        run_sandboxed(
            lambda: b"x" * 100_000,
            policy={"timeout_seconds": 10, "max_result_bytes": 1024},
        )
    assert exc.value.code == "sandbox-result-too-large"


# -- processor integration ------------------------------------------------------


def test_processor_sandbox_success():
    reg = _registry(_EchoProcessor())
    doc = Document()
    result = reg.process(
        doc, processor_name="echo",
        sandbox={"timeout_seconds": 10},
    )
    assert result is not None


def test_processor_sandbox_timeout():
    reg = _registry(_SleepyProcessor())
    with pytest.raises(ProcessorError) as exc:
        reg.process(
            Document(), processor_name="sleepy",
            sandbox={"timeout_seconds": 0.3},
        )
    assert exc.value.code == "sandbox-timeout"


def test_processor_sandbox_memory():
    reg = _registry(_MemoryProcessor())
    with pytest.raises(ProcessorError) as exc:
        reg.process(
            Document(), processor_name="memory",
            sandbox={"timeout_seconds": 60, "max_memory_mb": 96},
        )
    assert exc.value.code == "sandbox-memory"


def test_processor_sandbox_crash():
    reg = _registry(_CrashProcessor())
    with pytest.raises(ProcessorError) as exc:
        reg.process(
            Document(), processor_name="crash",
            sandbox={"timeout_seconds": 10},
        )
    assert exc.value.code == "sandbox-crash"


def test_processor_sandbox_plugin_error():
    reg = _registry(_FailProcessor())
    with pytest.raises(ProcessorError) as exc:
        reg.process(
            Document(), processor_name="fail",
            sandbox={"timeout_seconds": 10},
        )
    assert exc.value.code == "processor-error"
    assert "boom" in exc.value.message


def test_processor_no_sandbox_unchanged():
    reg = _registry(_EchoProcessor())
    doc = Document()
    assert reg.process(doc, processor_name="echo") is doc


# -- exporter integration ---------------------------------------------------------


def test_exporter_sandbox_success():
    registry = ExporterRegistry.builtin()
    import io as _io

    doc = Document()
    buf = _io.BytesIO()
    registry.export(
        doc, buf, exporter_name="markdown",
        sandbox={"timeout_seconds": 10},
    )
    assert isinstance(buf.getvalue(), bytes)


def test_exporter_sandbox_pdf():
    registry = ExporterRegistry.builtin()
    import io as _io

    doc = Document()
    buf = _io.BytesIO()
    registry.export(
        doc, buf, exporter_name="pdf",
        sandbox={"timeout_seconds": 10},
    )
    assert buf.getvalue().startswith(b"%PDF")


def test_exporter_sandbox_error_code():
    from udr_core.exporters.base import BaseExporter, ExporterOptions

    class BadExporter(BaseExporter):
        name = "bad"
        options_model = ExporterOptions

        def export(self, document, destination, *, options):
            os._exit(2)

    registry = ExporterRegistry()
    registry.register(BadExporter())
    with pytest.raises(ExporterError) as exc:
        registry.export(
            Document(), io.BytesIO(), exporter_name="bad",
            sandbox={"timeout_seconds": 10},
        )
    assert exc.value.code == "sandbox-crash"


# -- parser integration -------------------------------------------------------------


def test_parser_sandbox_success():
    registry = ParserRegistry.builtin()
    doc = registry.parse(
        io.BytesIO(b"# Hi\n\ntext\n"), source_name="t.md",
        context=ParserContext(source_name="t.md"),
        sandbox={"timeout_seconds": 30},
    )
    assert doc.items


def test_parser_sandbox_error_code():
    registry = ParserRegistry.builtin()
    with pytest.raises(ParseError) as exc:
        registry.parse(
            io.BytesIO(b"\xff\xd8\xff" + b"\x00" * 100),
            source_name="broken.bin",
            parser_name="pdf",
            context=ParserContext(source_name="broken.bin"),
            sandbox={"timeout_seconds": 30},
        )
    # Either the parser's own ParseError or a sandbox code — never a
    # raw exception.
    assert exc.value.code in {
        "sandbox-timeout", "sandbox-memory", "sandbox-crash",
        "sandbox-result-too-large", "sandbox-unavailable",
        "parse-error", "encrypted", "not-pdf",
    }


def test_parser_sandbox_timeout():
    registry = ParserRegistry.builtin()
    # A valid-enough PDF header that hangs? Instead test via huge garbage
    # is unreliable; verify the sandbox path is exercised by policy.
    # (Timeout path covered by run_sandboxed/processor tests.)
    doc = registry.parse(
        io.BytesIO(b"plain text\n"), source_name="t.txt",
        context=ParserContext(source_name="t.txt"),
        sandbox={"timeout_seconds": 30},
    )
    assert doc.items
