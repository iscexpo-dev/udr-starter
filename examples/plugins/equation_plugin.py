"""Illustrative plugin payload schema; this is not auto-loaded by udr-core."""

from pydantic import BaseModel, ConfigDict

from udr_core import PluginManifest, UDRRegistry


class EquationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latex: str
    display: bool = True
    label: str | None = None


class EquationPlugin:
    manifest = PluginManifest(
        name="org.example.equations",
        version="1.0.0",
        api_version="0.1",
        capabilities=["element_schema"],
        description="Adds a typed equation payload.",
    )

    def register(self, registry: UDRRegistry) -> None:
        registry.register_extension_model(
            plugin="org.example.equations",
            name="equation",
            model=EquationPayload,
        )
