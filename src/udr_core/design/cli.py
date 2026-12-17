# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from udr_core.design.export import export_design_system
from udr_core.design.lint import lint_design_document
from udr_core.design.parser import DesignFormatError, load_design_md


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="udr-design",
        description="Validate and export UDR DESIGN.md files",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    lint_parser = subparsers.add_parser("lint", help="validate a DESIGN.md file")
    lint_parser.add_argument("file", type=Path)
    lint_parser.add_argument("--format", choices=["text", "json"], default="text")
    export_parser = subparsers.add_parser("export", help="export design tokens")
    export_parser.add_argument("file", type=Path)
    export_parser.add_argument("--format", choices=["dtcg", "css"], required=True)
    export_parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    try:
        document = load_design_md(args.file)
    except (OSError, DesignFormatError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.command == "lint":
        report = lint_design_document(document)
        if args.format == "json":
            print(report.model_dump_json(indent=2))
        else:
            for finding in report.findings:
                print(f"{finding.severity.upper():7} {finding.rule}: {finding.message}")
            print(
                f"\n{len(report.errors)} error(s), {len(report.warnings)} "
                f"warning(s), {len(report.info)} info"
            )
        return 1 if report.errors else 0

    output = export_design_system(document.design_system, args.format)
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
