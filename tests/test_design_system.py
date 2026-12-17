# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import pytest
from pydantic import ValidationError

from udr_core.design import (
    DesignFormatError,
    DesignSystem,
    lint_design_document,
    merge_design_systems,
    parse_design_md,
    resolve_token,
    resolve_value,
    to_css_variables,
    to_dtcg,
)
from udr_core.design.tokens import TokenResolutionError


def test_parse_design_md_frontmatter_and_preserve_prose() -> None:
    source = '''---
name: Test System
colors:
  primary: "#123456"
---
## Overview
Calm and precise.
'''
    document = parse_design_md(source)
    assert document.design_system.name == "Test System"
    assert document.design_system.colors["primary"] == "#123456"
    assert document.sections[0].canonical_name == "Overview"
    assert "Calm and precise." in document.markdown


def test_parse_interleaved_yaml_and_preserve_custom_groups() -> None:
    source = '''---
name: Interleaved
---
## Colors
```yaml
colors:
  primary: "#123456"
custom_brand:
  icon_style: geometric
```
## Product-specific Rules
Keep the hierarchy clear.
'''
    document = parse_design_md(source)
    assert document.design_system.colors["primary"] == "#123456"
    custom = document.design_system.model_extra["custom_brand"]
    assert custom["icon_style"] == "geometric"
    assert document.sections[-1].heading == "Product-specific Rules"


def test_duplicate_top_level_groups_across_yaml_blocks_are_rejected() -> None:
    source = '''---
name: Duplicate
colors:
  primary: "#123456"
---
```yaml
colors:
  secondary: "#654321"
```
'''
    with pytest.raises(DesignFormatError, match="defined more than once"):
        parse_design_md(source)


def test_duplicate_yaml_mapping_keys_are_rejected() -> None:
    source = '''---
name: Duplicate key
colors:
  primary: "#123456"
  primary: "#654321"
---
'''
    with pytest.raises(DesignFormatError, match="duplicate key"):
        parse_design_md(source)


def test_duplicate_canonical_sections_are_rejected() -> None:
    source = '''---
name: Duplicate section
---
## Overview
One.
## Brand & Style
Two.
'''
    with pytest.raises(DesignFormatError, match="Duplicate DESIGN.md section"):
        parse_design_md(source)


def test_token_reference_resolution_and_cycle_detection() -> None:
    system = DesignSystem.model_validate({
        "name": "Aliases",
        "colors": {"primary": "#123456", "accent": "{colors.primary}"},
        "components": {"button": {"backgroundColor": "{colors.accent}"}},
    })
    assert resolve_token(system, "components.button.backgroundColor") == "#123456"
    with pytest.raises(TokenResolutionError, match="cycle"):
        resolve_value({"a": "{b}", "b": "{a}"}, {"a": "{b}", "b": "{a}"})
    with pytest.raises(TokenResolutionError, match="Unresolved"):
        resolve_value("{colors.missing}", system.token_tree())


def test_linter_checks_contrast_and_broken_references() -> None:
    source = '''---
name: Low Contrast
colors:
  primary: "#777777"
  white: "#FFFFFF"
  bad: "{colors.missing}"
typography:
  body:
    fontFamily: Arial
components:
  button:
    backgroundColor: "#777777"
    textColor: "#FFFFFF"
---
## Overview
A test.
'''
    report = lint_design_document(parse_design_md(source))
    broken = any(
        item.rule == "broken-ref" and item.severity == "error"
        for item in report.findings
    )
    contrast = any(
        item.rule == "contrast-ratio" and item.severity == "warning"
        for item in report.findings
    )
    assert broken
    assert contrast
    assert not report.ok


def test_exporters_preserve_tokens() -> None:
    system = DesignSystem.model_validate({
        "name": "Export",
        "colors": {"primary": "#123456"},
        "spacing": {"sm": "8px"},
    })
    dtcg = to_dtcg(system)
    assert dtcg["colors"]["primary"]["$type"] == "color"
    assert dtcg["colors"]["primary"]["$value"] == "#123456"
    assert dtcg["$schema"].endswith("/format/")
    css = to_css_variables(system)
    assert "--udr-colors-primary: #123456;" in css
    assert "--udr-spacing-sm: 8px;" in css
    system_with_component = DesignSystem.model_validate({
        "name": "CSS references",
        "colors": {"primary": "#123456"},
        "components": {"button-primary": {"backgroundColor": "{colors.primary}"}},
    })
    referenced_css = to_css_variables(system_with_component)
    assert "var(--udr-colors-primary)" in referenced_css


def test_dtcg_export_uses_typed_typography_values() -> None:
    system = DesignSystem.model_validate({
        "name": "Typed typography",
        "typography": {
            "body": {
                "fontFamily": "Inter",
                "fontSize": "16px",
                "fontWeight": 400,
                "lineHeight": 1.5,
            }
        },
    })
    dtcg = to_dtcg(system)
    body = dtcg["typography"]["body"]
    assert body["fontFamily"]["$type"] == "fontFamily"
    assert body["fontSize"]["$type"] == "dimension"
    assert body["fontWeight"]["$type"] == "fontWeight"
    assert body["lineHeight"]["$type"] == "number"


def test_parent_child_design_system_merge() -> None:
    parent = DesignSystem.model_validate({
        "name": "Parent", "colors": {"primary": "#123456", "surface": "#ffffff"},
        "spacing": {"sm": "8px"},
    })
    child = DesignSystem.model_validate({
        "name": "Child", "colors": {"primary": "#654321"},
        "spacing": {"md": "16px"},
    })
    merged = merge_design_systems(parent, child)
    assert merged.name == "Child"
    assert merged.colors == {"primary": "#654321", "surface": "#ffffff"}
    assert merged.spacing == {"sm": "8px", "md": "16px"}


def test_theme_design_reference_contract() -> None:
    from udr_core.design import ThemeManifest

    manifest = ThemeManifest.model_validate({
        "name": "test-theme",
        "default_design_system": "light",
        "design_systems": {
            "light": {"name": "Light", "path": "DESIGN.md", "mode": "light"}
        },
    })
    assert manifest.design_systems["light"].path == "DESIGN.md"
    assert manifest.default_design_system == "light"
    with pytest.raises(ValidationError, match="default_design_system"):
        ThemeManifest.model_validate({
            "name": "invalid-theme",
            "default_design_system": "dark",
            "design_systems": {"light": {"name": "Light", "path": "DESIGN.md"}},
        })
