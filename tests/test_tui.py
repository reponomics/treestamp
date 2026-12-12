"""Headless editor journeys preserve navigation and transactional writes."""

from __future__ import annotations

import asyncio

import pytest

from treestamp.editor import EditorController
from treestamp.model import TEXT_STYLES, Entry, build_tree
from treestamp.tui import Cursor, TreestampApp

from .tui_support import editor_fixture as editor_fixture
from .tui_support import press, prompt, rendered_text


def test_navigation_expands_one_level_collapses_and_moves_to_parent(
    editor: EditorController,
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            assert app.cursor.path == ""
            assert not app.status_widget.display
            assert "unwritten" not in rendered_text(app.summary_widget).lower()
            await press(pilot, "down", "right")
            assert app.cursor.path == "src" and "src" not in app.session.collapsed
            await press(pilot, "right", "right", "right")
            assert app.cursor.path == "src/pkg/leaf"
            await press(pilot, "left", "left")
            assert app.cursor.path == "src/pkg" and "src/pkg" in app.session.collapsed
            await press(pilot, "left", "end")
            assert app.cursor.path == "readme"
            await press(pilot, "home")
            assert app.cursor.path == ""

    asyncio.run(journey())


def test_right_does_not_jump_sibling_when_all_children_hidden(
    editor: EditorController,
) -> None:
    session = editor.state.session
    session.expand("src")
    session.hide("src/pkg")
    session.hide("src/main")
    cursor = Cursor(session, selected=1)
    cursor.right()
    assert cursor.path == "src"


def test_annotation_cancel_unicode_and_root_annotation(
    editor: EditorController,
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            field = await prompt(pilot, "a")
            field.value = "repository 🐍"
            await press(pilot, "enter")
            assert app.session.annotations[""] == "repository 🐍"
            await press(pilot, "down")
            field = await prompt(pilot, "a")
            field.value = "cancelled"
            await press(pilot, "escape")
            assert "src" not in app.session.annotations
            await prompt(pilot, "a")
            text = "a h q p w café 🐍"
            await press(pilot, *text, "enter")
            assert app.session.annotations["src"] == text
            assert not app.session.hidden

    asyncio.run(journey())


def test_cursor_root_and_leaf_actions_preserve_layout(editor: EditorController) -> None:
    session = editor.state.session
    before = session.state()
    cursor = Cursor(session)
    cursor.left()
    cursor.toggle()
    assert cursor.path == ""
    assert cursor.toggle_hidden() == "The root always stays included."
    cursor.move(100)
    assert cursor.path == "readme"
    cursor.right()
    cursor.toggle()
    assert cursor.path == "readme"
    cursor.left()
    assert cursor.path == ""
    assert session.state() == before


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (Entry("module", "gitlink"), "module/  # submodule"),
        (Entry("link", "symlink", "target\nline"), 'link -> "target\\nline"'),
        (Entry("link", "symlink"), "link -> null"),
    ],
)
def test_special_entry_labels_preserve_type_and_escape_targets(
    entry: Entry, expected: str
) -> None:
    from treestamp.tui_rows import label as _label

    assert _label(build_tree([entry]).children[0]) == expected


def test_cursor_hide_reveal_and_restore_preserve_selection(
    editor: EditorController,
) -> None:
    session = editor.state.session
    cursor = Cursor(session, selected=1)
    cursor.toggle_hidden()
    assert session.hidden == {"src"}
    assert cursor.path == "readme"
    before = session.draft_signature()
    cursor.reveal_hidden()
    assert session.draft_signature() == before
    cursor.repair("src")
    cursor.toggle_hidden()
    assert not session.hidden and not editor.dirty
    session.hide("src/pkg/leaf")
    session.hidden.add("untracked")
    folds = session.collapsed.copy()
    cursor.show_all()
    assert not session.hidden and session.collapsed == folds
    assert cursor.path == "src"


def test_edit_rejection_restores_cursor_and_draft(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from treestamp.errors import MarkerError

    app = TreestampApp(editor)
    status = Mock()
    monkeypatch.setattr(app, "_set_status", status)
    before = editor.state.session.state()
    selected = app.cursor.selected

    def rejected() -> None:
        app.cursor.selected += 1
        app.session.hide("src")
        raise MarkerError("invalid edit")

    accepted, message = app._apply_edit(rejected)
    assert not accepted and "invalid edit" in message
    assert app.cursor.selected == selected
    assert app.session.state() == before
    status.assert_called_once_with(message, error=True)


def test_annotation_callbacks_and_quit_decisions(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import AsyncMock, Mock

    app = TreestampApp(editor)
    refresh, push, status, leave = AsyncMock(), Mock(), Mock(), Mock()
    monkeypatch.setattr(app, "refresh_tree", refresh)
    monkeypatch.setattr(app, "push_screen", push)
    monkeypatch.setattr(app, "_set_status", status)
    monkeypatch.setattr(app, "exit", leave)
    asyncio.run(app._accept_annotation("readme", None))
    assert not editor.dirty
    asyncio.run(app._accept_annotation("readme", "invalid\x00"))
    assert not editor.dirty
    assert push.call_args.args[0].initial == "invalid\x00"
    asyncio.run(app._accept_annotation("readme", "A note"))
    assert app.session.annotations["readme"] == "A note"
    asyncio.run(app.action_quit())
    callback = push.call_args.args[1]
    callback(False)
    leave.assert_not_called()
    callback(True)
    leave.assert_called_once_with(False)


def test_terminal_text_escapes_controls_and_preserves_visible_unicode() -> None:
    from treestamp.tui_rows import safe_text

    assert safe_text("café 🐍") == "café 🐍"
    assert safe_text("\n\x1b\u2028") == r"\n\u001b\u2028"
    assert safe_text(r"literal\n") == r"literal\n"
    assert not any(char in safe_text("\n\x1b\u2028") for char in "\n\x1b\u2028")


def test_editor_controls_apply_to_real_draft_and_refresh(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import AsyncMock, Mock

    app = TreestampApp(editor)
    refresh = AsyncMock()
    monkeypatch.setattr(app, "refresh_tree", refresh)
    monkeypatch.setattr(app, "_sync_cursor", Mock())
    app.cursor.selected = 1
    asyncio.run(app.action_hide())
    assert app.session.hidden == {"src"}
    signature = app.session.draft_signature()
    asyncio.run(app.action_reveal())
    assert app.session.show_hidden
    assert app.session.draft_signature() == signature
    asyncio.run(app.action_show_all())
    assert not app.session.hidden
    counts = app.session.show_counts
    asyncio.run(app.action_counts())
    assert app.session.show_counts is not counts
    for expected in (*TEXT_STYLES[1:], TEXT_STYLES[0]):
        asyncio.run(app.action_style())
        assert app.session.settings.style == expected
    attribution = app.session.settings.attribution
    asyncio.run(app.action_attribution())
    assert app.session.settings.attribution is not attribution
    assert refresh.await_count == 5 + len(TEXT_STYLES)
