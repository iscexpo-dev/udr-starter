# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import pytest

from udr_core.theme.errors import TemplateError
from udr_core.theme.template import SafeHTML, TemplateEngine


def render(source: str, context: dict | None = None, **sources: str) -> str:
    engine = TemplateEngine({"main": source, **sources})
    return engine.render("main", context or {})


def test_plain_text_and_output() -> None:
    assert render("Hello {{ name }}!", {"name": "UDR"}) == "Hello UDR!"


def test_output_is_html_escaped() -> None:
    assert render("{{ value }}", {"value": "<b>&\"'</b>"}) == (
        "&lt;b&gt;&amp;&quot;&#x27;&lt;/b&gt;"
    )


def test_safe_html_is_not_escaped() -> None:
    assert render("{{ value }}", {"value": SafeHTML("<b>ok</b>")}) == "<b>ok</b>"


def test_undefined_renders_empty_and_is_falsy() -> None:
    assert render("[{{ missing }}]{% if missing %}x{% else %}y{% endif %}", {}) == "[]y"


def test_attribute_and_subscript_access() -> None:
    ctx = {"item": {"text": "hi", "rows": [{"cells": [1, 2]}]}}
    assert render("{{ item.text }} {{ item['rows'][0]['cells'][1] }}", ctx) == "hi 2"


def test_private_attribute_rejected() -> None:
    class Secret:
        _token = "x"

    with pytest.raises(TemplateError, match="private attribute"):
        render("{{ obj._token }}", {"obj": Secret()})


def test_method_calls_rejected() -> None:
    with pytest.raises(TemplateError, match="Only context-provided functions"):
        render("{{ 'a,b'.split(',') }}", {})


def test_context_function_call() -> None:
    assert render("{{ shout('hi') }}", {"shout": lambda s: s.upper() + "!"}) == "HI!"


def test_if_elif_else() -> None:
    source = (
        "{% if n == 1 %}one{% elif n == 2 %}two{% else %}many{% endif %}"
    )
    engine = TemplateEngine({"main": source})
    assert engine.render("main", {"n": 1}) == "one"
    assert engine.render("main", {"n": 2}) == "two"
    assert engine.render("main", {"n": 9}) == "many"


def test_for_loop_with_loop_vars() -> None:
    source = (
        "{% for x in items %}{{ loop.index }}:{{ x }};"
        "{% if loop.last %}!{% endif %}{% endfor %}"
    )
    assert render(source, {"items": ["a", "b"]}) == "1:a;2:b;!"


def test_for_empty_clause() -> None:
    source = "{% for x in items %}{{ x }}{% empty %}none{% endfor %}"
    assert render(source, {"items": []}) == "none"
    assert render(source, {"items": ["a"]}) == "a"


def test_for_tuple_unpacking() -> None:
    source = "{% for k, v in pairs %}{{ k }}={{ v }} {% endfor %}"
    assert render(source, {"pairs": {"a": 1}.items()}) == "a=1 "


def test_include_shares_context() -> None:
    engine = TemplateEngine(
        {"main": "A[{% include \"part\" %}]Z", "part": "<{{ value }}>"}
    )
    assert engine.render("main", {"value": "a&b"}) == "A[<a&amp;b>]Z"


def test_include_missing_template() -> None:
    engine = TemplateEngine({"main": '{% include "nope" %}'})
    with pytest.raises(TemplateError, match="not defined"):
        engine.render("main", {})


def test_unknown_tag_is_structured_error() -> None:
    with pytest.raises(TemplateError) as excinfo:
        render("{% frobnicate %}", {})
    assert excinfo.value.template == "main"
    assert excinfo.value.line == 1


def test_unclosed_if_is_error() -> None:
    with pytest.raises(TemplateError, match="Unclosed"):
        render("{% if x %}never closed", {"x": True})


def test_comments_are_dropped() -> None:
    assert render("a{# hidden #}b", {}) == "ab"


def test_arithmetic_and_comparison() -> None:
    assert render("{{ n + 1 }}", {"n": 2}) == "3"
    assert render("{% if n > 1 and n < 5 %}mid{% endif %}", {"n": 3}) == "mid"


def test_ternary_expression() -> None:
    assert render("{{ 'y' if flag else 'n' }}", {"flag": False}) == "n"


def test_include_depth_guard() -> None:
    engine = TemplateEngine({"main": '{% include "main" %}'}, max_depth=5)
    with pytest.raises(TemplateError, match="depth"):
        engine.render("main", {})


def test_output_size_limit() -> None:
    engine = TemplateEngine({"main": "{{ blob }}"}, max_output_chars=10)
    with pytest.raises(TemplateError, match="output exceeds"):
        engine.render("main", {"blob": "x" * 100})


def test_output_limit_resets_between_renders() -> None:
    engine = TemplateEngine({"main": "{{ blob }}"}, max_output_chars=10)
    engine.render("main", {"blob": "x" * 5})
    assert engine.render("main", {"blob": "y" * 5}) == "y" * 5


def test_malformed_expression_is_structured_error() -> None:
    with pytest.raises(TemplateError, match="Invalid expression"):
        render("{{ 1 + }}", {})


def test_unsupported_expression_is_rejected() -> None:
    with pytest.raises(TemplateError, match="Unsupported expression"):
        render("{{ lambda x: x }}", {})


def test_method_call_expression_is_rejected() -> None:
    with pytest.raises(TemplateError, match="context-provided functions"):
        render("{{ (lambda: 1)() }}", {})


def test_error_reports_template_and_line() -> None:
    engine = TemplateEngine({"main": "ok\n\n{{ broken( }}"})
    with pytest.raises(TemplateError) as excinfo:
        engine.render("main", {})
    assert excinfo.value.template == "main"
    assert excinfo.value.line == 3


def test_for_over_string_iterates_chars() -> None:
    engine = TemplateEngine({"main": "{% for c in s %}{{ c }}{% endfor %}"})
    assert engine.render("main", {"s": "ab"}) == "ab"


def test_non_iterable_for_target() -> None:
    with pytest.raises(TemplateError, match="not iterable"):
        render("{% for x in n %}{% endfor %}", {"n": 42})
