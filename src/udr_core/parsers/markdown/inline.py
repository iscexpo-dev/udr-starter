# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Inline token conversion: markdown-it inline children -> TextRuns."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from markdown_it.token import Token

from udr_core.models.inline import TextRun

_CHECKBOX_RE = re.compile(r"task-list-item-checkbox")


@dataclass
class _Style:
    bold: int = 0
    italic: int = 0
    strike: int = 0
    link: tuple[str, str | None] | None = None


@dataclass
class _Builder:
    """Accumulates runs, coalescing adjacent text with identical style."""

    style: _Style = field(default_factory=_Style)
    text: str = ""
    runs: list[TextRun] = field(default_factory=list)

    def flush(self) -> None:
        if not self.text:
            return
        style = self.style
        self.runs.append(
            TextRun(
                text=self.text,
                bold=style.bold > 0,
                italic=style.italic > 0,
                strike=style.strike > 0,
                link=style.link[0] if style.link else None,
                link_title=style.link[1] if style.link else None,
            )
        )
        self.text = ""

    def emit(self, run: TextRun) -> None:
        self.flush()
        self.runs.append(run)

    def append(self, text: str) -> None:
        self.text += text


def is_task_checkbox(token: Token) -> bool:
    """True for the ``html_inline`` checkbox emitted by the tasklists plugin."""
    return token.type == "html_inline" and bool(
        _CHECKBOX_RE.search(token.content)
    )


def strip_task_checkbox(children: list[Token]) -> list[Token]:
    """Remove leading task-list checkbox tokens from inline children."""
    out = list(children)
    while out and out[0].type == "html_inline" and is_task_checkbox(out[0]):
        out.pop(0)
    # The plugin may also emit a following space inside the same token.
    if out and out[0].type == "text":
        out[0] = _clone_text(out[0], out[0].content.lstrip(" "))
    return out


def _clone_text(token: Token, content: str) -> Token:
    clone = Token(token.type, token.tag, token.nesting)
    clone.content = content
    clone.attrs = dict(token.attrs) if token.attrs else {}
    clone.map = token.map
    clone.markup = token.markup
    clone.info = token.info
    clone.meta = token.meta
    clone.block = token.block
    clone.hidden = token.hidden
    clone.children = token.children
    return clone


def inline_content(
    children: list[Token] | None,
) -> tuple[str, list[TextRun] | None]:
    """Convert inline tokens to ``(plain_text, runs)``.

    ``runs`` is ``None`` when no inline formatting is present, keeping
    plain paragraphs compact. ``plain_text`` always equals the
    concatenation of run texts.
    """
    builder = _Builder()
    _walk(children or [], builder)
    builder.flush()
    plain = "".join(run.text for run in builder.runs)
    if all(
        not run.bold
        and not run.italic
        and not run.code
        and not run.strike
        and run.link is None
        and run.footnote is None
        and run.image is None
        for run in builder.runs
    ):
        return plain, None
    return plain, builder.runs


def _walk(tokens: list[Token], builder: _Builder) -> None:
    for token in tokens:
        kind = token.type
        if kind == "text":
            builder.append(token.content)
        elif kind in ("softbreak", "hardbreak"):
            builder.append("\n")
        elif kind == "code_inline":
            builder.emit(
                TextRun(
                    text=token.content,
                    code=True,
                    **_style_kwargs(builder),
                    **_link_kwargs(builder),
                )
            )
        elif kind == "image":
            builder.emit(
                TextRun(
                    text=token.content or _attr(token, "alt") or "",
                    image=_attr(token, "src") or "",
                    image_alt=token.content or None,
                    **_style_kwargs(builder),
                    **_link_kwargs(builder),
                )
            )
        elif kind == "html_inline":
            # Raw inline HTML is never markup; keep it as literal text.
            builder.append(token.content)
        elif kind == "footnote_ref":
            label = _footnote_label(token)
            builder.emit(
                TextRun(
                    text="",
                    footnote=label,
                    **_style_kwargs(builder),
                    **_link_kwargs(builder),
                )
            )
        elif kind == "footnote_anchor":
            continue
        elif kind == "link_open":
            builder.flush()
            builder.style.link = (_attr(token, "href") or "", _attr(token, "title"))
        elif kind == "link_close":
            builder.flush()
            builder.style.link = None
        elif kind == "strong_open":
            builder.flush()
            builder.style.bold += 1
        elif kind == "strong_close":
            builder.flush()
            builder.style.bold = max(0, builder.style.bold - 1)
        elif kind == "em_open":
            builder.flush()
            builder.style.italic += 1
        elif kind == "em_close":
            builder.flush()
            builder.style.italic = max(0, builder.style.italic - 1)
        elif kind in ("s_open", "s_close"):
            builder.flush()
            builder.style.strike += 1 if kind == "s_open" else -1
            builder.style.strike = max(0, builder.style.strike)
        elif token.children:
            # Unknown container: recurse to preserve inner text.
            _walk(token.children, builder)
        # Remaining leaf tokens (entities already decoded upstream) ignored.


def _style_kwargs(builder: _Builder) -> dict[str, Any]:
    style = builder.style
    return {
        "bold": style.bold > 0,
        "italic": style.italic > 0,
        "strike": style.strike > 0,
    }


def _link_kwargs(builder: _Builder) -> dict[str, Any]:
    link = builder.style.link
    if link is None:
        return {}
    href, title = link
    kwargs: dict[str, Any] = {"link": href}
    if title:
        kwargs["link_title"] = title
    return kwargs


def _attr(token: Token, name: str) -> str | None:
    for key, value in token.attrs.items():
        if key == name:
            return str(value)
    return None


def _footnote_label(token: Token) -> str:
    meta = getattr(token, "meta", None) or {}
    label = meta.get("label")
    return str(label) if label is not None else ""
