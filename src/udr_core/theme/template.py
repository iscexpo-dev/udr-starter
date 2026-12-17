# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""UDR-native mini template engine.

Syntax::

    {{ expression }}          escaped output
    {% if expr %}...{% elif expr %}...{% else %}...{% endif %}
    {% for x in items %}...{% empty %}...{% endfor %}
    {% include "template-key" %}
    {# comment #}

Expressions are evaluated through a whitelisted Python ``ast`` subset:
literals, names, attribute/subscript access, boolean/comparison/arithmetic
operators, and calls to callables supplied by the render context. Method
calls and arbitrary attribute access are rejected.
"""

from __future__ import annotations

import ast
import html
import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from udr_core.theme.errors import TemplateError

_TOKEN = re.compile(r"(\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\})", re.DOTALL)
_FOR_TAG = re.compile(r"^for\s+(.+?)\s+in\s+(.+)$", re.DOTALL)
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_MAX_DEPTH = 100
_MAX_OUTPUT_CHARS = 4 * 1024 * 1024  # 4 MiB rendered-output guard


class SafeHTML(str):
    """Marker for renderer-produced markup that must not be escaped."""


class _Undefined:
    """Forgiving undefined value: falsy, empty, and propagates through access."""

    __slots__ = ()

    def __bool__(self) -> bool:
        return False

    def __str__(self) -> str:
        return ""

    def __repr__(self) -> str:
        return "Undefined"

    def __iter__(self) -> Iterator[Any]:
        return iter(())

    def __len__(self) -> int:
        return 0

    def __getitem__(self, key: Any) -> _Undefined:
        return UNDEFINED

    def __getattr__(self, name: str) -> _Undefined:
        if name.startswith("__"):
            raise AttributeError(name)
        return UNDEFINED

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, _Undefined)

    def __ne__(self, other: Any) -> bool:
        return not isinstance(other, _Undefined)

    def __hash__(self) -> int:
        return hash("__udr_undefined__")


UNDEFINED = _Undefined()

_BinOp: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: lambda a, b: a**b,
}
_Cmp: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: lambda a, b: a is b,
    ast.IsNot: lambda a, b: a is not b,
}


def _resolve_attr(base: Any, attr: str) -> Any:
    if isinstance(base, _Undefined):
        return UNDEFINED
    if isinstance(base, Mapping):
        return base.get(attr, UNDEFINED)
    try:
        return getattr(base, attr)
    except AttributeError:
        return UNDEFINED


def _resolve_item(base: Any, key: Any) -> Any:
    if isinstance(base, _Undefined):
        return UNDEFINED
    try:
        return base[key]
    except (KeyError, IndexError, TypeError):
        return UNDEFINED


def _eval(node: ast.expr, ctx: Mapping[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return ctx.get(node.id, UNDEFINED)
    if isinstance(node, ast.Attribute):
        if node.attr.startswith("_"):
            raise TemplateError(
                f"Access to private attribute {node.attr!r} is not allowed"
            )
        return _resolve_attr(_eval(node.value, ctx), node.attr)
    if isinstance(node, ast.Subscript):
        return _resolve_item(_eval(node.value, ctx), _eval(node.slice, ctx))
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise TemplateError("Only context-provided functions may be called")
        func = ctx.get(node.func.id, UNDEFINED)
        if not callable(func) or isinstance(func, type):
            raise TemplateError(f"{node.func.id!r} is not callable in templates")
        args = [_eval(arg, ctx) for arg in node.args]
        kwargs = {kw.arg: _eval(kw.value, ctx) for kw in node.keywords if kw.arg}
        if len(kwargs) != len(node.keywords):
            raise TemplateError("Starred keyword arguments are not allowed")
        return func(*args, **kwargs)
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
            for value in node.values:
                result = _eval(value, ctx)
                if not result:
                    return result
            return result
        for value in node.values:
            result = _eval(value, ctx)
            if result:
                return result
        return False
    if isinstance(node, ast.UnaryOp):
        operand = _eval(node.operand, ctx)
        if isinstance(node.op, ast.Not):
            return not operand
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.UAdd):
            return +operand
        raise TemplateError(f"Unsupported unary operator {type(node.op).__name__}")
    if isinstance(node, ast.BinOp):
        op = _BinOp.get(type(node.op))
        if op is None:
            raise TemplateError(f"Unsupported binary operator {type(node.op).__name__}")
        left, right = _eval(node.left, ctx), _eval(node.right, ctx)
        try:
            return op(left, right)
        except (TypeError, ZeroDivisionError, ValueError) as exc:
            raise TemplateError(f"Operator failed: {exc}") from exc
    if isinstance(node, ast.Compare):
        left = _eval(node.left, ctx)
        for op_node, comparator in zip(node.ops, node.comparators, strict=True):
            op = _Cmp.get(type(op_node))
            if op is None:
                raise TemplateError(f"Unsupported comparison {type(op_node).__name__}")
            right = _eval(comparator, ctx)
            if not op(left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return _eval(node.body if _eval(node.test, ctx) else node.orelse, ctx)
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval(elt, ctx) for elt in node.elts]
    raise TemplateError(f"Unsupported expression {type(node).__name__}")


def _eval_expr(
    source: str, ctx: Mapping[str, Any], *, template: str, offset: int
) -> Any:
    try:
        tree = ast.parse(source.strip(), mode="eval")
    except SyntaxError as exc:
        raise TemplateError(
            f"Invalid expression {source.strip()!r}: {exc.msg}",
            template=template,
        ) from exc
    return _eval(tree.body, ctx)


def _to_text(value: Any) -> str:
    if value is None or isinstance(value, _Undefined):
        return ""
    return str(value)


def _line_of(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def _parse(source: str, name: str) -> list[tuple[str, Any, int]]:
    tokens: list[tuple[str, Any, int]] = []
    pos = 0
    for match in _TOKEN.finditer(source):
        if match.start() > pos:
            tokens.append(("text", source[pos : match.start()], pos))
        token = match.group(0)
        offset = match.start()
        if token.startswith("{{"):
            tokens.append(("output", token[2:-2].strip(), offset))
        elif token.startswith("{%"):
            tokens.append(("tag", token[2:-2].strip(), offset))
        # {# comments #} are dropped entirely.
        pos = match.end()
    if pos < len(source):
        tokens.append(("text", source[pos:], pos))
    return tokens


def _parse_block(
    tokens: list[tuple[str, Any, int]],
    index: int,
    source: str,
    name: str,
    end_tags: frozenset[str],
) -> tuple[list[tuple[str, Any, int]], int, str | None]:
    """Parse nodes until a tag whose head is in ``end_tags``.

    Returns (nodes, next_index, terminator). ``terminator`` is the matched
    end-tag name or None when the token stream is exhausted.
    """
    nodes: list[tuple[str, Any, int]] = []
    while index < len(tokens):
        kind, value, offset = tokens[index]
        if kind == "tag":
            head = value.split(None, 1)[0] if value else ""
            if head in end_tags:
                return nodes, index, head
        if kind == "text":
            nodes.append(("text", value, offset))
            index += 1
            continue
        if kind == "output":
            nodes.append(("output", value, offset))
            index += 1
            continue
        # kind == "tag"
        inner = value
        head = inner.split(None, 1)[0] if inner else ""
        line = _line_of(source, offset)
        if head == "if":
            branches: list[tuple[str, list[tuple[str, Any, int]]]] = []
            test = inner[2:].strip()
            index += 1
            while True:
                body, index, term = _parse_block(
                    tokens, index, source, name, frozenset({"elif", "else", "endif"})
                )
                branches.append((test, body))
                term_inner = tokens[index][1] if index < len(tokens) else ""
                if term == "elif":
                    test = term_inner[4:].strip()
                    index += 1
                    continue
                if term == "else":
                    else_body, index, term2 = _parse_block(
                        tokens, index + 1, source, name, frozenset({"endif"})
                    )
                    if term2 != "endif":
                        raise TemplateError(
                            "Unclosed {% else %} block", template=name, line=line
                        )
                    index += 1
                    nodes.append(("if", (branches, else_body), offset))
                    break
                if term == "endif":
                    index += 1
                    nodes.append(("if", (branches, []), offset))
                    break
                raise TemplateError("Unclosed {% if %} block", template=name, line=line)
            continue
        if head == "for":
            match = _FOR_TAG.match(inner)
            if not match:
                raise TemplateError(
                    f"Malformed for tag {inner!r}; expected 'for x in expr'",
                    template=name,
                    line=line,
                )
            targets = [t.strip() for t in match.group(1).split(",")]
            valid = all(_IDENT.match(t) for t in targets)
            if not targets or not valid or len(targets) > 2:
                raise TemplateError(
                    f"Invalid for-loop targets {match.group(1)!r}",
                    template=name,
                    line=line,
                )
            expr = match.group(2).strip()
            index += 1
            body, index, term = _parse_block(
                tokens, index, source, name, frozenset({"empty", "endfor"})
            )
            empty: list[tuple[str, Any, int]] = []
            if term == "empty":
                empty, index, term = _parse_block(
                    tokens, index + 1, source, name, frozenset({"endfor"})
                )
            if term != "endfor":
                raise TemplateError(
                    "Unclosed {% for %} block", template=name, line=line
                )
            index += 1
            nodes.append(("for", (targets, expr, body, empty, offset), offset))
            continue
        if head == "include":
            expr = inner[7:].strip()
            if not expr:
                raise TemplateError(
                    "{% include %} requires a template expression",
                    template=name,
                    line=line,
                )
            nodes.append(("include", (expr, offset), offset))
            index += 1
            continue
        raise TemplateError(f"Unknown template tag {head!r}", template=name, line=line)
    return nodes, index, None


class Template:
    """A compiled UDR template."""

    def __init__(self, source: str, *, name: str = "<template>") -> None:
        self.name = name
        self.source = source
        self.nodes, _, terminator = _parse_block(
            _parse(source, name), 0, source, name, frozenset()
        )
        if terminator is not None:
            raise TemplateError(
                f"Unexpected closing tag {terminator!r}", template=name
            )

    def render(self, context: Mapping[str, Any], engine: TemplateEngine) -> str:
        out: list[str] = []
        self._render_nodes(self.nodes, dict(context), engine, out)
        return "".join(out)

    def _render_nodes(
        self,
        nodes: list[tuple[str, Any, int]],
        ctx: dict[str, Any],
        engine: TemplateEngine,
        out: list[str],
    ) -> None:
        for kind, payload, offset in nodes:
            line = _line_of(self.source, offset)
            try:
                if kind == "text":
                    engine._emit(len(payload))
                    out.append(payload)
                elif kind == "output":
                    value = _eval_expr(payload, ctx, template=self.name, offset=offset)
                    if isinstance(value, SafeHTML):
                        rendered = str(value)
                    else:
                        rendered = html.escape(_to_text(value), quote=True)
                    engine._emit(len(rendered))
                    out.append(rendered)
                elif kind == "if":
                    branches, else_body = payload
                    matched = False
                    for test, body in branches:
                        if _eval_expr(test, ctx, template=self.name, offset=offset):
                            self._render_nodes(body, ctx, engine, out)
                            matched = True
                            break
                    if not matched:
                        self._render_nodes(else_body, ctx, engine, out)
                elif kind == "for":
                    targets, expr, body, empty, _ = payload
                    iterable = _eval_expr(expr, ctx, template=self.name, offset=offset)
                    if isinstance(iterable, _Undefined) or iterable is None:
                        items: list[Any] = []
                    elif isinstance(iterable, (str, bytes)):
                        items = list(iterable)
                    else:
                        try:
                            items = list(iterable)
                        except TypeError as exc:
                            raise TemplateError(
                                f"Value is not iterable: {expr!r}",
                                template=self.name,
                                line=line,
                            ) from exc
                    if not items:
                        self._render_nodes(empty, ctx, engine, out)
                    else:
                        total = len(items)
                        for index, element in enumerate(items):
                            loop_ctx = dict(ctx)
                            loop_ctx["loop"] = {
                                "index": index + 1,
                                "index0": index,
                                "first": index == 0,
                                "last": index == total - 1,
                                "length": total,
                            }
                            if len(targets) == 2:
                                try:
                                    first, second = element
                                except (TypeError, ValueError) as exc:
                                    raise TemplateError(
                                        "Cannot unpack "
                                        f"{element!r} into {', '.join(targets)}",
                                        template=self.name,
                                        line=line,
                                    ) from exc
                                loop_ctx[targets[0]] = first
                                loop_ctx[targets[1]] = second
                            else:
                                loop_ctx[targets[0]] = element
                            self._render_nodes(body, loop_ctx, engine, out)
                elif kind == "include":
                    expr, _ = payload
                    key = _eval_expr(expr, ctx, template=self.name, offset=offset)
                    if not isinstance(key, str):
                        raise TemplateError(
                            "{% include %} expression must evaluate to a string",
                            template=self.name,
                            line=line,
                        )
                    out.append(engine.render(key, ctx))
            except TemplateError as exc:
                if exc.template is None:
                    exc.template = self.name
                if exc.line is None:
                    exc.line = line
                raise


class TemplateEngine:
    """Compiles and renders a named set of UDR templates.

    ``sources`` maps template keys (as declared in ``theme.json``) to
    template source text. Includes reference these keys.
    """

    def __init__(
        self,
        sources: Mapping[str, str],
        *,
        max_depth: int = _MAX_DEPTH,
        max_output_chars: int = _MAX_OUTPUT_CHARS,
    ) -> None:
        self._sources = dict(sources)
        self._cache: dict[str, Template] = {}
        self.max_depth = max_depth
        self.max_output_chars = max_output_chars
        self._depth = 0
        self._output_chars = 0

    def _emit(self, chars: int) -> None:
        self._output_chars += chars
        if self._output_chars > self.max_output_chars:
            raise TemplateError(
                f"Rendered output exceeds limit of {self.max_output_chars} characters"
            )

    def has(self, key: str) -> bool:
        return key in self._sources

    def keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._sources))

    def compile(self, key: str) -> Template:
        if key not in self._sources:
            raise TemplateError(f"Template {key!r} is not defined")
        template = self._cache.get(key)
        if template is None:
            template = Template(self._sources[key], name=key)
            self._cache[key] = template
        return template

    def render(self, key: str, context: Mapping[str, Any]) -> str:
        if self._depth >= self.max_depth:
            raise TemplateError(
                f"Maximum template depth ({self.max_depth}) exceeded; "
                "check for recursive includes or items"
            )
        if self._depth == 0:
            self._output_chars = 0
        self._depth += 1
        try:
            return self.compile(key).render(context, self)
        finally:
            self._depth -= 1

    def render_source(
        self, source: str, context: Mapping[str, Any], *, name: str = "<template>"
    ) -> str:
        if self._depth >= self.max_depth:
            raise TemplateError(
                f"Maximum template depth ({self.max_depth}) exceeded"
            )
        if self._depth == 0:
            self._output_chars = 0
        self._depth += 1
        try:
            return Template(source, name=name).render(context, self)
        finally:
            self._depth -= 1
