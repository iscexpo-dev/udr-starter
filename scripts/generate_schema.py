import json
from pathlib import Path

from udr_core.design.models import DesignSystem
from udr_core.schema import write_document_json_schema

ROOT = Path(__file__).resolve().parents[1]
write_document_json_schema(ROOT / "schemas" / "udr-0.1.schema.json")
design_schema = DesignSystem.model_json_schema()
(ROOT / "schemas" / "design-system-0.1.schema.json").write_text(
    json.dumps(design_schema, indent=2) + "\n", encoding="utf-8"
)
print("Wrote schemas/udr-0.1.schema.json")
print("Wrote schemas/design-system-0.1.schema.json")
