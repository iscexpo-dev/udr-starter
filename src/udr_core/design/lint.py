# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import re
from typing import Any

from udr_core.design.models import DesignDocument, DesignFinding, DesignLintReport
from udr_core.design.tokens import (
    TokenResolutionError,
    iter_token_references,
    resolve_value,
)

_CANONICAL_ORDER = [
    "Overview", "Colors", "Typography", "Layout", "Elevation & Depth",
    "Shapes", "Motion & Micro-interaction", "Voice & Content Strategy",
    "Components", "Do's and Don'ts",
]

_HEX = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def _to_rgb(color: Any) -> tuple[float, float, float] | None:
    if not isinstance(color, str):
        return None
    match = _HEX.fullmatch(color.strip())
    if not match:
        return None
    raw = match.group(1)
    # Alpha colors need a known compositing surface; do not misreport them.
    if len(raw) in (4, 8):
        return None
    if len(raw) == 3:
        raw = "".join(character * 2 for character in raw)
    else:
        raw = raw[:6]
    channels = [int(raw[index:index + 2], 16) / 255 for index in (0, 2, 4)]
    def linear(channel: float) -> float:
        if channel <= 0.04045:
            return channel / 12.92
        return float(((channel + 0.055) / 1.055) ** 2.4)
    return tuple(linear(channel) for channel in channels)  # type: ignore[return-value]


def _contrast_ratio(foreground: Any, background: Any) -> float | None:
    fg, bg = _to_rgb(foreground), _to_rgb(background)
    if fg is None or bg is None:
        return None
    lum_fg = 0.2126 * fg[0] + 0.7152 * fg[1] + 0.0722 * fg[2]
    lum_bg = 0.2126 * bg[0] + 0.7152 * bg[1] + 0.0722 * bg[2]
    lighter, darker = max(lum_fg, lum_bg), min(lum_fg, lum_bg)
    return (lighter + 0.05) / (darker + 0.05)


def lint_design_document(document: DesignDocument) -> DesignLintReport:
    system = document.design_system
    tree = system.token_tree()
    findings: list[DesignFinding] = []

    for location, reference in iter_token_references(tree):
        try:
            resolve_value(f"{{{reference}}}", tree, (location,))
        except TokenResolutionError as exc:
            findings.append(
                DesignFinding(
                    rule="broken-ref",
                    severity="error",
                    message=str(exc),
                    token_path=location,
                )
            )

    omitted = {
        item if isinstance(item, str) else item.section
        for item in system.omitted
    }
    if system.colors and "primary" not in system.colors:
        findings.append(DesignFinding(
            rule="missing-primary", severity="warning",
            message="Colors are defined but no colors.primary token exists.",
            token_path="colors.primary",
        ))
    if system.colors and not system.typography and "typography" not in omitted:
        findings.append(DesignFinding(
            rule="missing-typography", severity="warning",
            message="Colors are defined but no typography tokens exist.",
            token_path="typography",
        ))

    section_positions = [
        _CANONICAL_ORDER.index(section.canonical_name)
        for section in document.sections
        if section.canonical_name in _CANONICAL_ORDER
    ]
    if section_positions != sorted(section_positions):
        findings.append(DesignFinding(
            rule="section-order", severity="warning",
            message="Canonical DESIGN.md sections are not in the recommended order.",
        ))

    present_sections = {section.canonical_name for section in document.sections}
    for canonical in _CANONICAL_ORDER:
        normalized = canonical.casefold()
        omitted_normalized = {name.casefold() for name in omitted}
        if canonical not in present_sections and normalized not in omitted_normalized:
            findings.append(DesignFinding(
                rule="missing-sections", severity="info",
                message=f"Optional section '{canonical}' is not present.",
            ))

    for component_name, properties in system.components.items():
        background = properties.get("backgroundColor")
        foreground = properties.get("textColor")
        if background is None or foreground is None:
            continue
        try:
            resolved_background = resolve_value(background, tree)
            resolved_foreground = resolve_value(foreground, tree)
        except TokenResolutionError:
            continue
        ratio = _contrast_ratio(resolved_foreground, resolved_background)
        if ratio is not None and ratio < 4.5:
            findings.append(DesignFinding(
                rule="contrast-ratio", severity="warning",
                message=(f"{component_name} has a contrast ratio of {ratio:.2f}:1; "
                         "WCAG AA requires 4.5:1 for normal text."),
                token_path=f"components.{component_name}",
            ))

    token_count = sum(1 for _ in iter_token_references(tree))
    findings.append(DesignFinding(
        rule="token-summary", severity="info",
        message=f"Found {token_count} token reference(s) in the design-system tree.",
    ))
    return DesignLintReport(findings=findings)
