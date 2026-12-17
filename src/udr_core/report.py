# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""``udr-report``: provenance completeness and asset audit for UDR JSON.

Reads a serialized ``Document`` and reports — at info level, never as
errors — which items lack provenance records, which assets lack
checksums, and basic document statistics. Exit code is 0 for any
schema-valid document; malformed input exits non-zero.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from udr_core.models.document import Document

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_INVALID = 3


def provenance_report(document: Document) -> dict[str, Any]:
    """Build the provenance/asset completeness report for ``document``."""
    items_without_provenance = [
        {
            "id": str(item.id),
            "kind": item.kind,
            "role": getattr(item, "role", None),
            "layer": item.layer,
        }
        for item in document.items
        if not item.provenance
    ]
    assets_without_checksum = [
        {"id": asset.id, "uri": asset.uri, "media_type": asset.media_type}
        for asset in document.assets
        if not asset.sha256
    ]
    sources = [
        {
            "id": source.id,
            "filename": source.filename,
            "media_type": source.media_type,
        }
        for source in document.sources
    ]
    kinds: dict[str, int] = {}
    for item in document.items:
        kinds[item.kind] = kinds.get(item.kind, 0) + 1

    return {
        "schema_version": document.schema_version,
        "document_id": str(document.id),
        "title": document.title,
        "statistics": {
            "items": len(document.items),
            "items_by_kind": dict(sorted(kinds.items())),
            "body_roots": len(document.body),
            "furniture_roots": len(document.furniture),
            "unplaced": len(document.unplaced),
            "pages": len(document.pages),
            "sources": len(document.sources),
            "assets": len(document.assets),
            "transformations": len(document.transformations),
        },
        "provenance": {
            "items_total": len(document.items),
            "items_with_provenance": len(document.items)
            - len(items_without_provenance),
            "items_without_provenance": items_without_provenance,
        },
        "sources": sources,
        "assets": {
            "total": len(document.assets),
            "with_sha256": len(document.assets) - len(assets_without_checksum),
            "without_sha256": assets_without_checksum,
        },
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="udr-report",
        description=(
            "Report provenance completeness and asset checksums "
            "for a UDR JSON document."
        ),
    )
    parser.add_argument(
        "input",
        type=Path,
        help="UDR JSON document path ('-' reads stdin)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if str(args.input) == "-":
            raw = sys.stdin.read()
        else:
            if not args.input.is_file():
                print(
                    f"udr-report: error: input not found: {args.input}",
                    file=sys.stderr,
                )
                return EXIT_USAGE
            raw = args.input.read_text(encoding="utf-8")
        document = Document.model_validate_json(raw)
    except (OSError, ValueError) as exc:
        print(f"udr-report: error: {exc}", file=sys.stderr)
        return EXIT_INVALID

    report = provenance_report(document)
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
