# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from udr_core.design.models import DesignSystem
from udr_core.design.tokens import flatten_tokens

_COLOR_GROUPS = {"colors"}
_DIMENSION_GROUPS = {"rounded", "spacing", "layout", "breakpoints"}
_DURATION_GROUPS = {"motion"}


def _type_for(path: str, value: Any) -> str:
    parts = path.split(".")
    group = parts[0]
    leaf = parts[-1]
    color_leaves = {"backgroundColor", "textColor", "borderColor", "color"}
    if group == "colors" or (group == "components" and leaf in color_leaves):
        return "color"
    if group == "typography":
        if leaf == "fontFamily":
            return "fontFamily"
        if leaf == "fontWeight":
            return "fontWeight"
        if leaf in {"fontSize", "letterSpacing"}:
            return "dimension"
        if leaf == "lineHeight":
            return "number" if isinstance(value, (int, float)) else "dimension"
        return "string"
    if group == "motion":
        if leaf in {"duration", "delay"}:
            return "duration"
        return "cubicBezier" if leaf == "timingFunction" else "string"
    if group in {"rounded", "spacing", "breakpoints", "layout"}:
        dimension = (
            isinstance(value, str)
            and re.search(r"(?:px|rem|em|vh|vw|ch|%|pt)$", value.strip())
        )
        if dimension:
            return "dimension"
        return "number" if isinstance(value, (int, float)) else "string"
    if group == "components":
        if leaf in {"rounded", "padding", "size", "height", "width"}:
            return "dimension"
        if leaf == "typography":
            return "typography"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    return "string"


def to_dtcg(system: DesignSystem) -> dict[str, Any]:
    """Export design tokens using the W3C Design Tokens Format shape."""
    tree = system.token_tree()
    result: dict[str, Any] = {}
    ignored = {"name", "version", "description", "omitted"}
    for category, values in tree.items():
        if category in ignored or not isinstance(values, Mapping):
            continue
        category_output: dict[str, Any] = {}
        for path, value in flatten_tokens(values).items():
            cursor = category_output
            segments = path.split(".")
            for segment in segments[:-1]:
                cursor = cursor.setdefault(segment, {})
            cursor[segments[-1]] = {
                "$type": _type_for(category + "." + path, value),
                "$value": value,
            }
        result[category] = category_output
    return {
        "$schema": "https://design-tokens.github.io/community-group/format/",
        **result,
    }


def _css_name(path: str) -> str:
    # Convert dotted/underscored paths into stable kebab-case custom properties.
    normalized = path.replace(".", "-").replace("_", "-")
    return re.sub(r"[^a-zA-Z0-9-]+", "-", normalized).lower().strip("-")


def to_css_variables(system: DesignSystem, *, prefix: str = "udr") -> str:
    lines = [":root {"]
    tree = system.token_tree()
    ignored = {"name", "version", "description", "omitted"}
    for category, values in tree.items():
        if category in ignored or not isinstance(values, Mapping):
            continue
        for path, value in flatten_tokens(values).items():
            if isinstance(value, (str, int, float)):
                if isinstance(value, str):
                    reference = re.fullmatch(r"\{([a-zA-Z0-9_.-]+)\}", value.strip())
                    if reference:
                        value = f"var(--{prefix}-{_css_name(reference.group(1))})"
                name = _css_name(category + "." + path)
                lines.append(f"  --{prefix}-{name}: {value};")
    lines.append("}")
    return "\n".join(lines) + "\n"


def export_design_system(system: DesignSystem, format: str) -> str:
    if format == "dtcg":
        return json.dumps(to_dtcg(system), indent=2, ensure_ascii=False) + "\n"
    if format in {"css", "css-variables"}:
        return to_css_variables(system)
    raise ValueError(f"Unsupported design token export format: {format}")
