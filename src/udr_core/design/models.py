# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

from typing import Any

from pydantic import ConfigDict, Field, model_validator

from udr_core.models.base import UDRModel


class OmittedDesignSection(UDRModel):
    section: str = Field(min_length=1)
    reason: str | None = None


class DesignSystem(UDRModel):
    """Portable design-system tokens plus optional custom token namespaces.

    The model intentionally accepts unknown top-level token groups. The
    DESIGN.md format is an extensible interchange format, not a closed UI kit.
    Document content remains independent from this presentation contract.
    """

    model_config = ConfigDict(
        extra="allow",
        validate_assignment=True,
        validate_default=True,
        populate_by_name=True,
    )

    name: str = Field(min_length=1)
    version: str = "alpha"
    description: str | None = None
    omitted: list[str | OmittedDesignSection] = Field(default_factory=list)

    colors: dict[str, Any] = Field(default_factory=dict)
    typography: dict[str, Any] = Field(default_factory=dict)
    rounded: dict[str, Any] = Field(default_factory=dict)
    spacing: dict[str, Any] = Field(default_factory=dict)
    motion: dict[str, Any] = Field(default_factory=dict)
    components: dict[str, dict[str, Any]] = Field(default_factory=dict)

    # UDR extensions to the Stitch-compatible base vocabulary.
    layout: dict[str, Any] = Field(default_factory=dict)
    breakpoints: dict[str, Any] = Field(default_factory=dict)
    elevation: dict[str, Any] = Field(default_factory=dict)
    shapes: dict[str, Any] = Field(default_factory=dict)
    accessibility: dict[str, Any] = Field(default_factory=dict)
    assets: dict[str, Any] = Field(default_factory=dict)
    patterns: dict[str, Any] = Field(default_factory=dict)

    def token_tree(self) -> dict[str, Any]:
        """Return the complete token tree, including custom top-level groups."""
        return self.model_dump(mode="python", exclude_none=True)


class DesignSection(UDRModel):
    heading: str
    canonical_name: str | None = None
    level: int = Field(default=2, ge=1, le=6)
    body: str = ""
    start_line: int = Field(default=1, ge=1)


class DesignDocument(UDRModel):
    """Parsed DESIGN.md: structured tokens plus preserved Markdown rationale."""

    design_system: DesignSystem
    markdown: str
    sections: list[DesignSection] = Field(default_factory=list)
    source_path: str | None = None


class DesignFinding(UDRModel):
    rule: str
    severity: str = Field(pattern=r"^(error|warning|info)$")
    message: str
    token_path: str | None = None
    line: int | None = Field(default=None, ge=1)


class DesignLintReport(UDRModel):
    findings: list[DesignFinding] = Field(default_factory=list)

    @property
    def errors(self) -> list[DesignFinding]:
        return [finding for finding in self.findings if finding.severity == "error"]

    @property
    def warnings(self) -> list[DesignFinding]:
        return [finding for finding in self.findings if finding.severity == "warning"]

    @property
    def info(self) -> list[DesignFinding]:
        return [finding for finding in self.findings if finding.severity == "info"]

    @property
    def ok(self) -> bool:
        return not self.errors


class ThemeDesignReference(UDRModel):
    """Theme-level design-system binding; never embedded in Document."""

    name: str = Field(min_length=1)
    path: str = Field(min_length=1)
    description: str | None = None
    mode: str | None = None


class ThemeManifest(UDRModel):
    name: str = Field(min_length=1)
    version: str = "0.1.0"
    theme_api_version: str = "0.1"
    description: str | None = None
    parent: str | None = None
    templates: dict[str, str] = Field(default_factory=dict)
    default_design_system: str | None = None
    design_systems: dict[str, ThemeDesignReference] = Field(default_factory=dict)
    tokens: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_default_design_system(self) -> ThemeManifest:
        unknown = self.default_design_system not in self.design_systems
        if self.default_design_system is not None and unknown:
            raise ValueError(
                "default_design_system must reference a key in design_systems"
            )
        return self
