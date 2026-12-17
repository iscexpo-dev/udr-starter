from pathlib import Path

from udr_core.schema import write_document_json_schema

ROOT = Path(__file__).resolve().parents[1]
write_document_json_schema(ROOT / "schemas" / "udr-0.1.schema.json")
print("Wrote schemas/udr-0.1.schema.json")
