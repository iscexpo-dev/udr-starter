# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Theme package loading and inheritance resolution."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from udr_core.design.models import DesignDocument, DesignSystem, ThemeManifest
from udr_core.design.parser import DesignFormatError, load_design_md
from udr_core.design.tokens import merge_design_systems
from udr_core.theme.errors import (
    ThemeError,
    ThemeFormatError,
    ThemeInheritanceError,
    ThemeNotFoundError,
)


@dataclass(frozen=True)
class ThemePackage:
    """A single theme directory: manifest, design systems, template paths."""

    manifest: ThemeManifest
    root: Path
    design_documents: Mapping[str, DesignDocument] = field(default_factory=dict)
    template_paths: Mapping[str, Path] = field(default_factory=dict)


@dataclass(frozen=True)
class ResolvedTheme:
    """A theme merged with its ancestors, child-first in ``chain``.

    ``manifest`` is the effective merged manifest (child values win).
    ``template_paths`` maps template keys to absolute files contributed by
    the deepest theme in the chain that declares them.
    """

    chain: tuple[ThemePackage, ...]
    manifest: ThemeManifest
    template_paths: Mapping[str, Path] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.manifest.name

    def design_system(self, variant: str | None = None) -> tuple[DesignSystem, str]:
        """Resolve a design-system variant across the inheritance chain.

        Resolution happens in two passes, root ancestor to leaf:

        1. Every level contributes its own default variant (or first
        declared key) as a base layer, except levels whose default is the
        requested key.
        2. Every level that defines the requested key contributes that
        variant on top.

        This lets a sparse variant (for example a child theme's dark
        override) inherit all ancestor tokens while still winning
        conflicts. Returns ``(design_system, variant_key)``.
        """
        merged_manifest = self.manifest
        if variant is not None and variant not in merged_manifest.design_systems:
            raise ThemeError(
                f"Unknown design system {variant!r} for theme {self.name!r}; "
                f"available: {sorted(merged_manifest.design_systems)}"
            )
        key = (
            variant
            or merged_manifest.default_design_system
            or next(iter(sorted(merged_manifest.design_systems)), None)
        )
        if key is None:
            raise ThemeError(f"Theme {self.name!r} declares no design systems")

        system: DesignSystem | None = None

        def merge(document: DesignDocument) -> None:
            nonlocal system
            system = (
                document.design_system
                if system is None
                else merge_design_systems(system, document.design_system)
            )

        for package in reversed(self.chain):  # root ancestor first
            level_key = self._level_default(package)
            if level_key is not None and level_key != key:
                document = package.design_documents.get(level_key)
                if document is not None:
                    merge(document)
        for package in reversed(self.chain):
            if key in package.manifest.design_systems:
                document = package.design_documents.get(key)
                if document is not None:
                    merge(document)
        if system is None:
            raise ThemeError(f"No design-system document found for variant {key!r}")
        return system, key

    @staticmethod
    def _level_default(package: ThemePackage) -> str | None:
        refs = package.manifest.design_systems
        if package.manifest.default_design_system in refs:
            return package.manifest.default_design_system
        return next(iter(sorted(refs)), None)

    def variant_modes(self) -> dict[str, str | None]:
        """Map effective variant keys to their declared modes (light/dark/...)."""
        modes: dict[str, str | None] = {}
        for key, ref in self.manifest.design_systems.items():
            modes[key] = ref.mode
        return modes


def _deep_merge(parent: Any, child: Any) -> Any:
    if isinstance(parent, Mapping) and isinstance(child, Mapping):
        result = dict(parent)
        for key, value in child.items():
            result[key] = _deep_merge(result[key], value) if key in result else value
        return result
    return child


