"""Notification policy uses direct calls; one journey checks the toast overlay."""

from __future__ import annotations

import asyncio
from unittest.mock import Mock
from uuid import uuid4

import pytest
from textual.widgets import Button

from treestamp.cli_inputs import read_source
from treestamp.document import publish_write, write_document
from treestamp.editor import EditorController
from treestamp.errors import GitEnvironmentError, MarkerError
from treestamp.git_status import STRUCTURAL_CHANGES_NOTICE, UNTRACKED_DOCUMENT_NOTICE
from treestamp.gitio import capture_snapshot
from treestamp.model import Settings
from treestamp.svg_staging import SvgStaging
from treestamp.tui import TreestampApp

from .conftest import Repo
from .test_editor import make_editor
from .tui_support import press


@pytest.fixture
def editor(repo: Repo) -> EditorController:
    return make_editor(repo)


@pytest.mark.parametrize("format", ["markdown", "svg"])
def test_untracked_notice_is_deduplicated_and_cleared_after_staging(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch, format: str
) -> None:
    filename = "draft.svg" if format == "svg" else "draft.md"
    repo.write(filename, editor.svg_text() if format == "svg" else editor.region_text())
    loaded = read_source(filename).editor()
    app = TreestampApp(loaded)
    notify = Mock()
    monkeypatch.setattr(app, "notify", notify)
    app._notify_repository_state(include_tree=True)
    messages = [call.args[0] for call in notify.call_args_list]
    assert STRUCTURAL_CHANGES_NOTICE in messages
    assert UNTRACKED_DOCUMENT_NOTICE in messages
    notify.reset_mock()
    app._notify_repository_state()
    notify.assert_not_called()
    repo.add(filename)
    app._notify_repository_state()
    notify.assert_not_called()
    assert not app._notified_untracked


def test_updated_svg_is_captured_even_if_staging_fails(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = publish_write(editor.prepare_svg_export("tree.svg"))
    editor.accept_svg_save(saved)
    operation = SvgStaging(editor, saved, editor.state.svg_appearance)
    operation.update_saved()
    app = TreestampApp(editor)
    notify = Mock()
    monkeypatch.setattr(app, "notify", notify)
    app._notify_repository_state()
    notify.assert_not_called()


def test_notices_are_scoped_to_tree_and_git_failures_are_reported(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.write("src/main.py")
    repo.add(".")
    repo.write("guide.md", "# Guide\n")
    editor = EditorController(capture_snapshot(repo.path / "src"), Settings(root="src"))
    saved = publish_write(editor.prepare_svg_export("tree.svg"))
    editor.accept_svg_save(saved)
    app = TreestampApp(editor)
    notify = Mock()
    monkeypatch.setattr(app, "notify", notify)
    app._notify_repository_state(include_tree=True)
    notify.assert_not_called()
    monkeypatch.setattr(
        "treestamp.tui.repository_status",
        Mock(side_effect=GitEnvironmentError("unavailable")),
    )
    app._notify_repository_state()
    assert "unavailable" in notify.call_args.args[0]


def test_explicit_ignored_document_remains_loadable(
    repo: Repo, editor: EditorController
) -> None:
    repo.write(".gitignore", "private/\n")
    repo.write("private/guide.md", "# Notes\n")
    previous = editor.insertion_destination("private/guide.md")
    editor.insert(previous, 1)
    loaded = read_source("private/guide.md").editor()
    assert loaded.document() == editor.document()


@pytest.mark.parametrize("when", ["selection", "loaded"])
def test_disappearing_document_is_not_recreated(
    repo: Repo, editor: EditorController, when: str
) -> None:
    path = repo.write("guide.md", "# Notes\n")
    if when == "loaded":
        write_document(editor.document(), repo.path / "loaded.md", create=True)
        path = repo.path / "loaded.md"
        editor.adopt(editor.prepare_load(path.name))
    repo.add(path.name)
    previous = editor.insertion_destination(path.name)
    editor.state.session.set_annotation("readme", "Keep this")
    draft = editor.state.session.state()
    path.unlink()
    with pytest.raises((MarkerError, OSError)):
        if when == "loaded":
            editor.write(path.name)
        else:
            editor.insert(previous, 0)
    assert not path.exists()
    assert editor.state.session.state() == draft


def test_flow_controls_remain_clickable_without_losing_notifications(
    editor: EditorController,
) -> None:
    message = uuid4().hex

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            app.notify(message, timeout=60)
            await pilot.pause()
            await press(pilot, "e")
            primary = app.screen.query_one("#svg-theme-next", Button)
            secondary = app.screen.query_one("#svg-theme-cancel", Button)
            panel = app.screen.query_one("#svg-export-panel")
            assert secondary.styles.background != panel.styles.background
            assert primary.styles.background != secondary.styles.background
            assert await pilot.click("#svg-theme-next")
            await pilot.pause()
            await press(pilot, "escape", "escape")
            assert len(app.screen_stack) == 1
            assert any(notice.message == message for notice in app._notifications)

    asyncio.run(journey())
