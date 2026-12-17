# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Migration primitives: versions, steps, and errors (M8)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from udr_core.models.document import SCHEMA_VERSION

CURRENT_SCHEMA_VERSION = SCHEMA_VERSION
"""Schema version emitted by this release of udr-core."""


class MigrationError(Exception):
    """Structured migration failure."""

    def __init__(self, code: str, message: str, *, step: str | None = None):
        self.code = code
        self.message = message
        self.step = step
        super().__init__(message)


def parse_version(version: str) -> tuple[int, ...]:
    """Parse ``major[.minor[.patch]]`` into a comparable tuple."""
    parts = version.strip().split(".")
    if not parts or not all(p.isdigit() for p in parts):
        raise MigrationError(
            "invalid-version",
            f"Not a valid schema version: {version!r}",
        )
    return tuple(int(p) for p in parts)


def format_version(parts: tuple[int, ...]) -> str:
    return ".".join(str(p) for p in parts)


@dataclass(frozen=True)
class Migration:
    """One schema upgrade step operating on a raw payload dict.

    ``migrate`` receives the document payload (a ``dict`` produced by
    ``Document.model_dump(mode="json")`` or equivalent) and must return
    a new dict. The registry stamps ``schema_version`` authoritatively
    after each step, so migrations do not need to set it themselves —
    though they may.
    """

    name: str
    from_version: str
    to_version: str
    migrate: Callable[[dict[str, Any]], dict[str, Any]]

    def __post_init__(self) -> None:
        # Validate eagerly so misconfigured steps fail at registration.
        parse_version(self.from_version)
        parse_version(self.to_version)
        if parse_version(self.from_version) >= parse_version(self.to_version):
            raise MigrationError(
                "invalid-version",
                f"Migration {self.name!r} does not advance the version "
                f"({self.from_version} -> {self.to_version})",
            )
