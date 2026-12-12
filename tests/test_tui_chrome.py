"""One live chrome journey; presentation and timer policies are direct tests."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
from rich.cells import cell_len
from textual.command import CommandPalette
from textual.pilot import Pilot
from textual.timer import Timer
from textual.widgets import Footer, Input
from textual.widgets._footer import FooterKey

from treestamp.document import write_document
from treestamp.editor import EditorController
from treestamp.model import Settings, build_tree
from treestamp.tui import TreestampApp
from treestamp.tui_dialogs import PreviewScreen, PromptScreen

from .tui_support import editor_fixture as editor_fixture
from .tui_support import press, rendered_text


async def search_commands(pilot: Pilot[bool], query: str) -> None:
    await press(pilot, "ctrl+p")
    assert isinstance(pilot.app.screen, CommandPalette)
    await press(pilot, *query)
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()


def assert_chrome_fits(app: TreestampApp) -> None:
    footer = app.query_one(Footer)
    keys = list(footer.query(FooterKey))
    expected = {
        "h",
        "H",
        "S",
        "a",
        "A",
        "c",
        "s",
        "t",
        "v",
        "y",
        "e",
        "p",
        "q",
        "question_mark",
    }
    expected.add("w")
    assert {key.key for key in keys} == expected
    for key in keys:
        assert key.region.width > 0
        assert key.region.intersection(footer.region) == key.region
        assert all(
            not key.region.overlaps(other.region) for other in keys if other is not key
        )
    assert footer.region.y >= app.tree_view.region.bottom
    assert app.save_state.region.right <= app.size.width
    assert cell_len(rendered_text(app.save_state)) <= app.save_state.size.width
    assert app.tree_view.size.height >= len(app.tree_view.children)


async def click_footer_key(pilot: Pilot[bool], key: str) -> None:
    target = next(
        item for item in pilot.app.query_one(Footer).query(FooterKey) if item.key == key
    )
    assert await pilot.click(target)
    await pilot.pause()


def test_palette_footer_edit_and_resize_journey(editor: EditorController) -> None:
    destination = editor.state.root / "tree.md"
    write_document(editor.document(), destination, create=True)
    editor.adopt(editor.prepare_load(destination.name))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(60, 16)) as pilot:
            await pilot.pause()
            assert_chrome_fits(app)
            assert destination.name in rendered_text(app.document_controls)
            await press(pilot, "end")
            selected = app.cursor.path
            before = app.session.state()
            assert await pilot.click("#title HeaderIcon")
            await pilot.pause()
            assert isinstance(app.screen, CommandPalette)
            await press(pilot, "escape")
            assert app.session.state() == before
            assert app.tree_view.has_focus
            await search_commands(pilot, "Note")
            assert app.session.state() == before
            await press(pilot, "enter")
            assert isinstance(app.screen, PromptScreen)
            dialog = app.screen
            await press(pilot, "ctrl+p")
            assert app.screen is dialog
            app.screen.query_one(Input).value = "Useful annotation"
            await press(pilot, "enter")
            assert app.session.annotations[selected] == "Useful annotation"
            assert app.save_state.has_class("modified")
            await click_footer_key(pilot, "v")
            assert isinstance(app.screen, PreviewScreen)
            await press(pilot, "escape")
            await search_commands(pilot, "Write")
            await press(pilot, "enter")
            assert not editor.dirty
            assert not app.save_state.has_class("modified")
            before = app.session.state()
            for width, height in ((80, 24), (120, 30), (60, 16)):
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                assert_chrome_fits(app)
                assert app.cursor.path == selected
                assert app.tree_view.has_focus
                assert app.session.state() == before

    asyncio.run(journey())


def test_status_replacement_cancels_timers_and_preserves_errors(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = TreestampApp(editor)
    first, replacement, final = (Mock(spec=Timer) for _ in range(3))
    schedule = Mock(side_effect=[first, replacement, final])
    monkeypatch.setattr(app, "set_timer", schedule)
    app._set_status("Saved")
    app._set_status("Copied")
    first.stop.assert_called_once_with()
    app._set_status("Write failed", error=True)
    replacement.stop.assert_called_once_with()
    app._set_selection_status()
    assert rendered_text(app.status_widget) == "Write failed"
    assert schedule.call_count == 2
    app._set_status("Saved")
    assert not app.status_widget.has_class("error")
    schedule.call_args.args[1]()
    final.stop.assert_called_once_with()
    assert not app.status_widget.display


@pytest.mark.parametrize("opening", ["ordinary", "warning", "empty"])
def test_opening_status_routes_notices_and_artifact_warnings(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch, opening: str
) -> None:
    if opening == "empty":
        editor = EditorController(
            replace(editor.state.snapshot, tree=build_tree([])), Settings()
        )
    message = "Opening information"
    editor.state.status = message
    editor.state.artifact_warnings = (message,) if opening == "warning" else ()
    app = TreestampApp(editor)
    refresh, notify, status = AsyncMock(), Mock(), Mock()
    monkeypatch.setattr(app, "refresh_tree", refresh)
    monkeypatch.setattr(app, "notify", notify)
    monkeypatch.setattr(app, "_set_status", status)
    monkeypatch.setattr(app, "_notify_repository_state", Mock())
    monkeypatch.setattr(app, "_offer_placement", Mock())
    asyncio.run(app.on_mount())
    if opening == "warning":
        status.assert_called_once_with(message, error=True)
        notify.assert_not_called()
    elif opening == "empty":
        notify.assert_not_called()
        assert "git add" in refresh.call_args.args[0]
    else:
        notify.assert_called_once_with(message, timeout=4)
        refresh.assert_awaited_once_with("")


def test_header_uses_document_identity_and_dirty_state(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = TreestampApp(editor)
    monkeypatch.setattr(app, "query_one", Mock(return_value=Mock()))
    monkeypatch.setattr(app, "refresh_bindings", Mock())
    app._refresh_header()
    assert not app.save_state.has_class("modified")
    assert app._bindings.key_to_bindings["w"][0].description == "Insert"
    editor.state.session.set_annotation("readme", "draft")
    app._refresh_header()
    assert app.save_state.has_class("modified")
    destination = editor.state.root / "tree.md"
    write_document(editor.document(), destination, create=True)
    editor.adopt(editor.prepare_load(destination.name))
    app._refresh_header()
    assert destination.name in rendered_text(app.document_controls)
    assert not app.save_state.has_class("modified")
    assert app._bindings.key_to_bindings["w"][0].description == "Save"


def test_editor_commands_are_unavailable_over_a_modal(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = TreestampApp(editor)
    editor_screen, modal = object(), object()
    monkeypatch.setattr(
        TreestampApp, "screen_stack", property(lambda _: [editor_screen, modal])
    )
    assert list(app.get_system_commands(modal)) == []
    assert not app.check_action("command_palette", ())
