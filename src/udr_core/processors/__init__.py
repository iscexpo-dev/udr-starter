# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Document processors: post-parse transformations.

Processors implement the ``ProcessorPlugin`` protocol — they take a
``Document`` and return a new ``Document`` (inputs are never mutated),
appending a ``TransformationRecord`` describing the operation. OCR is
the first built-in processor; engines are pluggable and optional.
"""

from udr_core.processors.ocr import OcrProcessor
from udr_core.processors.registry import ProcessorRegistry

__all__ = ["OcrProcessor", "ProcessorRegistry"]
