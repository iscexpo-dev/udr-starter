# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Schema migration tooling (M8).

Ordered, versioned upgrade steps for UDR document payloads. See
``docs/ISSUES_M8_MIGRATIONS.md``.
"""

from udr_core.migrations.base import (
    CURRENT_SCHEMA_VERSION,
    Migration,
    MigrationError,
    format_version,
    parse_version,
)
from udr_core.migrations.registry import MigrationRegistry

__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "Migration",
    "MigrationError",
    "MigrationRegistry",
    "format_version",
    "parse_version",
]
