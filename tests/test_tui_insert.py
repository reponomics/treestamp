"""Insertion journeys: document selection, line placement, cancellation and saving."""

from __future__ import annotations

import asyncio
import stat
from pathlib import Path

import pytest
from textual.widgets import Button, DirectoryTree, Input, Static, TextArea

from treestamp.document import START_MARKER, parse_document
from treestamp.editor import EditorController
from treestamp.errors import MarkerError
from treestamp.tui import TreestampApp
from treestamp.tui_insert import InsertDocumentScreen, InsertLineScreen

from .tui_support import editor_fixture as editor_fixture
from .tui_support import press, rendered_text, select_document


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
    editor.state.session.set_annotation("readme", "Inserted note")
    draft = editor.state.session.state()
    region = editor.region_text().encode()
    if b"\r\n" in content:
        region = region.replace(b"\n", b"\r\n")
    saved = editor.insertion_destination(path.name)
    assert path.read_bytes() == content
    editor.insert(saved, line)
    assert path.read_bytes() == prefix + region + suffix
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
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


@pytest.mark.parametrize("size", [(80, 24), (60, 16)])
def test_keyboard_insert_then_write_updates_same_document(
    editor: EditorController, size: tuple[int, int]
) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(b"# Guide\n\nDetails\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=size) as pilot:
            await press(pilot, "down", "a")
            app.screen.query_one(Input).value = "My note"
            await press(pilot, "enter", "w")
            assert isinstance(app.screen, InsertDocumentScreen)
            await select_document(pilot, "guide.md")
            assert isinstance(app.screen, InsertLineScreen)
            area = app.screen.query_one(TextArea)
            assert area.read_only and area.show_line_numbers and area.has_focus
            assert area.content_size.height >= 4
            await press(pilot, "down", "down")
            assert app.screen.selected_line == 2
            assert path.read_bytes() == b"# Guide\n\nDetails\n"
            button = app.screen.query_one("#insert-write", Button)
            assert button.region.intersection(app.screen.region) == button.region
            await press(pilot, "enter")
            assert len(app.screen_stack) == 1
            assert app.tree_view.has_focus
            assert not editor.dirty
            assert "guide.md" in rendered_text(app.document_controls)
            assert rendered_text(app.save_state) == "Saved"
            assert (
                path.read_bytes()
                == b"# Guide\n\n" + editor.region_text().encode() + b"Details\n"
            )
            await press(pilot, "a")
            app.screen.query_one(Input).value = "Changed note"
            await press(pilot, "enter", "w")
            assert len(app.screen_stack) == 1
            assert not editor.dirty
            assert b"Changed note" in path.read_bytes()
            assert path.read_bytes().count(START_MARKER.encode()) == 1
            assert parse_document(path.read_bytes()) is not None

    asyncio.run(journey())


def test_picker_file_selection_and_back_cancel_keep_draft(
    editor: EditorController,
) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(b"One\nTwo")
    editor.state.session.set_annotation("readme", "Keep")
    before = editor.state.session.state()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "w")
            tree = app.screen.query_one(DirectoryTree)
            await pilot.pause()
            assert all(
                child.data and child.data.path.name != ".git"
                for child in tree.root.children
            )
            node = next(
                child
                for child in tree.root.children
                if child.data and child.data.path == path
            )
            tree.select_node(node)
            tree.focus()
            await press(pilot, "enter")
            assert isinstance(app.screen, InsertLineScreen)
            # Enter on a focused Back button must not insert.
            app.screen.query_one("#insert-back", Button).focus()
            await press(pilot, "enter")
            assert isinstance(app.screen, InsertDocumentScreen)
            assert app.screen.query_one(Input).value == path.name
            await pilot.click("#insert-cancel")
            await pilot.pause()
            assert len(app.screen_stack) == 1
            assert app.tree_view.has_focus
            assert editor.state.session.state() == before
            assert editor.state.document_path is None
            assert path.read_bytes() == b"One\nTwo"

    asyncio.run(journey())


@pytest.mark.parametrize("content", [b"", b"last", b"last\n"])
def test_end_of_file_button_selects_append_position(
    editor: EditorController, content: bytes
) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(content)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "w")
            await select_document(pilot, "guide.md")
            await pilot.click("#insert-end")
            await pilot.pause()
            assert isinstance(app.screen, InsertLineScreen)
            assert app.screen.selected_line == len(content.splitlines())
            assert app.screen.query_one(TextArea).cursor_location[0] == len(
                content.splitlines()
            )
            await pilot.click("#insert-write")
            await pilot.pause()
            assert len(app.screen_stack) == 1
            prefix = content + (
                b"\n" if content and not content.endswith(b"\n") else b""
            )
            assert path.read_bytes() == prefix + editor.region_text().encode()

    asyncio.run(journey())


