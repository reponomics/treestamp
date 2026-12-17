"""Whole-file snapshots and guarded atomic publication."""

from __future__ import annotations

import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from treestamp.errors import MarkerError
from treestamp.gitio import checked_path, document_path


@dataclass(frozen=True)
class DocumentSnapshot:
    path: Path
    content: bytes


@dataclass(frozen=True)
class PreparedWrite:
    path: Path
    content: bytes
    previous: DocumentSnapshot | None
    create: bool
    mode: int | None
    repository: Path | None = None


def _read_snapshot(
    path: Path, *, allow_missing: bool = False
) -> DocumentSnapshot | None:
    path = checked_path(path)
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        if allow_missing:
            return None
        raise MarkerError("document does not exist", location=str(path)) from None
    if not stat.S_ISREG(mode):
        raise MarkerError("document must be a regular file", location=str(path))
    return DocumentSnapshot(path, path.read_bytes())


def _check_expected(
    previous: DocumentSnapshot, expected: DocumentSnapshot | None
) -> None:
    if expected is None or checked_path(expected.path) != previous.path:
        return
    if expected.content != previous.content:
        raise MarkerError(
            "document changed since it was loaded or written; "
            "load again before writing",
            location=str(previous.path),
        )


def _check_current(prepared: PreparedWrite) -> None:
    if prepared.repository is not None:
        document_path(
            prepared.repository, prepared.path.relative_to(prepared.repository)
        )
    current = _read_snapshot(prepared.path, allow_missing=True)
    if prepared.create:
        if current is not None:
            raise MarkerError(
                "file already exists; Create requires a new path",
                location=str(prepared.path),
            )
    elif current != prepared.previous:
        raise MarkerError(
            "document changed after write preparation", location=str(prepared.path)
        )


def publish_write(prepared: PreparedWrite) -> DocumentSnapshot:
    """Publish atomically after a best-effort conflict check, not a global FS lock."""
    _check_current(prepared)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".treestamp-", dir=prepared.path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(prepared.content)
        if prepared.mode is not None:
            os.chmod(temporary, prepared.mode)
        _check_current(prepared)
        if prepared.create:
            os.link(temporary, prepared.path)
        else:
            os.replace(temporary, prepared.path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return DocumentSnapshot(prepared.path, prepared.content)


def read_insertion_document(path: Path) -> DocumentSnapshot:
    """Capture an existing text document without interpreting its Markdown."""
    if path.suffix.lower() == ".svg":
        raise MarkerError("Choose a text document; SVG insertion is not supported")
    saved = _read_snapshot(path)
    assert saved is not None
    try:
        text = saved.content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise MarkerError("Choose a UTF-8 text document") from exc
    if "\x00" in text:
        raise MarkerError("Choose a text document; this file contains binary data")
    return saved


@dataclass(frozen=True)
class InsertionPoint:
    prefix: bytes
    suffix: bytes
    eol: bytes

    @property
    def marker_start(self) -> int:
        # Marker scanning includes a first-line BOM in the region's byte span.
        return 0 if self.prefix == b"\xef\xbb\xbf" else len(self.prefix)


def insertion_point(content: bytes, line: int) -> InsertionPoint:
    """Use the same decoded source-line boundaries for insertion and validation."""
    bom = b"\xef\xbb\xbf" if content.startswith(b"\xef\xbb\xbf") else b""
    body = content[len(bom) :]
    lines = body.decode("utf-8").splitlines(keepends=True)
    if not 0 <= line <= len(lines):
        raise MarkerError("Insertion line is outside the document")
    offset = len("".join(lines[:line]).encode("utf-8"))
    prefix, suffix = body[:offset], body[offset:]
    eol = b"\r\n" if b"\r\n" in body else b"\n"
    separator = eol if prefix and not prefix.endswith(b"\n") else b""
    return InsertionPoint(bom + prefix + separator, suffix, eol)


def prepare_text_insertion(
    text: str,
    previous: DocumentSnapshot,
    line: int,
    *,
    repository: Path,
) -> PreparedWrite:
    """Prepare a source-line insertion while preserving surrounding bytes."""
    point = insertion_point(previous.content, line)
    region = text.encode("utf-8", "surrogateescape").replace(b"\n", point.eol)
    mode = stat.S_IMODE(previous.path.stat().st_mode)
    return PreparedWrite(
        previous.path,
        point.prefix + region + point.suffix,
        previous,
        False,
        mode,
        repository,
    )
