# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Tests for M8 schema migration tooling."""

from __future__ import annotations

import io
import json

import pytest

from udr_core.migrations import (
    CURRENT_SCHEMA_VERSION,
    Migration,
    MigrationError,
    MigrationRegistry,
    parse_version,
)
from udr_core.migrations.cli import main as migrate_main
from udr_core.models.document import Document


def _bump(payload, key, value):
    """Test migration: set ``payload[key] = value``."""
    out = dict(payload)
    out[key] = value
    return out


def _registry() -> MigrationRegistry:
    return MigrationRegistry(
        (
            Migration(
                "add-metadata-flag",
                "0.1.0",
                "0.2.0",
                lambda p: _bump(p, "metadata", {
                    **p.get("metadata", {}), "migrated_0_2": True,
                }),
            ),
            Migration(
                "rename-title",
                "0.2.0",
                "0.3.0",
                lambda p: _bump(p, "title", "migrated:" + str(p.get("title"))),
            ),
        )
    )


def _doc_payload(version: str = "0.1.0") -> dict:
    doc = Document(schema_version=version, title="orig")
    return doc.model_dump(mode="json")


# -- versions -----------------------------------------------------------------


def test_parse_version():
    assert parse_version("0.1.0") == (0, 1, 0)
    assert parse_version("1.2") == (1, 2)
    assert parse_version("2") == (2,)
    with pytest.raises(MigrationError):
        parse_version("x.y")
    with pytest.raises(MigrationError):
        parse_version("")


def test_current_version_matches_document_default():
    assert CURRENT_SCHEMA_VERSION == Document().schema_version


# -- registry -----------------------------------------------------------------


def test_register_and_versions():
    reg = _registry()
    assert reg.versions() == ("0.1.0", "0.2.0", "0.3.0")
    names = [m.name for m in reg.migrations()]
    assert names == ["add-metadata-flag", "rename-title"]


def test_duplicate_migration_rejected():
    m = Migration("x", "0.1.0", "0.2.0", lambda p: p)
    reg = MigrationRegistry((m,))
    with pytest.raises(ValueError):
        reg.register(m)


def test_non_advancing_migration_rejected():
    with pytest.raises(MigrationError):
        Migration("bad", "0.2.0", "0.1.0", lambda p: p)
    with pytest.raises(MigrationError):
        Migration("bad2", "0.1.0", "0.1.0", lambda p: p)


# -- plan ---------------------------------------------------------------------


def test_plan_chain():
    reg = _registry()
    steps = reg.plan("0.1.0", "0.3.0")
    assert [s.name for s in steps] == ["add-metadata-flag", "rename-title"]
    assert reg.plan("0.1.0", "0.1.0") == ()
    assert reg.plan("0.2.0", "0.3.0")[0].name == "rename-title"


def test_plan_no_path():
    reg = _registry()
    with pytest.raises(MigrationError) as exc:
        reg.plan("0.1.0", "9.9.9")
    assert exc.value.code == "no-migration-path"


def test_plan_downgrade_rejected():
    reg = _registry()
    with pytest.raises(MigrationError) as exc:
        reg.plan("0.3.0", "0.1.0")
    assert exc.value.code == "no-migration-path"


# -- migrate_payload -------------------------------------------------------------


def test_migrate_chain():
    reg = _registry()
    payload = _doc_payload()
    out = reg.migrate_payload(payload, target="0.3.0")
    assert out["schema_version"] == "0.3.0"
    assert out["metadata"]["migrated_0_2"] is True
    assert out["title"] == "migrated:orig"
    # Input not mutated.
    assert payload["schema_version"] == "0.1.0"
    assert "migrated_0_2" not in payload.get("metadata", {})


def test_migrate_partial_chain():
    reg = _registry()
    out = reg.migrate_payload(_doc_payload(), target="0.2.0")
    assert out["schema_version"] == "0.2.0"
    assert out["metadata"]["migrated_0_2"] is True
    assert out["title"] == "orig"