def test_picker_and_write_errors_allow_retry(editor: EditorController) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(b"Original\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "w")
            screen = app.screen
            assert isinstance(screen, InsertDocumentScreen)
            screen.choose(path.parent / "missing.md")
            await pilot.pause()
            assert "Cannot open" in rendered_text(
                screen.query_one("#insert-document-error", Static)
            )
            await select_document(pilot, "guide.md")
            path.write_bytes(b"External change\n")
            await press(pilot, "enter")
            assert isinstance(app.screen, InsertLineScreen)
            assert "changed" in rendered_text(
                app.screen.query_one("#insert-line-error", Static)
            )
            assert editor.state.document_path is None
            assert path.read_bytes() == b"External change\n"
            await press(pilot, "escape")
            await select_document(pilot, "guide.md")
            await press(pilot, "enter")
            assert len(app.screen_stack) == 1
            assert path.read_bytes().endswith(b"External change\n")

    asyncio.run(journey())


def test_publish_failure_does_not_adopt_document(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import document

    path = editor.state.root / "guide.md"
    path.write_bytes(b"Original\n")
    saved = editor.insertion_destination(path.name)

    def fail(source: str | Path, destination: str | Path) -> None:
        raise OSError("disk unavailable")

    monkeypatch.setattr(document.os, "replace", fail)
    with pytest.raises(OSError, match="disk unavailable"):
        editor.insert(saved, 0)
    assert path.read_bytes() == saved.content
    assert editor.state.document_path is None
    assert not list(path.parent.glob(".treestamp-*"))


def test_mouse_selects_the_source_line(editor: EditorController) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(b"First line\nSecond line\nThird line\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "w")
            await select_document(pilot, "guide.md")
            assert await pilot.click("#insert-source", offset=(10, 2))
            await pilot.pause()
            assert isinstance(app.screen, InsertLineScreen)
            assert app.screen.selected_line == 1
            await press(pilot, "enter")
            assert path.read_bytes() == (
                b"First line\n"
                + editor.region_text().encode()
                + b"Second line\nThird line\n"
            )

    asyncio.run(journey())


def test_picker_only_offers_choose_for_files_and_enter_on_cancel_cancels(
    editor: EditorController,
) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(b"Original\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "w")
            screen = app.screen
            tree = screen.query_one(DirectoryTree)
            assert screen.query_one("#insert-choose", Button).disabled
            await press(pilot, "down")
            assert screen.query_one("#insert-choose", Button).disabled
            node = next(n for n in tree.root.children if n.data and n.data.path == path)
            tree.move_cursor(node)
            await pilot.pause()
            assert not screen.query_one("#insert-choose", Button).disabled
            screen.query_one("#insert-cancel", Button).focus()
            await press(pilot, "enter")
            assert len(app.screen_stack) == 1
            assert path.read_bytes() == b"Original\n"
            assert editor.state.document_path is None

    asyncio.run(journey())


@pytest.mark.parametrize("size", [(80, 24), (60, 16)])
def test_picker_suggests_readme_and_filters_files(
    editor: EditorController, size: tuple[int, int]
) -> None:
    repository = editor.state.snapshot.repo
    document = repository / "README.md"
    document.write_text("# Overview\n", encoding="utf-8")
    svg = repository / "diagram.svg"
    svg.write_text("<svg/>", encoding="utf-8")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=size) as pilot:
            await press(pilot, "w")
            screen = app.screen
            field = screen.query_one(Input)
            assert field.has_focus and field.value == document.name
            tree = screen.query_one(DirectoryTree)
            visible = {node.data.path for node in tree.root.children if node.data}
            assert document in visible and svg not in visible
            assert await pilot.click("#insert-all-files")
            await pilot.pause()
            visible = {node.data.path for node in tree.root.children if node.data}
            assert svg in visible
            field.focus()
            await press(pilot, "enter")
            assert isinstance(app.screen, InsertLineScreen)
            assert app.screen.saved.path == document
            assert document.read_text(encoding="utf-8") == "# Overview\n"

    asyncio.run(journey())


def test_picker_direct_path_uses_repository_root_and_preserves_invalid_input(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = editor.state.snapshot.repo
    document = repository / "docs" / "overview.md"
    document.parent.mkdir()
    document.write_text("# Overview\n", encoding="utf-8")
    monkeypatch.chdir(repository.parent)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "w")
            picker = app.screen
            field = picker.query_one(Input)
            field.value = "../outside.md"
            field.focus()
            await press(pilot, "enter")
            assert app.screen is picker
            assert field.value == "../outside.md"
            assert picker.query_one("#insert-document-error").display
            field.value = document.relative_to(repository).as_posix()
            await press(pilot, "enter")
            assert isinstance(app.screen, InsertLineScreen)
            assert app.screen.saved.path == document
            await press(pilot, "escape")
            assert app.screen is picker
            assert field.value == document.relative_to(repository).as_posix()

    asyncio.run(journey())


def test_resizing_keeps_selected_insertion_boundary_visible(
    editor: EditorController,
) -> None:
    document = editor.state.snapshot.repo / "guide.md"
    lines = [f"Section {number}" for number in range(40)]
    content = "\n".join(lines) + "\n"
    document.write_text(content, encoding="utf-8")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(80, 24)) as pilot:
            screen = InsertLineScreen(
                editor, editor.insertion_destination(document.name)
            )
            await app.push_screen(screen)
            await pilot.pause()
            area = screen.query_one(TextArea)
            target = len(lines) // 2
            area.move_cursor((target, 0))
            await pilot.resize_terminal(60, 16)
            await pilot.pause()
            assert screen.selected_line == target
            assert (
                area.scroll_offset.y
                <= target
                < (area.scroll_offset.y + area.content_size.height)
            )
            assert document.read_text(encoding="utf-8") == content

    asyncio.run(journey())
