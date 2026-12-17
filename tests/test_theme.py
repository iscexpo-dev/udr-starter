# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
from __future__ import annotations

import json
from pathlib import Path

import pytest

from udr_core import Document
from udr_core.theme import (
    RenderError,
    TemplateError,
    ThemeError,
    ThemeFormatError,
    ThemeInheritanceError,
    ThemeNotFoundError,
    ThemeResolver,
    render_html,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_THEME = REPO_ROOT / "themes" / "default"
MINIMAL_DOC = REPO_ROOT / "examples" / "minimal_document.json"


def load_minimal() -> Document:
    return Document.model_validate(json.loads(MINIMAL_DOC.read_text()))


@pytest.fixture()
def resolver() -> ThemeResolver:
    return ThemeResolver([REPO_ROOT / "themes"])


def test_load_default_theme(resolver: ThemeResolver) -> None:
    package = resolver.load("udr-default")
    assert package.manifest.name == "udr-default"
    assert set(package.design_documents) == {"editorial-light", "editorial-dark"}
    assert "document" in package.template_paths
    assert package.design_documents["editorial-light"].design_system.name == (
        "UDR Editorial Light"
    )


def test_resolve_default_design_system(resolver: ThemeResolver) -> None:
    theme = resolver.resolve("udr-default")
    system, key = theme.design_system()
    assert key == "editorial-light"
    assert system.name == "UDR Editorial Light"
    dark, dark_key = theme.design_system("editorial-dark")
    assert dark_key == "editorial-dark"
    assert dark.name == "UDR Editorial Dark"
    assert dark.colors["background"] == "#0F141B"


def test_unknown_variant_rejected(resolver: ThemeResolver) -> None:
    theme = resolver.resolve("udr-default")
    with pytest.raises(ThemeError, match="Unknown design system"):
        theme.design_system("neon")


def test_theme_not_found() -> None:
    with pytest.raises(ThemeNotFoundError):
        ThemeResolver([REPO_ROOT / "themes"]).resolve("does-not-exist")


def test_render_minimal_document(resolver: ThemeResolver) -> None:
    document = load_minimal()
    html = render_html(document, resolver=resolver)
    assert html.startswith("<!doctype html>")
    assert "<title>Minimal UDR example</title>" in html
    assert "Hello, unified document representation." in html
    assert "udr-section" in html
    assert "--udr-colors-primary" in html


def test_render_dark_variant(resolver: ThemeResolver) -> None:
    document = load_minimal()
    html = render_html(document, design_system="editorial-dark", resolver=resolver)
    assert "#0F141B" in html
    assert 'data-design-system="editorial-dark"' in html


def test_render_does_not_mutate_document(resolver: ThemeResolver) -> None:
    document = load_minimal()
    before = document.model_dump_json()
    first = render_html(document, resolver=resolver)
    second = render_html(document, resolver=resolver)
    assert document.model_dump_json() == before
    assert first == second


def test_render_by_path() -> None:
    document = load_minimal()
    html = render_html(document, DEFAULT_THEME)
    assert "Minimal UDR example" in html


def test_missing_document_template_fails(tmp_path: Path) -> None:
    theme_dir = tmp_path / "bare"
    theme_dir.mkdir()
    (theme_dir / "theme.json").write_text(
        json.dumps({"name": "bare", "templates": {}})
    )
    document = load_minimal()
    with pytest.raises(RenderError, match="document"):
        render_html(document, theme_dir)


def test_missing_item_template_fails(tmp_path: Path) -> None:
    theme_dir = tmp_path / "partial"
    (theme_dir / "templates").mkdir(parents=True)
    (theme_dir / "theme.json").write_text(
        json.dumps(
            {
                "name": "partial",
                "templates": {"document": "templates/document.html"},
            }
        )
    )
    (theme_dir / "templates" / "document.html").write_text(
        "{% for item in body_items %}{{ render_item(item) }}{% endfor %}"
    )
    document = load_minimal()
    with pytest.raises(RenderError, match="No template for item kind"):
        render_html(document, theme_dir)


def _write_theme(root: Path, name: str, *, parent: str | None, extra: dict) -> Path:
    theme_dir = root / name
    theme_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": name,
        "version": "1.0.0",
        "theme_api_version": "0.2",
        "parent": parent,
        "templates": {"document": "templates/document.html"},
        "design_systems": {
            "base": {"name": f"{name} DS", "path": "DESIGN.md"}
        },
        **extra,
    }
    (theme_dir / "theme.json").write_text(json.dumps(manifest))
    (theme_dir / "DESIGN.md").write_text(
        f'---\nname: {name}\ncolors:\n  primary: "#111111"\n---\n'
    )
    templates = theme_dir / "templates"
    templates.mkdir(exist_ok=True)
    (templates / "document.html").write_text(
        "<html><body>{{ theme_name }}|{{ design_system_name }}</body></html>"
    )
    return theme_dir