def test_migrate_already_current():
    reg = _registry()
    payload = _doc_payload(CURRENT_SCHEMA_VERSION)
    out = reg.migrate_payload(payload)
    assert out["schema_version"] == CURRENT_SCHEMA_VERSION
    assert out["title"] == "orig"


def test_migrate_default_target_is_current():
    # A doc at 0.1.0 with the builtin registry is already current.
    reg = MigrationRegistry.builtin()
    out = reg.migrate_payload(_doc_payload())
    assert out["schema_version"] == "0.1.0"


def test_migrate_invalid_payload():
    reg = _registry()
    with pytest.raises(MigrationError) as exc:
        reg.migrate_payload(["not", "a", "dict"])  # type: ignore[arg-type]
    assert exc.value.code == "invalid-payload"
    with pytest.raises(MigrationError):
        reg.migrate_payload({"title": "no version"})
    with pytest.raises(MigrationError):
        reg.migrate_payload({"schema_version": "bogus"})


def test_migrate_step_failure_wrapped():
    def boom(payload):
        raise RuntimeError("kaput")

    reg = MigrationRegistry(
        (Migration("boom", "0.1.0", "0.2.0", boom),)
    )
    with pytest.raises(MigrationError) as exc:
        reg.migrate_payload(_doc_payload(), target="0.2.0")
    assert exc.value.code == "migration-failed"
    assert exc.value.step == "boom"
    assert "kaput" in exc.value.message


def test_migrate_non_dict_result():
    reg = MigrationRegistry(
        (Migration("bad", "0.1.0", "0.2.0", lambda p: [1, 2]),)
    )
    with pytest.raises(MigrationError) as exc:
        reg.migrate_payload(_doc_payload(), target="0.2.0")
    assert exc.value.code == "migration-failed"


# -- migrate_document ---------------------------------------------------------------


def test_migrate_document_returns_validated():
    reg = _registry()
    doc = reg.migrate_document(_doc_payload(), target="0.3.0")
    assert isinstance(doc, Document)
    assert doc.schema_version == "0.3.0"
    assert doc.title == "migrated:orig"


def test_migrate_document_from_model():
    reg = _registry()
    doc = Document(title="hi")
    out = reg.migrate_document(doc, target="0.2.0")
    assert out.schema_version == "0.2.0"


def test_migrate_document_invalid_result():
    def corrupt(payload):
        out = dict(payload)
        out["items"] = "not-a-list"
        return out

    reg = MigrationRegistry(
        (Migration("corrupt", "0.1.0", "0.2.0", corrupt),)
    )
    with pytest.raises(MigrationError) as exc:
        reg.migrate_document(_doc_payload(), target="0.2.0")
    assert exc.value.code == "invalid-payload"


# -- CLI -----------------------------------------------------------------------------


def _write_tmp(tmp_path, payload) -> str:
    path = tmp_path / "doc.udr.json"
    path.write_text(json.dumps(payload))
    return str(path)


def test_cli_noop_current(capsys, tmp_path):
    payload = _doc_payload()
    path = _write_tmp(tmp_path, payload)
    assert migrate_main([path]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["schema_version"] == "0.1.0"


def test_cli_check(capsys, tmp_path):
    path = _write_tmp(tmp_path, _doc_payload())
    assert migrate_main([path, "--check"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["up_to_date"] is True
    assert report["migrations"] == []


def test_cli_bad_input(capsys):
    assert migrate_main(["/nonexistent/file.json"]) == 2
    assert "error" in capsys.readouterr().err


def test_cli_invalid_json_object(capsys, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("[1,2,3]")
    assert migrate_main([str(path)]) == 2


def test_cli_output_file(tmp_path):
    payload = _doc_payload()
    src = _write_tmp(tmp_path, payload)
    dst = tmp_path / "out.json"
    assert migrate_main([src, "-o", str(dst)]) == 0
    assert json.loads(dst.read_text())["schema_version"] == "0.1.0"


def test_cli_stdin(capsys):
    import sys
    from unittest.mock import patch

    payload = _doc_payload()
    with patch.object(sys, "stdin", io.StringIO(json.dumps(payload))):
        assert migrate_main(["-"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["schema_version"] == "0.1.0"
