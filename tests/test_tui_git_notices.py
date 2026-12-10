"""Untracked artifacts can be selected, saved and loaded with informative notices."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from textual.widgets import Button, DirectoryTree, Static

from treestamp.cli_inputs import read_source
from treestamp.document import write_document
from treestamp.editor import EditorController
from treestamp.errors import GitEnvironmentError, MarkerError
from treestamp.git_status import STRUCTURAL_CHANGES_NOTICE, UNTRACKED_DOCUMENT_NOTICE
from treestamp.gitio import capture_snapshot
from treestamp.model import Settings
from treestamp.tui import TreestampApp
from treestamp.tui_insert import InsertDocumentScreen, InsertLineScreen

from .conftest import Repo
from .test_editor import make_editor
from .tui_support import open_export, press, rendered_text, select_document


@pytest.fixture
def editor(repo: Repo) -> EditorController:
    return make_editor(repo)


@pytest.mark.parametrize("format", ["markdown", "svg"])
def test_untracked_artifact_loads_and_writes_with_notice(
    repo: Repo, editor: EditorController, format: str
) -> None:
    filename = "draft.svg" if format == "svg" else "draft.md"
    if format == "svg":
        repo.write(filename, editor.svg_text())
    else:
        write_document(editor.document(), repo.path / filename, create=True)
    index = (repo.path / ".git/index").read_bytes()
    loaded = read_source(filename).editor()
    assert loaded.state.document_path == repo.path / filename

    async def journey() -> None:
        app = TreestampApp(loaded)
        async with app.run_test(notifications=True) as pilot:
            notices = list(app._notifications)
            assert any(
                n.message == UNTRACKED_DOCUMENT_NOTICE and n.title == filename
                for n in notices
            )
            assert any(n.message == STRUCTURAL_CHANGES_NOTICE for n in notices)
            await press(pilot, "t", "w")
            assert not loaded.dirty
            assert read_source(filename).document.settings.attribution
            assert (
                sum(n.message == UNTRACKED_DOCUMENT_NOTICE for n in app._notifications)
                == 1
            )
            assert (repo.path / ".git/index").read_bytes() == index

    asyncio.run(journey())


def test_tracked_content_edits_do_not_emit_git_notices(
    repo: Repo, editor: EditorController
) -> None:
    write_document(editor.document(), repo.path / "guide.md", create=True)
    repo.add("guide.md")
    repo.write("guide.md", "Extra prose\n\n" + repo.read("guide.md"))
    editor.adopt(editor.prepare_load("guide.md"))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            await pilot.pause()
            messages = {notice.message for notice in app._notifications}
            assert UNTRACKED_DOCUMENT_NOTICE not in messages
            assert STRUCTURAL_CHANGES_NOTICE not in messages

    asyncio.run(journey())


def test_deleted_tracked_file_stays_in_tree_but_not_picker(
    repo: Repo, editor: EditorController
) -> None:
    path = repo.path / "readme"
    path.unlink()
    assert "readme" in {node.path for node in editor.state.snapshot.tree.walk()}

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            assert any(
                n.message == STRUCTURAL_CHANGES_NOTICE for n in app._notifications
            )
            await press(pilot, "w")
            tree = app.screen.query_one(DirectoryTree)
            await pilot.pause()
            assert all(
                child.data and child.data.path != path for child in tree.root.children
            )
            assert isinstance(app.screen, InsertDocumentScreen)
            app.screen.choose(path)
            await pilot.pause()
            assert "does not exist" in rendered_text(
                app.screen.query_one("#insert-document-error", Static)
            )
            assert not path.exists()
            assert editor.state.document_path is None

    asyncio.run(journey())


def test_picker_filters_ignored_directories_but_keeps_tracked_children(
    repo: Repo, editor: EditorController
) -> None:
    repo.write(".gitignore", "ignored/\ntracked-dir/\n*.tmp\n")
    repo.write("ignored/cache.md")
    repo.write("discard.tmp")
    tracked = repo.write("tracked-dir/guide.md")
    repo.git("add", "-f", "tracked-dir/guide.md")
    repo.write("tracked-dir/hidden.md")
    untracked = repo.write("draft.md", "# Draft\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "w")
            tree = app.screen.query_one(DirectoryTree)
            await pilot.pause()
            visible = {
                child.data.path.name for child in tree.root.children if child.data
            }
            assert {"draft.md", "tracked-dir"} <= visible
            assert not {"ignored", "discard.tmp", ".git"} & visible
            directory = next(
                c
                for c in tree.root.children
                if c.data and c.data.path.name == "tracked-dir"
            )
            directory.expand()
            await pilot.pause()
            assert {c.data.path for c in directory.children if c.data} == {tracked}
            await select_document(pilot, untracked.name)
            assert isinstance(app.screen, InsertLineScreen)
            assert (
                rendered_text(app.screen.query_one("#insert-tracking-notice", Static))
                == UNTRACKED_DOCUMENT_NOTICE
            )
            await press(pilot, "enter")
            assert read_source(untracked.name).document is not None
            assert editor.state.document_path == untracked

    asyncio.run(journey())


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


def test_untracked_svg_save_emits_document_notice(
    repo: Repo, editor: EditorController
) -> None:
    repo.write("guide.md", "# Notes\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            await open_export(pilot)
            await press(pilot, "enter", "n", "y")
            await select_document(pilot, "guide.md")
            await press(pilot, "enter", "enter")
            assert editor.state.source_format == "svg"
            assert any(
                n.message == UNTRACKED_DOCUMENT_NOTICE and n.title == "treestamp.svg"
                for n in app._notifications
            )

    asyncio.run(journey())


def test_status_failure_does_not_crash_editor_or_expose_ignored_files(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import tui, tui_insert

    def fail(*args: object) -> None:
        raise GitEnvironmentError("status unavailable")

    monkeypatch.setattr(tui, "repository_status", fail)
    monkeypatch.setattr(tui_insert, "repository_status", fail)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            assert any(
                "Cannot inspect Git status" in n.message for n in app._notifications
            )
            await press(pilot, "w")
            assert "Cannot read Git file visibility" in rendered_text(
                app.screen.query_one("#insert-document-error", Static)
            )
            await press(pilot, "escape")
            assert app.tree_view.has_focus

    asyncio.run(journey())


def test_structural_notice_uses_selected_root(repo: Repo) -> None:
    repo.write("src/main.py")
    repo.add(".")
    repo.write("untracked.md")
    editor = EditorController(capture_snapshot(repo.path / "src"), Settings(root="src"))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            await pilot.pause()
            assert all(
                n.message != STRUCTURAL_CHANGES_NOTICE for n in app._notifications
            )

    asyncio.run(journey())


def test_standalone_svg_save_notifies_and_adopts_for_new_tree(
    editor: EditorController,
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            await open_export(pilot)
            await press(pilot, "enter", "n", "n")
            assert (
                editor.state.document_path
                == editor.state.snapshot.repo / "treestamp.svg"
            )
            assert (
                sum(
                    n.message == UNTRACKED_DOCUMENT_NOTICE
                    and n.title == "treestamp.svg"
                    for n in app._notifications
                )
                == 1
            )

    asyncio.run(journey())


def test_untracked_destinations_outside_tree_root_do_not_emit_tree_notice(
    repo: Repo,
) -> None:
    repo.write("src/main.py")
    repo.add(".")
    repo.write("guide.md", "# Guide\n")
    editor = EditorController(capture_snapshot(repo.path / "src"), Settings(root="src"))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            await open_export(pilot)
            await press(pilot, "enter", "n", "y")
            assert not any(
                n.message == UNTRACKED_DOCUMENT_NOTICE for n in app._notifications
            )
            await select_document(pilot, "guide.md")
            await press(pilot, "enter")
            assert isinstance(app.screen, InsertLineScreen)
            assert not list(app.screen.query("#insert-tracking-notice"))

    asyncio.run(journey())


@pytest.mark.parametrize("standalone", [False, True])
def test_updated_svg_with_failed_staging_does_not_claim_path_is_absent(
    repo: Repo,
    editor: EditorController,
    monkeypatch: pytest.MonkeyPatch,
    standalone: bool,
) -> None:
    from treestamp.svg_staging import SvgStaging
    from treestamp.tui_export import SvgExportScreen

    def fail(self: SvgStaging) -> None:
        raise GitEnvironmentError("index locked")

    monkeypatch.setattr(SvgStaging, "stage", fail)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(notifications=True) as pilot:
            if standalone:
                app.push_screen(SvgExportScreen(editor, lambda *_: "SVG copied"))
                await pilot.pause()
                await pilot.click("#svg-theme-next")
                await pilot.pause()
                await pilot.click("#svg-action-save")
                await pilot.pause()
            else:
                await open_export(pilot)
            await press(pilot, "enter", "y", "y", "n", "n")
            assert editor.state.session.entry("treestamp.svg") is not None
            assert "treestamp.svg" not in repo.git("ls-files").splitlines()
            assert not any(
                n.message == UNTRACKED_DOCUMENT_NOTICE and n.title == "treestamp.svg"
                for n in app._notifications
            )

    asyncio.run(journey())


@pytest.mark.parametrize("theme", ["textual-dark", "textual-light"])
def test_flow_controls_remain_clickable_without_losing_notifications(
    editor: EditorController, theme: str
) -> None:
    message = uuid4().hex

    async def journey() -> None:
        app = TreestampApp(editor)
        app.theme = theme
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
