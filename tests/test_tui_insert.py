"""Insertion journeys: document selection, line placement, cancellation and saving."""

from __future__ import annotations

import asyncio

from textual.widgets import Button, Input, TextArea

from treestamp.document import START_MARKER, parse_document
from treestamp.editor import EditorController
from treestamp.tui import TreestampApp
from treestamp.tui_insert import InsertDocumentScreen, InsertLineScreen

from .tui_support import editor_fixture as editor_fixture
from .tui_support import press, rendered_text, select_document


def test_keyboard_insert_then_write_updates_same_document(
    editor: EditorController,
) -> None:
    path = editor.state.root / "guide.md"
    path.write_bytes(b"# Guide\n\nDetails\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(80, 24)) as pilot:
            await press(pilot, "down", "a")
            app.screen.query_one(Input).value = "My note"
            await press(pilot, "enter", "w")
            assert isinstance(app.screen, InsertDocumentScreen)
            await select_document(pilot, "guide.md")
            assert isinstance(app.screen, InsertLineScreen)
            await pilot.resize_terminal(60, 16)
            await pilot.pause()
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


def test_document_suggestion_and_name_filter(editor: EditorController) -> None:
    from treestamp.tui_insert import is_document_name

    for name in ("README", "README.MD", "notes.txt", "guide.rst"):
        assert is_document_name(name)
    for name in ("image.svg", "module.py", "data.bin"):
        assert not is_document_name(name)
    picker = InsertDocumentScreen(editor)
    assert picker.suggested_document() == ""
    (editor.state.root / "README.md").write_bytes(b"# Project\n")
    assert InsertDocumentScreen(editor).suggested_document() == "README.md"


def test_end_of_file_uses_document_boundary(
    editor: EditorController, monkeypatch
) -> None:
    from unittest.mock import Mock

    for content in (b"", b"last", b"last\n"):
        path = editor.state.root / "guide.md"
        path.write_bytes(content)
        screen = InsertLineScreen(editor, editor.insertion_destination(path.name))
        area = Mock(spec=TextArea)
        monkeypatch.setattr(screen, "query_one", lambda *args, area=area: area)
        screen.on_button_pressed(Button.Pressed(Button(id="insert-end")))
        area.move_cursor.assert_called_once_with((len(content.splitlines()), 0))
        area.focus.assert_called_once_with()
        assert screen.source == (
            content.decode() + ("\n" if content and not content.endswith(b"\n") else "")
        )


def test_failed_insert_stays_open_then_retries(
    editor: EditorController, monkeypatch
) -> None:
    from unittest.mock import Mock

    from textual.widgets import Static

    path = editor.state.root / "guide.md"
    path.write_bytes(b"First\nSecond\n")
    insert = Mock(side_effect=OSError("unavailable"))
    screen = InsertLineScreen(
        editor, editor.insertion_destination(path.name), insert=insert
    )
    area = Mock(spec=TextArea, cursor_location=(1, 0))
    error, reopen, dismiss = Static(), Mock(spec=Button), Mock()
    widgets = {TextArea: area, "#insert-line-error": error, "#insert-reopen": reopen}
    monkeypatch.setattr(screen, "query_one", lambda selector, *args: widgets[selector])
    monkeypatch.setattr(screen, "dismiss", dismiss)
    screen.action_insert()
    dismiss.assert_not_called()
    assert error.display and not reopen.display
    assert "unavailable" in rendered_text(error)
    assert path.read_bytes() == b"First\nSecond\n"
    insert.side_effect = None
    insert.return_value = "inserted"
    screen.action_insert()
    insert.assert_called_with(screen.saved, 1)
    dismiss.assert_called_once_with("inserted")


def test_document_picker_routes_selection_filter_and_cancel(
    editor: EditorController, monkeypatch
) -> None:
    from unittest.mock import Mock

    from textual.widgets import Static

    from treestamp.tui_insert import DocumentTree

    screen = InsertDocumentScreen(editor)
    choose, dismiss = Mock(), Mock()
    tree = Mock(spec=DocumentTree, show_all=False)
    label = Static()
    widgets = {DocumentTree: tree, "#insert-filter-label": label}
    monkeypatch.setattr(screen, "query_one", lambda selector, *args: widgets[selector])
    monkeypatch.setattr(screen, "choose", choose)
    monkeypatch.setattr(screen, "dismiss", dismiss)
    screen.on_button_pressed(Button.Pressed(Button(id="insert-choose")))
    choose.assert_called_once_with()
    event = Mock(path=editor.state.root / "guide.md")
    screen.on_directory_tree_file_selected(event)
    choose.assert_called_with(event.path)
    screen.on_button_pressed(Button.Pressed(Button(id="insert-all-files")))
    assert tree.show_all
    tree.reload.assert_called_once_with()
    tree.focus.assert_called_once_with()
    screen.on_button_pressed(Button.Pressed(Button(id="insert-all-files")))
    assert not tree.show_all
    screen.on_button_pressed(Button.Pressed(Button(id="insert-cancel")))
    dismiss.assert_called_once_with(None)
    screen.after_line("inserted")
    dismiss.assert_called_with("inserted")


def test_reopen_document_refreshes_line_choices(
    editor: EditorController, monkeypatch
) -> None:
    from unittest.mock import Mock

    from textual.widgets import Static

    path = editor.state.root / "guide.md"
    path.write_bytes(b"Original\n")
    screen = InsertLineScreen(editor, editor.insertion_destination(path.name))
    area = Mock(spec=TextArea, cursor_location=(0, 0))
    error, reopen, position = Static(), Mock(spec=Button), Static()
    widgets = {
        TextArea: area,
        "#insert-line-error": error,
        "#insert-reopen": reopen,
        "#insert-position": position,
    }
    monkeypatch.setattr(screen, "query_one", lambda selector, *args: widgets[selector])
    path.write_bytes(b"# Heading\n\nNew content")
    assert screen.document_changed()
    screen.on_button_pressed(Button.Pressed(Button(id="insert-reopen")))
    assert not screen.document_changed()
    assert screen.saved.content == path.read_bytes()
    assert screen.line_count == 3
    area.load_text.assert_called_once_with("# Heading\n\nNew content\n")
    area.focus.assert_called_once_with()
    assert not error.display and not reopen.display
    assert "1" in rendered_text(position)
