# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""``udr-export`` command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, BinaryIO

from pydantic import ValidationError

from udr_core.exporters.registry import (
    ExporterError,
    ExporterRegistry,
    guess_exporter_for_path,
)
from udr_core.models.document import Document

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_EXPORT = 3
EXIT_INTERNAL = 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="udr-export",
        description="Export a UDR JSON document to a target format.",
    )
    parser.add_argument(
        "input",
        type=str,
        help="UDR JSON document path, or '-' for stdin",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="output path (default: stdout; exporter inferred from suffix)",
    )
    parser.add_argument(
        "--exporter",
        dest="exporter_name",
        default=None,
        help="exporter name (overrides suffix inference)",
    )
    parser.add_argument(
        "--exporter-options",
        dest="exporter_options",
        default=None,
        help="exporter options as a JSON object, or @path/to/file.json",
    )
    parser.add_argument(
        "--sandbox",
        default=None,
        help="sandbox policy as a JSON object, or @path/to/file.json",
    )
    return parser


def _load_options(raw: str | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    text = raw
    if raw.startswith("@"):
        text = Path(raw[1:]).read_text(encoding="utf-8")
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("--exporter-options must be a JSON object")
    return value


def _read_document(path: str) -> Document:
    if path == "-":
        return Document.model_validate_json(sys.stdin.read())
    return Document.model_validate_json(
        Path(path).read_text(encoding="utf-8")
    )


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    try:
        options = _load_options(args.exporter_options)
        sandbox = _load_options(args.sandbox)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"udr-export: error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    exporter_name = args.exporter_name
    if exporter_name is None and args.output is not None:
        exporter_name = guess_exporter_for_path(args.output)

    try:
        document = _read_document(args.input)
    except OSError as exc:
        print(f"udr-export: error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except ValidationError as exc:
        print(
            "udr-export: error: input is not a valid UDR document: "
            f"{exc.error_count()} validation error(s)",
            file=sys.stderr,
        )
        return EXIT_USAGE

    registry = ExporterRegistry.builtin()

    def _export_to(destination: BinaryIO) -> int:
        try:
            registry.export(
                document,
                destination,
                exporter_name=exporter_name,
                options=options,
                sandbox=sandbox,
            )
        except ExporterError as exc:
            payload = {
                "code": exc.code,
                "message": exc.message,
                "exporter": exc.exporter,
            }
            print(
                f"udr-export: error: {json.dumps(payload)}",
                file=sys.stderr,
            )
            return EXIT_EXPORT
        return EXIT_OK

    if args.output is not None:
        try:
            with args.output.open("wb") as handle:
                return _export_to(handle)
        except OSError as exc:
            print(f"udr-export: error: {exc}", file=sys.stderr)
            return EXIT_USAGE
    return _export_to(sys.stdout.buffer)


if __name__ == "__main__":
    raise SystemExit(main())
