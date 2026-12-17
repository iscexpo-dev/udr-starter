# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Ordered migration registry and payload/document migration (M8)."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from udr_core.migrations.base import (
    CURRENT_SCHEMA_VERSION,
    Migration,
    MigrationError,
    parse_version,
)
from udr_core.models.document import Document


class MigrationRegistry:
    """Ordered set of ``Migration`` steps between schema versions."""

    def __init__(self, migrations: tuple[Migration, ...] = ()) -> None:
        self._migrations: dict[tuple[str, str], Migration] = {}
        for migration in migrations:
            self.register(migration)

    @classmethod
    def builtin(cls) -> MigrationRegistry:
        """Registry with UDR's built-in migrations (currently none —
        the schema is at ``CURRENT_SCHEMA_VERSION``)."""
        return cls(())

    def register(self, migration: Migration, *, replace: bool = False) -> None:
        key = (migration.from_version, migration.to_version)
        if key in self._migrations and not replace:
            raise ValueError(
                f"Migration already registered: "
                f"{migration.from_version} -> {migration.to_version}"
            )
        self._migrations[key] = migration

    def migrations(self) -> tuple[Migration, ...]:
        return tuple(
            sorted(
                self._migrations.values(),
                key=lambda m: (
                    parse_version(m.from_version),
                    parse_version(m.to_version),
                    m.name,
                ),
            )
        )

    def versions(self) -> tuple[str, ...]:
        """All versions reachable by some migration, sorted."""
        seen = {CURRENT_SCHEMA_VERSION}
        for m in self._migrations.values():
            seen.add(m.from_version)
            seen.add(m.to_version)
        return tuple(
            sorted(seen, key=lambda v: (len(parse_version(v)),
                                        parse_version(v)))
        )

    def plan(
        self, from_version: str, to_version: str
    ) -> tuple[Migration, ...]:
        """Return the migration chain ``from_version`` → ``to_version``.

        Raises ``MigrationError`` when no path exists or the target is
        older than the source (downgrades are unsupported).
        """
        start, end = parse_version(from_version), parse_version(to_version)
        if end < start:
            raise MigrationError(
                "no-migration-path",
                f"Cannot migrate {from_version} -> {to_version}: "
                "downgrades are not supported",
            )
        if start == end:
            return ()
        steps: list[Migration] = []
        current = from_version
        seen = {current}
        while current != to_version:
            nxt = self._migrations.get((current, to_version))
            if nxt is None:
                # Find the lowest-version successor of ``current``.
                candidates = [
                    m for (frm, _), m in self._migrations.items()
                    if frm == current
                ]
                if not candidates:
                    raise MigrationError(
                        "no-migration-path",
                        f"No migration registered from schema version "
                        f"{current!r} (target {to_version!r})",
                    )
                nxt = min(
                    candidates,
                    key=lambda m: (
                        parse_version(m.to_version), m.name,
                    ),
                )
            if nxt.to_version in seen and nxt.to_version != to_version:
                raise MigrationError(
                    "no-migration-path",
                    f"Migration cycle detected at {nxt.to_version!r}",
                )
            seen.add(nxt.to_version)
            steps.append(nxt)
            current = nxt.to_version
            if len(steps) > len(self._migrations) + 1:
                raise MigrationError(
                    "no-migration-path", "Migration chain did not converge"
                )
        return tuple(steps)

    def migrate_payload(
        self,
        payload: Mapping[str, Any],
        *,
        target: str | None = None,
    ) -> dict[str, Any]:
        """Migrate a raw document payload dict to ``target``.

        ``target`` defaults to ``CURRENT_SCHEMA_VERSION``. Returns a
        new dict; the input is not mutated. The final
        ``schema_version`` is stamped by the registry after the last
        step.
        """
        if not isinstance(payload, Mapping):
            raise MigrationError(
                "invalid-payload", "Document payload must be a mapping"
            )
        version = payload.get("schema_version")
        if not isinstance(version, str) or not version:
            raise MigrationError(
                "invalid-payload",
                "Document payload lacks a string 'schema_version'",
            )
        try:
            parse_version(version)
        except MigrationError:
            raise
        goal = target or CURRENT_SCHEMA_VERSION
        steps = self.plan(version, goal)
        if not steps:
            if version != goal:
                raise MigrationError(
                    "no-migration-path",
                    f"No migrations needed but versions differ: "
                    f"{version} vs {goal}",
                )
            return dict(payload)
        current = copy.deepcopy(dict(payload))
        for step in steps:
            try:
                result = step.migrate(current)
            except MigrationError:
                raise
            except Exception as exc:
                raise MigrationError(
                    "migration-failed",
                    f"Migration {step.name!r} "
                    f"({step.from_version} -> {step.to_version}) failed: "
                    f"{type(exc).__name__}: {exc}",
                    step=step.name,
                ) from exc
            if not isinstance(result, dict):
                raise MigrationError(
                    "migration-failed",
                    f"Migration {step.name!r} returned "
                    f"{type(result).__name__}, expected dict",
                    step=step.name,
                )
            result["schema_version"] = step.to_version
            current = result
        return current

    def migrate_document(
        self,
        document: Document | Mapping[str, Any],
        *,
        target: str | None = None,
    ) -> Document:
        """Migrate to ``target`` and return a validated ``Document``."""
        if isinstance(document, Document):
            payload: Mapping[str, Any] = document.model_dump(mode="json")
        else:
            payload = document
        migrated = self.migrate_payload(payload, target=target)
        try:
            return Document.model_validate(migrated)
        except ValidationError as exc:
            raise MigrationError(
                "invalid-payload",
                f"Migrated payload failed Document validation: {exc}",
            ) from exc
