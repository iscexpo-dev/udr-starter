# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""List numbering resolution for the DOCX parser.

``w:numPr`` on a paragraph references a ``w:num`` in
``word/numbering.xml``, which points at an ``w:abstractNum`` whose
``w:lvl`` entries carry ``numFmt`` (bullet/decimal/…), ``lvlText``
marker templates, and ``start`` values. This module resolves that chain
once per document and tracks per-list counters so markers like
``%1.%2`` can be rendered into ``list_marker`` metadata.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from docx.oxml.ns import qn

from udr_core.parsers.docx.ooxml import ILVL, NUM_ID, NUM_PR, PPR

_LEVEL_RE = re.compile(r"%([1-9])")

_UNORDERED_FORMATS = {"bullet", "none"}


@dataclass
class ListLevel:
    ilvl: int
    num_fmt: str
    lvl_text: str | None
    start: int


@dataclass
class _ListCounters:
    """Per-numId marker counters for one open list."""

    levels: dict[int, ListLevel]
    counters: dict[int, int] = field(default_factory=dict)

    def marker(self, ilvl: int) -> str | None:
        """Advance counters for ``ilvl`` and render ``lvlText``."""
        level = self.levels.get(ilvl)
        if level is None:
            if not self.levels:
                return None
            level = self.levels[min(self.levels)]
        self.counters[ilvl] = self.counters.get(ilvl, level.start - 1) + 1
        for deeper in [k for k in self.counters if k > ilvl]:
            del self.counters[deeper]
        if not level.lvl_text:
            return None
        template = level.lvl_text

        def replace(match: re.Match[str]) -> str:
            index = int(match.group(1)) - 1
            lvl = self.levels.get(index)
            if lvl is None:
                return match.group(0)
            return _format_number(self.counters.get(index, lvl.start), lvl.num_fmt)

        return _LEVEL_RE.sub(replace, template)


@dataclass
class Numbering:
    """Resolved view of ``word/numbering.xml``."""

    # numId -> ilvl -> ListLevel
    nums: dict[int, dict[int, ListLevel]] = field(default_factory=dict)
    # numId -> running marker counters (persist for the document).
    counters: dict[int, _ListCounters] = field(default_factory=dict)

    @classmethod
    def from_part(cls, part: Any | None) -> Numbering:
        numbering = cls()
        if part is None:
            return numbering
        element = getattr(part, "element", None)
        if element is None or not hasattr(element, "findall"):
            return numbering
        abstracts: dict[int, Any] = {}
        for abstract in element.findall(qn("w:abstractNum")):
            try:
                abstracts[int(abstract.get(qn("w:abstractNumId"), "-1"))] = abstract
            except ValueError:
                continue
        for num in element.findall(qn("w:num")):
            try:
                num_id = int(num.get(qn("w:numId"), "-1"))
            except ValueError:
                continue
            ref = num.find(qn("w:abstractNumId"))
            if ref is None:
                continue
            try:
                abstract_id = int(ref.get(qn("w:val"), "-1"))
            except ValueError:
                continue
            abstract = abstracts.get(abstract_id)
            if abstract is None:
                continue
            levels: dict[int, ListLevel] = {}
            for lvl in abstract.findall(qn("w:lvl")):
                level_info = _parse_level(lvl)
                if level_info is not None:
                    levels[level_info.ilvl] = level_info
            if levels:
                numbering.nums[num_id] = levels
        return numbering


def _parse_level(lvl: Any) -> ListLevel | None:
    try:
        ilvl = int(lvl.get(qn("w:ilvl"), "0"))
    except ValueError:
        return None
    num_fmt = "decimal"
    fmt_node = lvl.find(qn("w:numFmt"))
    if fmt_node is not None:
        num_fmt = fmt_node.get(qn("w:val")) or "decimal"
    lvl_text = None
    text_node = lvl.find(qn("w:lvlText"))
    if text_node is not None:
        lvl_text = text_node.get(qn("w:val"))
    start = 1
    start_node = lvl.find(qn("w:start"))
    if start_node is not None:
        try:
            start = int(start_node.get(qn("w:val"), "1"))
        except ValueError:
            start = 1
    return ListLevel(ilvl=ilvl, num_fmt=num_fmt, lvl_text=lvl_text, start=start)


def _format_number(value: int, num_fmt: str) -> str:
    if num_fmt in {"lowerLetter", "upperLetter"}:
        letters = ""
        n = max(1, value)
        while n:
            n, rem = divmod(n - 1, 26)
            letters = chr(ord("a") + rem) + letters
        return letters.upper() if num_fmt == "upperLetter" else letters
    if num_fmt in {"lowerRoman", "upperRoman"}:
        return _roman(value).upper() if num_fmt == "upperRoman" else _roman(value)
    return str(value)


def _roman(value: int) -> str:
    numerals = [
        (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"),
        (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
        (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
    ]
    out = []
    remaining = max(1, value)
    for amount, symbol in numerals:
        while remaining >= amount:
            out.append(symbol)
            remaining -= amount
    return "".join(out)


def list_info(
    paragraph: Any, numbering: Numbering
) -> tuple[int, int, _ListCounters] | None:
    """Return ``(numId, ilvl, counters)`` for a list paragraph."""
    p_pr = paragraph.find(PPR)
    if p_pr is None:
        return None
    num_pr = p_pr.find(NUM_PR)
    if num_pr is None:
        return None
    num_id_node = num_pr.find(NUM_ID)
    if num_id_node is None:
        return None
    try:
        num_id = int(num_id_node.get(qn("w:val"), "0"))
    except ValueError:
        return None
    ilvl = 0
    ilvl_node = num_pr.find(ILVL)
    if ilvl_node is not None:
        try:
            ilvl = int(ilvl_node.get(qn("w:val"), "0"))
        except ValueError:
            ilvl = 0
    levels = numbering.nums.get(num_id, {})
    counters = numbering.counters.get(num_id)
    if counters is None:
        counters = _ListCounters(levels=levels)
        numbering.counters[num_id] = counters
    return (num_id, ilvl, counters)


def is_ordered(levels: dict[int, ListLevel], ilvl: int) -> bool:
    level = levels.get(ilvl) or next(iter(levels.values()), None)
    if level is None:
        return True
    return level.num_fmt not in _UNORDERED_FORMATS