class ThemeResolver:
    """Locates and loads theme packages from a set of search directories.

    A theme reference may be a directory path containing ``theme.json`` or
    a theme name looked up as ``<search_path>/<name>``.
    """

    def __init__(self, search_paths: list[str | Path] | None = None) -> None:
        self._search_paths = [Path(path) for path in search_paths or []]

    @classmethod
    def default(cls) -> ThemeResolver:
        return cls([Path.cwd() / "themes", Path("themes")])

    @property
    def search_paths(self) -> tuple[Path, ...]:
        return tuple(self._search_paths)

    def find_theme_dir(self, name_or_path: str | Path) -> Path:
        candidate = Path(name_or_path)
        if (candidate / "theme.json").is_file():
            return candidate.resolve()
        for base in self._search_paths:
            nested = base / str(name_or_path)
            if (nested / "theme.json").is_file():
                return nested.resolve()
        # Fall back to matching the manifest's declared name so directory
        # names need not equal theme names (for example themes/default).
        wanted = str(name_or_path)
        for base in self._search_paths:
            if not base.is_dir():
                continue
            for child in sorted(base.iterdir()):
                manifest_path = child / "theme.json"
                if not manifest_path.is_file():
                    continue
                try:
                    data = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(data, dict) and data.get("name") == wanted:
                    return child.resolve()
        searched = ", ".join(str(path) for path in self._search_paths) or "none"
        raise ThemeNotFoundError(
            f"Theme {name_or_path!r} not found; searched: {searched}"
        )

    def load(self, name_or_path: str | Path) -> ThemePackage:
        root = self.find_theme_dir(name_or_path)
        manifest_path = root / "theme.json"
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ThemeFormatError(f"Invalid JSON in {manifest_path}: {exc}") from exc
        if isinstance(raw, dict):
            raw.pop("$schema", None)  # JSON Schema hint, not manifest data.
        try:
            manifest = ThemeManifest.model_validate(raw)
        except Exception as exc:
            raise ThemeFormatError(
                f"Invalid theme manifest {manifest_path}: {exc}"
            ) from exc

        design_documents: dict[str, DesignDocument] = {}
        for key, ref in manifest.design_systems.items():
            path = self._resolve_within(root, ref.path, kind="design system")
            try:
                design_documents[key] = load_design_md(path)
            except DesignFormatError as exc:
                raise ThemeFormatError(
                    f"Invalid design system {key!r} in theme {manifest.name!r}: {exc}"
                ) from exc

        template_paths: dict[str, Path] = {}
        for key, rel in manifest.templates.items():
            path = self._resolve_within(root, rel, kind="template")
            if not path.is_file():
                raise ThemeFormatError(
                    f"Template {key!r} in theme {manifest.name!r} not found: {path}"
                )
            template_paths[key] = path

        return ThemePackage(
            manifest=manifest,
            root=root,
            design_documents=design_documents,
            template_paths=template_paths,
        )

    def resolve(self, name_or_path: str | Path) -> ResolvedTheme:
        """Load a theme and merge it with its ancestors (child wins)."""
        chain: list[ThemePackage] = []
        seen: set[Path] = set()
        package = self.load(name_or_path)
        while True:
            if package.root in seen:
                names = [p.manifest.name for p in chain] + [package.manifest.name]
                raise ThemeInheritanceError(
                    "Theme inheritance cycle detected: " + " -> ".join(names)
                )
            seen.add(package.root)
            chain.append(package)
            parent = package.manifest.parent
            if parent is None:
                break
            package = self.load(parent)

        ancestors_first = list(reversed(chain))
        merged_raw: dict[str, Any] = {}
        for pkg in ancestors_first:
            merged_raw = _deep_merge(
                merged_raw,
                pkg.manifest.model_dump(mode="python", exclude_none=True),
            )
        merged_raw["parent"] = None
        manifest = ThemeManifest.model_validate(merged_raw)

        template_paths: dict[str, Path] = {}
        for pkg in ancestors_first:
            template_paths.update(pkg.template_paths)

        return ResolvedTheme(
            chain=tuple(chain),
            manifest=manifest,
            template_paths=template_paths,
        )

    @staticmethod
    def _resolve_within(root: Path, relative: str, *, kind: str) -> Path:
        path = (root / relative).resolve()
        if root != path and root not in path.parents:
            raise ThemeFormatError(
                f"Theme {kind} path escapes the theme root: {relative!r}"
            )
        return path
