# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations


class ThemeError(Exception):
    """Base class for theme loading, resolution, and rendering failures."""


class ThemeNotFoundError(ThemeError):
    """Raised when a theme cannot be located in the configured search paths."""


class ThemeFormatError(ThemeError):
    """Raised when a theme package is structurally invalid."""


class ThemeInheritanceError(ThemeError):
    """Raised when theme inheritance is cyclic or unresolvable."""


class TemplateError(ThemeError):
    """Raised for template syntax or evaluation failures."""

    def __init__(
        self,
        message: str,
        *,
        template: str | None = None,
        line: int | None = None,
    ) -> None:
        self.template = template
        self.line = line
        location = ""
        if template is not None:
            location = f" in template {template!r}"
            if line is not None:
                location += f" at line {line}"
        super().__init__(f"{message}{location}")


class RenderError(ThemeError):
    """Raised when a document cannot be rendered by a resolved theme."""
