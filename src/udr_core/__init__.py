"""Unified Document Representation core package."""

from udr_core.models import (
    Asset,
    BoundingBox,
    Document,
    DocumentItem,
    ExtensionItem,
    GroupItem,
    LayoutReference,
    Page,
    PictureItem,
    ProvenanceRecord,
    SectionItem,
    Source,
    TableCell,
    TableItem,
    TableRow,
    TextItem,
    TextRange,
    TransformationRecord,
)
from udr_core.plugins import (
    ExporterPlugin,
    ParserPlugin,
    PluginManifest,
    ProcessorPlugin,
    UDRPlugin,
    discover_plugin_entry_points,
)
from udr_core.registry import UDRRegistry

__version__ = "0.1.0"

__all__ = [
    "Asset",
    "BoundingBox",
    "Document",
    "DocumentItem",
    "ExporterPlugin",
    "ExtensionItem",
    "GroupItem",
    "LayoutReference",
    "Page",
    "ParserPlugin",
    "PictureItem",
    "PluginManifest",
    "ProcessorPlugin",
    "ProvenanceRecord",
    "SectionItem",
    "Source",
    "TableCell",
    "TableItem",
    "TableRow",
    "TextItem",
    "TextRange",
    "TransformationRecord",
    "UDRPlugin",
    "UDRRegistry",
    "discover_plugin_entry_points",
]
