# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""``udr-render`` command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from udr_core.models import Document
from udr_core.theme.errors import ThemeError
from udr_core.theme.loader import ThemeResolver
from udr_core.theme.render import render_html


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="udr-render",
        description="Render a UDR document JSON file to HTML with a theme.",
    )
    parser.add_argument("document", help="path to a UDR document JSON file")
    parser.add_argument(
        "theme",
        nargs="?",
        default="udr-default",
        help="theme name or path (default: udr-default)",
    )
    parser.add_argument(
        "--design-system",
        "-d",
        default=None,
        help="design-system variant key (default: theme default)",
    )
    parser.add_argument(
        "--output",
        "-o",
        default=None,
        help="write HTML to this file instead of stdout",
    )
    parser.add_argument(
        "--theme-dir",
        action="append",
        default=[],
        help="additional theme search directory (repeatable)",
    )
    args = parser.parse_args()

    try:
        payload = json.loads(Path(args.document).read_text(encoding="utf-8"))
        document = Document.model_validate(payload)
        resolver = ThemeResolver(args.theme_dir) if args.theme_dir else None
        html_output = render_html(
            document,
            args.theme,
            design_system=args.design_system,
            resolver=resolver,
        )
    except (OSError, json.JSONDecodeError, ValueError, ThemeError) as exc:
        print(f"udr-render: error: {exc}", file=sys.stderr)
        return 1

    if args.output:
        Path(args.output).write_text(html_output, encoding="utf-8")
    else:
        sys.stdout.write(html_output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
