# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""``udr-convert`` command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from udr_core.parsers.base import ParseError, ParserContext
from udr_core.parsers.registry import ParserRegistry, guess_media_type

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_PARSE = 3
EXIT_INTERNAL = 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="udr-convert",
        description="Convert a source document into a UDR JSON document.",
    )
    parser.add_argument("input", type=Path, help="source document path")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="output JSON path (default: stdout)",
    )
    parser.add_argument(
        "--parser",
        dest="parser_name",
        default=None,
        help="explicit parser name (overrides detection)",
    )
    parser.add_argument(
        "--media-type",
        default=None,
        help="override the detected media type",
    )
    parser.add_argument(
        "--format",
        choices=["json"],
        default="json",
        help="output format (only 'json' is supported)",
    )
    parser.add_argument(
        "--options",
        default=None,
        help="parser options as a JSON object, or @path/to/file.json",
    )
    parser.add_argument(
        "--assets-dir",
        type=Path,
        default=None,
        help="directory where parsers may write extracted assets",
    )
    parser.add_argument(
        "--load-plugins",
        action="store_true",
        help="explicitly load third-party parser entry points",
    )
    parser.add_argument(
        "--process",
        dest="process_name",
        default=None,
        help="run a built-in processor over the parsed document "
        "(e.g. 'ocr')",
    )
    parser.add_argument(
        "--process-options",
        default=None,
        help="processor options as a JSON object, or @path/to/file.json",
    )
    parser.add_argument(
        "--sandbox",
        default=None,
        help="sandbox policy as a JSON object, or @path/to/file.json "
        "(applies to parsing and --process)",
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
        raise ValueError("--options must be a JSON object")
    return value


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    try:
        options = _load_options(args.options)
        process_options = _load_options(args.process_options)
        sandbox = _load_options(args.sandbox)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"udr-convert: error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if not args.input.is_file():
        print(f"udr-convert: error: input not found: {args.input}", file=sys.stderr)
        return EXIT_USAGE

    registry = ParserRegistry.builtin()
    if args.load_plugins:
        registry.load_entry_points()

    media_type = args.media_type or guess_media_type(str(args.input))
    context = ParserContext(
        source_name=str(args.input),
        media_type=media_type,
        assets_dir=args.assets_dir,
    )

    try:
        with args.input.open("rb") as handle:
            document = registry.parse(
                handle,
                source_name=str(args.input),
                media_type=media_type,
                parser_name=args.parser_name,
                options=options,
                context=context,
                sandbox=sandbox,
            )
    except ParseError as exc:
        print(f"udr-convert: error: {json.dumps(exc.to_dict())}", file=sys.stderr)
        return EXIT_PARSE
    except OSError as exc:
        print(f"udr-convert: error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as exc:  # defensive: never leak tracebacks as contract
        print(
            "udr-convert: error: "
            + json.dumps(
                {
                    "code": "internal-error",
                    "message": f"{type(exc).__name__}: {exc}",
                    "parser": "udr-core",
                    "phase": "cli",
                    "source": str(args.input),
                    "page_number": None,
                    "recoverable": False,
                    "details": {},
                }
            ),
            file=sys.stderr,
        )
        return EXIT_INTERNAL

    if args.process_name:
        from udr_core.processors.registry import (
            ProcessorError,
            ProcessorRegistry,
        )

        try:
            document = ProcessorRegistry.builtin().process(
                document,
                processor_name=args.process_name,
                options=process_options,
                sandbox=sandbox,
            )
        except ProcessorError as exc:
            error_payload = {
                "code": exc.code,
                "message": exc.message,
                "processor": exc.processor,
            }
            print(
                f"udr-convert: error: {json.dumps(error_payload)}",
                file=sys.stderr,
            )
            return EXIT_PARSE

    payload = document.model_dump_json(indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
