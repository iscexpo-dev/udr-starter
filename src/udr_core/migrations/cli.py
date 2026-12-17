# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""``udr-migrate`` command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from udr_core.migrations import (
    CURRENT_SCHEMA_VERSION,
    MigrationError,
    MigrationRegistry,
)
from udr_core.models.document import Document

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_MIGRATION = 3
EXIT_INTERNAL = 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="udr-migrate",
        description="Migrate a UDR JSON document to a target schema version.",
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
        help="output path (default: stdout)",
    )
    parser.add_argument(
        "--target",
        default=None,
        help=f"target schema version (default: {CURRENT_SCHEMA_VERSION})",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="report whether migration is needed without writing output",
    )
    return parser


def _read_payload(path: str) -> dict[str, Any]:
    text = sys.stdin.read() if path == "-" else Path(path).read_text(
        encoding="utf-8"
    )
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("input is not a JSON object")
    return value


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    try:
        payload = _read_payload(args.input)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"udr-migrate: error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    registry = MigrationRegistry.builtin()
    current = payload.get("schema_version")
    target = args.target or CURRENT_SCHEMA_VERSION

    if args.check:
        try:
            steps = registry.plan(str(current), target)
        except MigrationError as exc:
            check_err: dict[str, Any] = {
                "code": exc.code,
                "message": exc.message,
            }
            print(
                f"udr-migrate: error: {json.dumps(check_err)}",
                file=sys.stderr,
            )
            return EXIT_MIGRATION
        needed = [f"{m.from_version}->{m.to_version}:{m.name}" for m in steps]
        print(json.dumps({
            "schema_version": current,
            "target": target,
            "migrations": needed,
            "up_to_date": not needed,
        }))
        return EXIT_OK

    try:
        migrated = registry.migrate_payload(payload, target=target)
        # Validate the migrated payload against the Document model.
        Document.model_validate(migrated)
    except MigrationError as exc:
        payload_err: dict[str, Any] = {
            "code": exc.code,
            "message": exc.message,
            "step": exc.step,
        }
        print(
            f"udr-migrate: error: {json.dumps(payload_err)}",
            file=sys.stderr,
        )
        return EXIT_MIGRATION
    except ValidationError as exc:
        print(
            f"udr-migrate: error: migrated payload is not a valid "
            f"UDR document: {exc.error_count()} validation error(s)",
            file=sys.stderr,
        )
        return EXIT_MIGRATION

    output = json.dumps(migrated, indent=2) + "\n"
    if args.output is not None:
        try:
            args.output.write_text(output, encoding="utf-8")
        except OSError as exc:
            print(f"udr-migrate: error: {exc}", file=sys.stderr)
            return EXIT_USAGE
    else:
        sys.stdout.write(output)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
