# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Shared ZIP/OPC package infrastructure for format parsers (M12).

Generic helpers for ZIP-based document packages (OOXML, ODF):
container safety checks, bounded member reads, and ``.rels``
relationship parsing. Format parsers keep their own part semantics;
this module owns the transport concerns.
"""

from __future__ import annotations

import io
import posixpath
import zipfile
from dataclasses import dataclass, field

from udr_core.parsers.epub.assets import ZIP_MEMBER_ERRORS

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024  # 512 MiB
MAX_COMPRESSION_RATIO = 100


@dataclass
class PackageWarnings:
    items: list[dict[str, str]] = field(default_factory=list)

    def add(self, code: str, message: str) -> None:
        self.items.append({"code": code, "message": message})

    @property
    def has_items(self) -> bool:
        return bool(self.items)


class PackageError(Exception):
    """Structured package-level failure (maps to ``ParseError``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def is_ole_container(data: bytes) -> bool:
    """True for OLE compound files (encrypted/legacy binary formats)."""
    return data[:8] == OLE_MAGIC


def check_zip_container(
    data: bytes,
    *,
    required_members: tuple[str, ...] = (),
) -> list[zipfile.ZipInfo]:
    """Validate a ZIP package; returns member infos.

    Raises ``PackageError`` with codes ``parse-error``,
    ``not-package``, ``archive-bomb``, or ``archive-too-large``.
    """
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise PackageError("parse-error", "Not a ZIP-based package")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as probe:
            infos = probe.infolist()
    except zipfile.BadZipFile as exc:
        raise PackageError("parse-error", f"Corrupt ZIP container: {exc}") from exc

    names = {info.filename for info in infos}
    for member in required_members:
        if member not in names:
            raise PackageError(
                "not-package", f"Package lacks required member {member!r}"
            )

    total = 0
    for info in infos:
        total += info.file_size
        if (
            info.compress_size > 0
            and info.file_size > 32 * 1024 * 1024
            and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO
        ):
            raise PackageError(
                "archive-bomb",
                f"Suspicious compression ratio in {info.filename!r}",
            )
    if total > MAX_UNCOMPRESSED_BYTES:
        raise PackageError(
            "archive-too-large",
            f"Uncompressed content exceeds {MAX_UNCOMPRESSED_BYTES} bytes",
        )
    return infos


def open_archive(data: bytes) -> zipfile.ZipFile:
    """Open ``data`` as a ZIP; raises ``PackageError`` on failure."""
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise PackageError("parse-error", f"Corrupt ZIP container: {exc}") from exc


class PackageReader:
    """Bounded member access over an open ``ZipFile``."""

    def __init__(
        self,
        archive: zipfile.ZipFile,
        *,
        max_member_bytes: int,
        warnings: PackageWarnings,
    ) -> None:
        self.archive = archive
        self.max_member_bytes = max_member_bytes
        self.warnings = warnings

    def member(
        self,
        name: str,
        *,
        what: str = "part",
        warn_missing: bool = True,
        required: bool = False,
    ) -> bytes | None:
        """Read a member with size/encryption guards.

        ``required=True`` missing members warn with ``missing-member``
        regardless of ``warn_missing``.
        """
        try:
            info = self.archive.getinfo(name)
        except KeyError:
            if warn_missing or required:
                self.warnings.add(
                    "missing-member", f"{what} {name!r} not found"
                )
            return None
        if info.file_size > self.max_member_bytes:
            self.warnings.add(
                "member-too-large",
                f"{what} {name!r} exceeds "
                f"{self.max_member_bytes} bytes; skipped",
            )
            return None
        if info.flag_bits & 0x1:
            self.warnings.add(
                "encrypted-entry", f"{what} {name!r} is encrypted"
            )
            return None
        try:
            blob = self.archive.read(name)
        except ZIP_MEMBER_ERRORS as exc:
            self.warnings.add(
                "member-unreadable", f"{what} {name!r}: {exc}"
            )
            return None
        if len(blob) > self.max_member_bytes:
            self.warnings.add(
                "member-too-large",
                f"{what} {name!r} exceeds "
                f"{self.max_member_bytes} bytes; skipped",
            )
            return None
        return blob


@dataclass(frozen=True)
class Relationship:
    """One OPC ``.rels`` relationship."""

    r_id: str
    rel_type: str
    target: str
    target_mode: str | None = None

    @property
    def is_external(self) -> bool:
        return self.target_mode == "External"


def parse_rels(blob: bytes) -> dict[str, Relationship]:
    """Parse an OPC ``.rels`` part into ``{Id: Relationship}``."""

    from udr_core.parsers.epub.xml import attr, local_name, parse_xml

    try:
        root = parse_xml(blob, what="relationships part")
    except ValueError:
        return {}
    rels: dict[str, Relationship] = {}
    for rel in root.iter():
        if local_name(rel.tag) != "Relationship":
            continue
        rid = attr(rel, "Id")
        target = attr(rel, "Target")
        if rid is None or target is None:
            continue
        rels[rid] = Relationship(
            r_id=rid,
            rel_type=attr(rel, "Type") or "",
            target=target,
            target_mode=attr(rel, "TargetMode"),
        )
    return rels


def resolve_part(base_dir: str, target: str) -> str:
    """Resolve a relationship ``Target`` against ``base_dir``.

    ``base_dir`` is the directory containing the part that owns the
    relationship (e.g. ``"ppt/slides"``). Absolute ``/`` targets
    resolve from the package root; ``../`` segments are normalized.
    """
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(base_dir, target))


def rels_member_for(part: str) -> str:
    """Return the ``.rels`` member path for package part ``part``."""
    directory, _, name = part.rpartition("/")
    return f"{directory}/_rels/{name}.rels" if directory else f"_rels/{name}.rels"


def part_dir(part: str) -> str:
    """Directory portion of a package part path."""
    directory, _, _name = part.rpartition("/")
    return directory