def test_child_theme_inherits_and_overrides(tmp_path: Path) -> None:
    parent = _write_theme(tmp_path / "themes", "parent-theme", parent=None, extra={})
    child = _write_theme(
        tmp_path / "themes",
        "child-theme",
        parent="parent-theme",
        extra={
            "tokens": {"accent": "child"},
            "design_systems": {
                "base": {"name": "child DS", "path": "DESIGN.md"},
                "child-only": {"name": "child alt", "path": "DESIGN.md"},
            },
        },
    )
    resolver = ThemeResolver([tmp_path / "themes"])
    theme = resolver.resolve(child)
    assert theme.manifest.name == "child-theme"
    assert theme.manifest.parent is None
    assert set(theme.manifest.design_systems) == {"base", "child-only"}
    system, key = theme.design_system()
    assert key == "base"
    # The child's DESIGN.md overrides the parent's for the shared "base"
    # variant; merge_design_systems keeps the child's system name.
    assert system.name == "child-theme"
    # Child re-declared the document template, so the child file wins.
    assert theme.template_paths["document"].is_relative_to(child)
    assert parent.exists()


def test_theme_inheritance_cycle_detected(tmp_path: Path) -> None:
    _write_theme(tmp_path / "themes", "cycle-a", parent="cycle-b", extra={})
    _write_theme(tmp_path / "themes", "cycle-b", parent="cycle-a", extra={})
    resolver = ThemeResolver([tmp_path / "themes"])
    with pytest.raises(ThemeInheritanceError, match="cycle"):
        resolver.resolve("cycle-a")


def test_template_syntax_error_is_structured(tmp_path: Path) -> None:
    theme_dir = tmp_path / "bad-template"
    (theme_dir / "templates").mkdir(parents=True)
    (theme_dir / "theme.json").write_text(
        json.dumps(
            {
                "name": "bad-template",
                "templates": {"document": "templates/document.html"},
            }
        )
    )
    (theme_dir / "templates" / "document.html").write_text("{% if %}")
    document = load_minimal()
    with pytest.raises(TemplateError):
        render_html(document, theme_dir)


def test_design_system_path_escape_rejected(tmp_path: Path) -> None:
    theme_dir = tmp_path / "escape"
    theme_dir.mkdir()
    (theme_dir / "theme.json").write_text(
        json.dumps(
            {
                "name": "escape",
                "design_systems": {
                    "x": {"name": "X", "path": "../outside.md"}
                },
            }
        )
    )
    resolver = ThemeResolver([tmp_path])
    with pytest.raises(ThemeFormatError, match="escapes"):
        resolver.load(theme_dir)


def test_symlink_escape_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("---\nname: Outside\n---\n")
    theme_dir = tmp_path / "link-theme"
    theme_dir.mkdir()
    (theme_dir / "theme.json").write_text(
        json.dumps(
            {
                "name": "link-theme",
                "design_systems": {"x": {"name": "X", "path": "linked.md"}},
            }
        )
    )
    (theme_dir / "linked.md").symlink_to(outside)
    resolver = ThemeResolver([tmp_path])
    with pytest.raises(ThemeFormatError, match="escapes"):
        resolver.load(theme_dir)


def test_sparse_variant_inherits_across_three_levels(tmp_path: Path) -> None:
    themes = tmp_path / "themes"
    _write_theme(themes, "grandparent", parent=None, extra={
        "design_systems": {
            "base": {"name": "GP base", "path": "DESIGN.md"},
            "dark": {"name": "GP dark", "path": "DARK.md"},
        },
    })
    # Add a sparse dark variant only at the grandparent level.
    gp = themes / "grandparent"
    (gp / "DARK.md").write_text(
        "---\nname: GP Dark\ncolors:\n  primary: \"#ABCDEF\"\n---\n"
    )
    _write_theme(themes, "parent-mid", parent="grandparent", extra={})
    _write_theme(themes, "child-leaf", parent="parent-mid", extra={})

    resolver = ThemeResolver([themes])
    theme = resolver.resolve("child-leaf")
    assert [p.manifest.name for p in theme.chain] == [
        "child-leaf",
        "parent-mid",
        "grandparent",
    ]
    # "dark" exists only at the grandparent. Base layers from every level's
    # default variant merge underneath, and the dark variant wins conflicts.
    system, key = theme.design_system("dark")
    assert key == "dark"
    assert system.name == "GP Dark"
    assert system.colors["primary"] == "#ABCDEF"


def test_concurrent_rendering_isolated(resolver: ThemeResolver) -> None:
    import concurrent.futures

    document = load_minimal()
    theme = resolver.resolve("udr-default")
    expected = render_html(document, theme)

    def work(_: int) -> str:
        return render_html(document, theme)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(work, range(8)))
    assert all(result == expected for result in results)
