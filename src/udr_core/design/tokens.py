# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from udr_core.design.models import DesignSystem

_TOKEN_REF = re.compile(r"^\{([a-zA-Z0-9_.-]+)\}$")


class TokenResolutionError(ValueError):
    """Raised for missing token references or reference cycles."""


def _lookup(tree: Mapping[str, Any], path: str) -> Any:
    current: Any = tree
    for segment in path.split("."):
        if not isinstance(current, Mapping) or segment not in current:
            raise TokenResolutionError(f"Unresolved design token reference: {{{path}}}")
        current = current[segment]
    if isinstance(current, Mapping):
        return dict(current)
    return current


def resolve_value(
    value: Any,
    tree: Mapping[str, Any],
    stack: tuple[str, ...] = (),
) -> Any:
    """Resolve `{group.token}` aliases recursively with cycle detection."""
    if isinstance(value, str):
        match = _TOKEN_REF.fullmatch(value.strip())
        if not match:
            return value
        path = match.group(1)
        if path in stack:
            chain = " -> ".join((*stack, path))
            raise TokenResolutionError(f"Design token reference cycle: {chain}")
        referenced = _lookup(tree, path)
        return resolve_value(referenced, tree, (*stack, path))
    if isinstance(value, list):
        return [resolve_value(item, tree, stack) for item in value]
    if isinstance(value, Mapping):
        return {key: resolve_value(item, tree, stack) for key, item in value.items()}
    return value


def resolve_token(system: DesignSystem, path: str) -> Any:
    tree = system.token_tree()
    return resolve_value(_lookup(tree, path), tree, (path,))


def iter_token_references(
    value: Any, prefix: str = ""
) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        match = _TOKEN_REF.fullmatch(value.strip())
        if match:
            yield prefix, match.group(1)
    elif isinstance(value, Mapping):
        for key, child in value.items():
            child_path = f"{prefix}.{key}" if prefix else str(key)
            yield from iter_token_references(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from iter_token_references(child, f"{prefix}[{index}]")


def _deep_merge(parent: Any, child: Any) -> Any:
    if isinstance(parent, Mapping) and isinstance(child, Mapping):
        result = dict(parent)
        for key, value in child.items():
            result[key] = _deep_merge(result[key], value) if key in result else value
        return result
    return child


def merge_design_systems(parent: DesignSystem, child: DesignSystem) -> DesignSystem:
    """Merge a child system over a parent; nested maps merge recursively."""
    merged = _deep_merge(parent.token_tree(), child.token_tree())
    merged["name"] = child.name
    merged["version"] = child.version
    if child.description is not None:
        merged["description"] = child.description
    return DesignSystem.model_validate(merged)


def flatten_tokens(tree: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for key, value in tree.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, Mapping):
            flattened.update(flatten_tokens(value, path))
        else:
            flattened[path] = value
    return flattened
