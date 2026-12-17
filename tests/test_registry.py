# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
import pytest
from pydantic import BaseModel, ConfigDict

from udr_core import ExtensionItem, UDRRegistry


class EquationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    latex: str
    display: bool = True


def test_registry_validates_plugin_payload() -> None:
    registry = UDRRegistry()
    registry.register_extension_model(
        plugin="org.example.math",
        name="equation",
        model=EquationPayload,
    )
    item = ExtensionItem(
        plugin="org.example.math",
        name="equation",
        version="1.0.0",
        data={"latex": "E = mc^2"},
    )

    parsed = registry.validate_extension(item)
    assert isinstance(parsed, EquationPayload)
    assert parsed.display is True


def test_duplicate_extension_registration_fails() -> None:
    registry = UDRRegistry()
    registry.register_extension_model(
        plugin="org.example.math", name="equation", model=EquationPayload
    )
    with pytest.raises(ValueError, match="already registered"):
        registry.register_extension_model(
            plugin="org.example.math", name="equation", model=EquationPayload
        )
