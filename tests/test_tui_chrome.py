"""Header state and discoverable actions preserve the editor's interaction model."""

from __future__ import annotations

import asyncio

import pytest
from rich.cells import cell_len
from textual.command import CommandPalette
from textual.pilot import Pilot
from textual.widgets import Footer, Header, Input
from textual.widgets._footer import FooterKey

from treestamp.document import write_document
from treestamp.editor import EditorController
from treestamp.tui import TreestampApp
from treestamp.tui_dialogs import ConfirmScreen, PreviewScreen, PromptScreen
from treestamp.tui_export import SvgExportScreen

from .conftest import Repo
from .tui_support import editor_fixture as editor_fixture
from .tui_support import press, rendered_text


async def search_commands(pilot: Pilot[bool], query: str) -> None:
    await press(pilot, "ctrl+p")
    assert isinstance(pilot.app.screen, CommandPalette)
    await press(pilot, *query)
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()


def assert_footer_actions_fit(app: TreestampApp, *, loaded: bool) -> None:
    footer = app.query_one(Footer)
    keys = list(footer.query(FooterKey))
    expected = {
        "h",
        "H",
        "S",
        "a",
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


async def click_footer_key(pilot: Pilot[bool], key: str) -> None:
    target = next(
        item for item in pilot.app.query_one(Footer).query(FooterKey) if item.key == key
    )
    assert await pilot.click(target)
    await pilot.pause()


@pytest.mark.parametrize("loaded", [False, True])
def test_header_tracks_publishable_changes_and_view_only_toggles(
    editor: EditorController, loaded: bool
) -> None:
    if loaded:
        destination = editor.state.root / "tree.md"
        write_document(editor.document(), destination, create=True)
        editor.adopt(editor.prepare_load(destination.name))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            assert isinstance(app.query_one("#title"), Header)
            assert editor.state.snapshot.repo.name in app.sub_title
            assert app.session.settings.root in app.sub_title
            clean_state = rendered_text(app.save_state)
            assert clean_state
            if loaded:
                assert destination.name in rendered_text(app.document_controls)
            await press(pilot, "H")
            assert not editor.dirty
            assert rendered_text(app.save_state) == clean_state
            await press(pilot, "H", "down", "h")
            assert editor.dirty
            changed_state = rendered_text(app.save_state)
            assert changed_state != clean_state
            assert app.cursor.path not in app.session.hidden
            await press(pilot, "H")
            assert rendered_text(app.save_state) == changed_state
            await press(pilot, "up", "h")
            assert not editor.dirty
            assert rendered_text(app.save_state) == clean_state

    asyncio.run(journey())


def test_palette_search_does_not_edit_and_note_uses_selected_entry(
    editor: EditorController,
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "end")
            selected = app.cursor.path
            before = app.session.state()
            await search_commands(pilot, "Note")
            assert app.session.state() == before
            assert app.cursor.path == selected
            await press(pilot, "enter")
            assert isinstance(app.screen, PromptScreen)
            note = f"Annotation for {selected}"
            app.screen.query_one(Input).value = note
            await press(pilot, "enter")
            assert app.session.annotations[selected] == note
            assert app.cursor.path == selected
            assert app.tree_view.has_focus

    asyncio.run(journey())


def test_palette_escape_preserves_draft_selection_and_focus(
    editor: EditorController,
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "end")
            before = app.session.state()
            selected = app.cursor.path
            await search_commands(pilot, "Hide")
            await press(pilot, "escape")
            assert len(app.screen_stack) == 1
            assert app.tree_view.has_focus
            assert app.cursor.path == selected
            assert app.session.state() == before

    asyncio.run(journey())


@pytest.mark.parametrize("key", ["a", "v", "?"])
def test_palette_cannot_interrupt_an_editor_dialog(
    editor: EditorController, key: str
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, key)
            dialog = app.screen
            before = app.session.state()
            await press(pilot, "ctrl+p")
            assert app.screen is dialog
            assert app.session.state() == before
            await press(pilot, "escape")
            assert app.tree_view.has_focus

    asyncio.run(journey())


def test_palette_quit_keeps_the_existing_dirty_confirmation(
    editor: EditorController,
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "down", "h")
            before = app.session.state()
            assert editor.dirty
            await search_commands(pilot, "Quit")
            await press(pilot, "enter")
            assert isinstance(app.screen, ConfirmScreen)
            await press(pilot, "escape")
            assert app.is_running
            assert app.tree_view.has_focus
            assert app.session.state() == before

    asyncio.run(journey())


@pytest.mark.parametrize("loaded", [False, True])
def test_write_availability_matches_footer_and_palette(
    editor: EditorController, loaded: bool
) -> None:
    if loaded:
        destination = editor.state.root / "tree.md"
        write_document(editor.document(), destination, create=True)
        editor.adopt(editor.prepare_load(destination.name))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            footer = app.query_one(Footer)
            keys = {key.key for key in footer.query(FooterKey)}
            commands = list(app.get_system_commands(app.screen))
            assert "w" in keys
            assert any("Write" in command.title for command in commands)
            if loaded:
                clean_state = rendered_text(app.save_state)
                await press(pilot, "down", "h")
                assert editor.dirty
                before = destination.read_bytes()
                await search_commands(pilot, "Write")
                assert destination.read_bytes() == before
                await press(pilot, "enter")
                assert not editor.dirty
                assert destination.read_bytes() != before
                assert rendered_text(app.save_state) == clean_state
                assert app.tree_view.has_focus

    asyncio.run(journey())


def test_footer_preview_is_clickable_and_restores_tree_focus(
    editor: EditorController,
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(120, 30)) as pilot:
            await press(pilot, "end")
            selected = app.cursor.path
            preview_key = next(
                key for key in app.query_one(Footer).query(FooterKey) if key.key == "v"
            )
            assert await pilot.click(preview_key)
            await pilot.pause()
            assert isinstance(app.screen, PreviewScreen)
            await press(pilot, "escape")
            assert app.cursor.path == selected
            assert app.tree_view.has_focus

    asyncio.run(journey())


@pytest.mark.parametrize("loaded", [False, True])
@pytest.mark.parametrize("size", [(60, 16), (80, 24), (120, 30)])
def test_header_and_footer_actions_fit_a_small_terminal(
    editor: EditorController, loaded: bool, size: tuple[int, int]
) -> None:
    if loaded:
        destination = editor.state.root / "tree.md"
        write_document(editor.document(), destination, create=True)
        editor.adopt(editor.prepare_load(destination.name))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            assert_footer_actions_fit(app, loaded=loaded)
            assert app.save_state.region.right <= size[0]
            assert cell_len(rendered_text(app.save_state)) <= app.save_state.size.width
            assert app.tree_view.size.height >= len(app.tree_view.children)

    asyncio.run(journey())


def test_failed_write_retains_unsaved_header_state(editor: EditorController) -> None:
    destination = editor.state.root / "tree.md"
    write_document(editor.document(), destination, create=True)
    editor.adopt(editor.prepare_load(destination.name))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            saved_state = rendered_text(app.save_state)
            await press(pilot, "down", "h")
            unsaved_state = rendered_text(app.save_state)
            assert unsaved_state != saved_state
            external_edit = b"An external editor changed this document.\n"
            destination.write_bytes(external_edit)
            await search_commands(pilot, "Write")
            await press(pilot, "enter")
            assert editor.dirty
            assert rendered_text(app.save_state) == unsaved_state
            assert destination.read_bytes() == external_edit
            assert app.tree_view.has_focus
            assert app.status_widget.display

    asyncio.run(journey())


def test_palette_theme_selection_changes_only_appearance(
    editor: EditorController,
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "end")
            selected = app.cursor.path
            before = app.session.state()
            state = rendered_text(app.save_state)
            theme = next(name for name in app.available_themes if name != app.theme)
            await search_commands(pilot, "application theme")
            await press(pilot, "enter")
            assert isinstance(app.screen, CommandPalette)
            await press(pilot, *theme)
            await app.workers.wait_for_complete()
            await pilot.pause()
            await press(pilot, "enter")
            assert app.theme == theme
            assert len(app.screen_stack) == 1
            assert app.tree_view.has_focus
            assert app.cursor.path == selected
            assert app.session.state() == before
            assert rendered_text(app.save_state) == state

    asyncio.run(journey())


def test_header_menu_opens_commands_without_editing(editor: EditorController) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            before = app.session.state()
            assert await pilot.click("#title HeaderIcon")
            await pilot.pause()
            assert isinstance(app.screen, CommandPalette)
            await press(pilot, "escape")
            assert app.tree_view.has_focus
            assert app.session.state() == before

    asyncio.run(journey())


@pytest.mark.parametrize("loaded", [False, True])
def test_footer_reflows_during_resize_without_losing_actions(
    editor: EditorController, loaded: bool
) -> None:
    if loaded:
        destination = editor.state.root / "tree.md"
        write_document(editor.document(), destination, create=True)
        editor.adopt(editor.prepare_load(destination.name))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(120, 30)) as pilot:
            await press(pilot, "end")
            selected = app.cursor.path
            before = app.session.state()
            for width, height in ((60, 16), (80, 24), (120, 30)):
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                assert_footer_actions_fit(app, loaded=loaded)
                assert app.cursor.path == selected
                assert app.tree_view.has_focus
                assert app.session.state() == before

    asyncio.run(journey())


