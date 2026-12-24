"""Document insertion preserves source bytes, drafts, and guarded writes."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

from treestamp.editor import EditorController
from treestamp.errors import MarkerError

from .tui_support import editor_fixture as editor_fixture


@pytest.mark.parametrize(
    ("content", "line", "prefix", "suffix"),
    [
        (b"# Title\n\nBody\n", 0, b"", b"# Title\n\nBody\n"),
        (b"# Title\n\nBody\n", 2, b"# Title\n\n", b"Body\n"),
        (b"# Title\n", 1, b"# Title\n", b""),
        (b"# Title", 1, b"# Title\n", b""),
        (b"", 0, b"", b""),
        (
            b"\xef\xbb\xbf# Title\r\nBody\r\n",
            1,
            b"\xef\xbb\xbf# Title\r\n",
            b"Body\r\n",
        ),
        (b"\xef\xbb\xbf# Title\n", 0, b"\xef\xbb\xbf", b"# Title\n"),
        ("# Café 🌳\n\nBody".encode(), 2, "# Café 🌳\n\n".encode(), b"Body"),
    ],
)
def test_insert_preserves_surroundings_and_adopts_saved_document(
    editor: EditorController, content: bytes, line: int, prefix: bytes, suffix: bytes
) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(content)
    path.chmod(0o640)
    original_mode = stat.S_IMODE(path.stat().st_mode)
    editor.state.session.set_annotation("readme", "Inserted note")
    draft = editor.state.session.state()
    region = editor.region_text().encode()
    if b"\r\n" in content:
        region = region.replace(b"\n", b"\r\n")
    saved = editor.insertion_destination(path.name)
    assert path.read_bytes() == content
    editor.insert(saved, line)
    assert path.read_bytes() == prefix + region + suffix
    assert stat.S_IMODE(path.stat().st_mode) == original_mode
    assert editor.state.document_path == path
    assert not editor.dirty
    assert editor.state.session.state() == draft
    editor.state.session.set_annotation("readme", "Updated note")
    editor.write(path.name)
    assert path.read_bytes().startswith(prefix)
    assert path.read_bytes().endswith(suffix)
    assert b"Updated note" in path.read_bytes()
    assert not editor.dirty


@pytest.mark.parametrize("line", [-1, 3])
def test_invalid_insertion_line_does_not_write(
    editor: EditorController, line: int
) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(b"One\nTwo\n")
    saved = editor.insertion_destination(path.name)
    with pytest.raises(MarkerError, match="outside the document"):
        editor.insert(saved, line)
    assert path.read_bytes() == saved.content
    assert editor.state.document_path is None


@pytest.mark.parametrize("content", [b"\x00data", b"\xff\xfe"])
def test_binary_document_rejected(editor: EditorController, content: bytes) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(content)
    with pytest.raises(MarkerError, match="text document"):
        editor.insertion_destination(path.name)
    assert path.read_bytes() == content


def test_insertion_refuses_svg_and_outside_paths(editor: EditorController) -> None:
    with pytest.raises(MarkerError, match="SVG insertion"):
        editor.insertion_destination("drawing.svg")
    with pytest.raises(MarkerError):
        editor.insertion_destination("../outside.md")


def test_insertion_conflict_retains_file_and_draft(editor: EditorController) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(b"Original\n")
    saved = editor.insertion_destination(path.name)
    editor.state.session.set_annotation("readme", "Keep this")
    before = editor.state.session.state()
    path.write_bytes(b"External change\n")
    with pytest.raises(MarkerError, match="changed after write preparation"):
        editor.insert(saved, 0)
    assert path.read_bytes() == b"External change\n"
    assert editor.state.session.state() == before
    assert editor.state.document_path is None
    assert editor.dirty


def test_publish_failure_does_not_adopt_document(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import document_io

    path = editor.state.root / "guide.md"
    path.write_bytes(b"Original\n")
    saved = editor.insertion_destination(path.name)

    def fail(source: str | Path, destination: str | Path) -> None:
        raise OSError("disk unavailable")

    monkeypatch.setattr(document_io.os, "replace", fail)
    with pytest.raises(OSError, match="disk unavailable"):
        editor.insert(saved, 0)
    assert path.read_bytes() == saved.content
    assert editor.state.document_path is None
    assert not list(path.parent.glob(".treestamp-*"))
