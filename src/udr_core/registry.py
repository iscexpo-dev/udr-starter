# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from udr_core.models.elements import ExtensionItem

ModelT = TypeVar("ModelT", bound=BaseModel)


class UDRRegistry:
    """Runtime registry for plugin-defined payload schemas.

    This registry does not mutate the core DocumentItem discriminated union.
    Extension payloads are validated by their registered Pydantic model.
    """

    def __init__(self) -> None:
        self._extension_models: dict[tuple[str, str], type[BaseModel]] = {}

    def register_extension_model(
        self,
        *,
        plugin: str,
        name: str,
        model: type[ModelT],
        replace: bool = False,
    ) -> None:
        key = (plugin, name)
        if key in self._extension_models and not replace:
            raise ValueError(f"Extension schema already registered: {plugin}:{name}")
        self._extension_models[key] = model

    def validate_extension(self, item: ExtensionItem) -> BaseModel:
        key = (item.plugin, item.name)
        try:
            model = self._extension_models[key]
        except KeyError as exc:
            raise KeyError(
                f"No schema registered for extension {key[0]}:{key[1]}"
            ) from exc
        return model.model_validate(item.data)

    def registered_extensions(self) -> tuple[tuple[str, str], ...]:
        return tuple(sorted(self._extension_models))