def test_footer_reveal_copy_and_export_use_existing_actions(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    copied: list[str] = []

    def copy(text: str, label: str) -> str:
        copied.append(text)
        return f"Copied {label}."

    async def journey() -> None:
        app = TreestampApp(editor)
        monkeypatch.setattr(app, "_copy_text", copy)
        async with app.run_test(size=(60, 16)) as pilot:
            await press(pilot, "end", "h")
            assert app.session.hidden
            output = editor.region_text()
            assert not app.session.show_hidden
            await click_footer_key(pilot, "H")
            assert app.session.show_hidden
            assert editor.region_text() == output
            await click_footer_key(pilot, "y")
            assert copied == [output]
            await click_footer_key(pilot, "e")
            assert isinstance(app.screen, SvgExportScreen)
            await press(pilot, "escape")
            assert app.tree_view.has_focus
            assert editor.region_text() == output

    asyncio.run(journey())


@pytest.mark.parametrize("source", ["new", "loaded", "updated"])
def test_opening_notice_is_transient_without_occupying_status_rows(
    editor: EditorController, repo: Repo, source: str
) -> None:
    if source != "new":
        destination = editor.state.root / "tree.md"
        write_document(editor.document(), destination, create=True)
        if source == "updated":
            repo.write("added-after-save")
            repo.add("added-after-save")
        editor.adopt(editor.prepare_load(destination.name))
    opening_status = editor.state.status

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            await pilot.pause()
            notifications = list(app._notifications)
            assert any(notice.message == opening_status for notice in notifications)
            assert all(notice.timeout > 0 for notice in notifications)
            assert not app.status_widget.display
            assert not rendered_text(app.status_widget)
            app.clear_notifications()
            await pilot.pause()
            assert not list(app._notifications)
            assert not app.status_widget.display
            assert app.tree_view.has_focus

    asyncio.run(journey())


def test_footer_names_outputs_and_changes_insert_to_save(
    editor: EditorController,
) -> None:
    from .tui_support import select_document

    (editor.state.root / "guide.md").write_bytes(b"# Guide\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            assert app.screen.active_bindings["w"].binding.description == "Insert"
            assert (
                next(
                    k for k in app.query_one(Footer).query(FooterKey) if k.key == "w"
                ).description
                == "Insert"
            )
            assert app.screen.active_bindings["y"].binding.description == "Copy MD"
            assert app.screen.active_bindings["p"].binding.description == "Print & exit"
            await press(pilot, "w")
            await select_document(pilot, "guide.md")
            await press(pilot, "enter")
            assert app.screen.active_bindings["w"].binding.description == "Save"
            assert (
                next(
                    k for k in app.query_one(Footer).query(FooterKey) if k.key == "w"
                ).description
                == "Save"
            )

    asyncio.run(journey())


def test_error_survives_navigation_and_an_earlier_success_timer(
    editor: EditorController,
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            app._set_status("Saved")
            app._set_status("Write failed: file changed", error=True)
            await press(pilot, "down")
            await pilot.pause(6.1)
            assert rendered_text(app.status_widget) == "Write failed: file changed"
            app._set_status("Saved")
            await pilot.pause(6.1)
            assert not app.status_widget.display

    asyncio.run(journey())


def test_opening_svg_warning_does_not_turn_later_success_into_error(
    editor: EditorController,
) -> None:
    editor.state.artifact_warnings = ("Unsupported style; using continuous",)
    editor.state.status = editor.state.artifact_warnings[0]
    editor.state.source_format = "svg"

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            assert app.status_widget.has_class("error")
            assert app._status_timer is None
            await press(pilot, "c")
            assert not app.status_widget.has_class("error")
            assert app._status_timer is not None

    asyncio.run(journey())
