# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import json
from pathlib import Path

from udr_core.models.document import Document

JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"


def document_json_schema() -> dict[str, object]:
    schema = Document.model_json_schema(mode="serialization")
    schema["$schema"] = JSON_SCHEMA_DIALECT
    schema["$id"] = "urn:udr:schema:document:0.1.0"
    schema["title"] = "UDR Document 0.1.0"
    return schema


def write_document_json_schema(path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(document_json_schema(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return destination
