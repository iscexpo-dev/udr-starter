# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Tests for the M4.8 AssetStore contract and checksum population."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from udr_core.assets import (
    AssetError,
    DirectoryAssetStore,
    FileUriAssetStore,
    populate_checksums,
    resolve_asset_bytes,
)
from udr_core.models.assets import Asset
from udr_core.models.document import Document

BLOB = b"fake-png-bytes\x89PNG"
DATA_URI = "data:image/png;base64," + base64.b64encode(BLOB).decode()


def make_asset(uri: str | None, asset_id: str = "a1", **kwargs) -> Asset:
    return Asset(
        id=asset_id,
        uri=uri,
        media_type="image/png",
        **kwargs,
    )


class TestFileUriAssetStore:
    def test_data_uri(self) -> None:
        assert FileUriAssetStore().read(make_asset(DATA_URI)) == BLOB

    def test_absolute_path(self, tmp_path: Path) -> None:
        target = tmp_path / "x.png"
        target.write_bytes(BLOB)
        assert FileUriAssetStore().read(make_asset(str(target))) == BLOB

    def test_file_uri(self, tmp_path: Path) -> None:
        target = tmp_path / "x.png"
        target.write_bytes(BLOB)
        assert FileUriAssetStore().read(
            make_asset(target.as_uri())
        ) == BLOB

    def test_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(AssetError) as excinfo:
            FileUriAssetStore().read(make_asset(str(tmp_path / "nope.png")))
        assert excinfo.value.code == "asset-unreadable"

    def test_remote_never_fetched(self) -> None:
        with pytest.raises(AssetError) as excinfo:
            FileUriAssetStore().read(
                make_asset("https://example.com/x.png")
            )
        assert excinfo.value.code == "asset-remote"

    def test_no_uri(self) -> None:
        with pytest.raises(AssetError) as excinfo:
            FileUriAssetStore().read(make_asset(None))
        assert excinfo.value.code == "asset-no-uri"

    def test_path_returns_none_for_data_and_remote(self) -> None:
        store = FileUriAssetStore()
        assert store.path(make_asset(DATA_URI)) is None
        assert store.path(make_asset("https://x.test/a.png")) is None


class TestDirectoryAssetStore:
    def test_resolves_by_filename(self, tmp_path: Path) -> None:
        (tmp_path / "pic.png").write_bytes(BLOB)
        store = DirectoryAssetStore(tmp_path)
        asset = make_asset("/elsewhere/images/pic.png", filename="pic.png")
        assert store.read(asset) == BLOB

    def test_resolves_by_uri_basename(self, tmp_path: Path) -> None:
        (tmp_path / "pic.png").write_bytes(BLOB)
        store = DirectoryAssetStore(tmp_path)
        asset = make_asset("images/pic.png")
        assert store.read(asset) == BLOB

    def test_missing_raises(self, tmp_path: Path) -> None:
        store = DirectoryAssetStore(tmp_path)
        with pytest.raises(AssetError) as excinfo:
            store.read(make_asset("x.png", filename="x.png"))
        assert excinfo.value.code == "asset-not-found"

    def test_path_traversal_safe(self, tmp_path: Path) -> None:
        outside = tmp_path.parent / "secret.png"
        outside.write_bytes(b"secret")
        try:
            store = DirectoryAssetStore(tmp_path / "assets")
            asset = make_asset(None, filename="../secret.png")
            assert store.path(asset) is None
        finally:
            outside.unlink(missing_ok=True)

    def test_data_uri_inline(self, tmp_path: Path) -> None:
        store = DirectoryAssetStore(tmp_path)
        assert store.read(make_asset(DATA_URI)) == BLOB


class TestResolveAndChecksums:
    def test_resolve_asset_bytes_none_on_failure(self) -> None:
        assert resolve_asset_bytes(make_asset("https://x.test/a")) is None
        assert resolve_asset_bytes(make_asset(None)) is None

    def test_populate_checksums(self, tmp_path: Path) -> None:
        target = tmp_path / "a.png"
        target.write_bytes(BLOB)
        doc = Document(
            assets=[
                make_asset(str(target)),
                make_asset(DATA_URI, asset_id="a2"),
            ]
        )
        updated = populate_checksums(doc)
        assert updated == 2
        for asset in doc.assets:
            assert asset.sha256 and len(asset.sha256) == 64
            assert asset.byte_size == len(BLOB)

    def test_populate_checksums_respects_existing(self) -> None:
        asset = make_asset(DATA_URI, sha256="a" * 64, byte_size=999)
        doc = Document(assets=[asset])
        assert populate_checksums(doc) == 0
        assert asset.byte_size == 999

    def test_populate_checksums_unresolvable_skipped(self) -> None:
        doc = Document(assets=[make_asset("https://x.test/a.png")])
        assert populate_checksums(doc) == 0
        assert doc.assets[0].sha256 is None
