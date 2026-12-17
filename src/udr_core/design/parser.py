# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from yaml.constructor import ConstructorError

from udr_core.design.models import DesignDocument, DesignSection, DesignSystem


class DesignFormatError(ValueError):
    """Raised when a DESIGN.md file is structurally invalid."""


class _UniqueKeyLoader(yaml.SafeLoader):
    pass


def _construct_mapping(
    loader: _UniqueKeyLoader,
    node: yaml.MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError as exc:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found an unhashable key",
                key_node.start_mark,
            ) from exc
        if duplicate:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
)

_FRONT_MATTER = re.compile(
    r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL
)
_YAML_FENCE = re.compile(r"```yaml[ \t]*\r?\n(.*?)\r?\n```", re.IGNORECASE | re.DOTALL)
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)

_CANONICAL_SECTIONS = {
    "overview": "Overview",
    "brand & style": "Overview",
    "colors": "Colors",
    "typography": "Typography",
    "layout": "Layout",
    "layout & spacing": "Layout",
    "elevation & depth": "Elevation & Depth",
    "elevation": "Elevation & Depth",
    "shapes": "Shapes",
    "motion & micro-interaction": "Motion & Micro-interaction",
    "motion & micro-interactions": "Motion & Micro-interaction",
    "motion": "Motion & Micro-interaction",
    "voice & content strategy": "Voice & Content Strategy",
    "components": "Components",
    "do's and don'ts": "Do's and Don'ts",
}


def _load_yaml_mapping(raw: str, *, source: str) -> dict[str, Any]:
    try:
        value = yaml.load(raw, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as exc:
        raise DesignFormatError(f"Invalid YAML in {source}: {exc}") from exc
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise DesignFormatError(
            f"YAML in {source} must contain a mapping at the top level"
        )
    if not all(isinstance(key, str) for key in value):
        raise DesignFormatError(f"YAML in {source} must use string top-level keys")
    return value


def _parse_sections(markdown: str) -> list[DesignSection]:
    matches = list(_HEADING.finditer(markdown))
    sections: list[DesignSection] = []
    seen: set[str] = set()
    for index, match in enumerate(matches):
        heading = match.group(2).strip()
        canonical = _CANONICAL_SECTIONS.get(heading.casefold())
        if canonical:
            key = canonical.casefold()
            if key in seen:
                raise DesignFormatError(f"Duplicate DESIGN.md section: {canonical}")
            seen.add(key)
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        sections.append(
            DesignSection(
                heading=heading,
                canonical_name=canonical,
                level=len(match.group(1)),
                body=markdown[start:end].strip(),
                start_line=markdown.count("\n", 0, match.start()) + 1,
            )
        )
    return sections


def parse_design_md(content: str, *, source_path: str | None = None) -> DesignDocument:
    """Parse Stitch-compatible DESIGN.md with UDR extensions.

    Front matter and YAML code fences are merged. Defining the same top-level
    token group in more than one block is rejected, matching the open format's
    duplicate-category rule. The Markdown is preserved verbatim.
    """
    remaining = content
    token_tree: dict[str, Any] = {}
    match = _FRONT_MATTER.match(content)
    if match:
        token_tree.update(_load_yaml_mapping(match.group(1), source="front matter"))
        remaining = content[match.end():]

    for index, fence in enumerate(_YAML_FENCE.finditer(remaining), start=1):
        block = _load_yaml_mapping(fence.group(1), source=f"YAML block {index}")
        duplicates = set(token_tree).intersection(block)
        if duplicates:
            names = ", ".join(sorted(duplicates))
            raise DesignFormatError(
                "Top-level YAML keys are defined more than once: " + names
            )
        token_tree.update(block)

    if "name" not in token_tree:
        raise DesignFormatError(
            "DESIGN.md must define a non-empty 'name' token in YAML"
        )
    try:
        design_system = DesignSystem.model_validate(token_tree)
    except Exception as exc:
        raise DesignFormatError(f"Design token validation failed: {exc}") from exc

    return DesignDocument(
        design_system=design_system,
        markdown=content,
        sections=_parse_sections(remaining),
        source_path=source_path,
    )


def load_design_md(path: str | Path) -> DesignDocument:
    file_path = Path(path)
    return parse_design_md(
        file_path.read_text(encoding="utf-8"), source_path=str(file_path)
    )
