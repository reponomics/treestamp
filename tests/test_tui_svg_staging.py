"""SVG staging decisions and recovery retain saved work and unrelated index entries."""

from __future__ import annotations

import asyncio

import pytest
from textual.widgets import Button, Input, Static

from treestamp.artifacts import parse_artifact
from treestamp.editor import EditorController
from treestamp.tui import TreestampApp
from treestamp.tui_export import SvgExportScreen
from treestamp.tui_export_steps import (
    AddImageScreen,
    StageSvgScreen,
    SvgRecoveryScreen,
    UpdateSvgScreen,
)
from treestamp.tui_insert import InsertDocumentScreen, InsertLineScreen
from treestamp.tui_svg_link import SvgLinkScreen

from .conftest import Repo
from .test_editor import make_editor
from .tui_support import open_export, press, rendered_text


@pytest.fixture
def editor(repo: Repo) -> EditorController:
    return make_editor(repo)


@pytest.mark.parametrize("update", [True, False])
def test_staging_choice_preserves_edits_and_ignores_unrelated_index_changes(
    repo: Repo, editor: EditorController, update: bool
) -> None:
    editor.state.session.set_annotation("src/a", "Keep this note")
    editor.state.session.hide("src/b")
    original = editor.document()
    repo.write("unrelated.txt", "Staged after the snapshot\n")
    repo.add("unrelated.txt")
    unrelated = repo.git("rev-parse", ":unrelated.txt")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            await press(pilot, "enter")
            assert isinstance(app.screen, StageSvgScreen)
            assert "does not create a commit" in rendered_text(
                app.screen.query_one("#confirmation", Static)
            )
            first_saved = repo.read_bytes("treestamp.svg")
            await press(pilot, "y")
            assert isinstance(app.screen, UpdateSvgScreen)
            for button in app.screen.query(Button):
                assert button.region.intersection(app.screen.region) == button.region
            await press(pilot, "y" if update else "n")
            assert isinstance(app.screen, AddImageScreen)
            assert repo.git_bytes("show", ":treestamp.svg") == repo.read_bytes(
                "treestamp.svg"
            )
            assert repo.git("rev-parse", ":unrelated.txt") == unrelated
            assert "unrelated.txt" not in editor.preview()
            assert "Keep this note" in editor.preview()
            assert "src/b" in editor.document().hidden
            if update:
                assert "treestamp.svg" in editor.preview()
                assert repo.read_bytes("treestamp.svg") != first_saved
                assert (
                    parse_artifact(repo.read_bytes("treestamp.svg")).document
                    == editor.document()
                )
            else:
                assert editor.document() == original
                assert repo.read_bytes("treestamp.svg") == first_saved
            await press(pilot, "n")
            assert len(app.screen_stack) == 1
            assert "staged" in rendered_text(app.status_widget).lower()

    asyncio.run(journey())


@pytest.mark.parametrize("tracked", [True, False])
def test_replacing_svg_skips_staging_and_preserves_index(
    repo: Repo, editor: EditorController, tracked: bool
) -> None:
    repo.write("copy.svg", "<svg/>\n")
    if tracked:
        repo.add("copy.svg")
    index = (repo.path / ".git/index").read_bytes()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            app.screen.query_one(Input).value = "copy.svg"
            await press(pilot, "enter", "y")
            assert isinstance(app.screen, AddImageScreen)
            assert (repo.path / ".git/index").read_bytes() == index
            await press(pilot, "n")
            assert len(app.screen_stack) == 1

    asyncio.run(journey())


def test_staged_updated_svg_survives_cancelled_document_insertion(
    repo: Repo, editor: EditorController
) -> None:
    repo.write("README.md", "Original\n")
    repo.add("README.md")
    indexed_document = repo.git_bytes("show", ":README.md")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            await press(pilot, "enter", "y", "y")
            assert isinstance(app.screen, AddImageScreen)
            saved = repo.read_bytes("treestamp.svg")
            updated = editor.document()
            await press(pilot, "y")
            assert isinstance(app.screen, InsertDocumentScreen)
            await press(pilot, "escape")
            assert len(app.screen_stack) == 1
            assert editor.document() == updated
            assert repo.read_bytes("treestamp.svg") == saved
            assert repo.git_bytes("show", ":treestamp.svg") == saved
            assert repo.git_bytes("show", ":README.md") == indexed_document
            assert repo.read("README.md") == "Original\n"
            assert "staged" in rendered_text(app.status_widget).lower()

    asyncio.run(journey())


@pytest.mark.parametrize("size", [(60, 16), (80, 24)])
def test_keyboard_guided_export_stages_current_svg_and_inserts_image(
    repo: Repo, size: tuple[int, int]
) -> None:
    document = "README.md"
    original = "# Project\n\nDetails\n"
    repo.write(document, original)
    (repo.path / "docs").mkdir()
    editor = make_editor(repo)
    svg = "docs/structure.svg"

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=size) as pilot:
            await press(pilot, "e", "tab", "tab", "enter")
            assert isinstance(app.screen, SvgExportScreen)
            assert app.screen.query_one("#svg-action-step").display
            await press(pilot, "enter")
            assert app.screen.query_one(Input).has_focus
            await press(pilot, "end", "ctrl+u", *svg)
            assert app.screen.query_one(Input).value == svg
            await press(pilot, "enter")
            assert isinstance(app.screen, StageSvgScreen)
            first_saved = repo.read_bytes(svg)
            draft = editor.document()
            await press(pilot, "enter")
            assert isinstance(app.screen, UpdateSvgScreen)

            await press(pilot, "escape")
            assert isinstance(app.screen, StageSvgScreen)
            assert svg not in repo.git("ls-files").splitlines()
            assert repo.read_bytes(svg) == first_saved
            assert editor.document() == draft

            await press(pilot, "enter", "enter")
            assert isinstance(app.screen, AddImageScreen)
            assert app.screen.query_one("#svg-add-yes", Button).has_focus
            saved = repo.read_bytes(svg)
            assert parse_artifact(saved).document == editor.document()
            assert repo.git_bytes("show", f":{svg}") == saved
            assert editor.state.session.entry(svg) is not None

            await press(pilot, "enter")
            assert isinstance(app.screen, InsertDocumentScreen)
            assert app.screen.query_one(Input).value == document
            await press(pilot, "enter")
            assert isinstance(app.screen, SvgLinkScreen)
            await press(pilot, "enter")
            assert isinstance(app.screen, InsertLineScreen)
            await press(pilot, "down", "down", "enter")

            assert len(app.screen_stack) == 1
            assert editor.state.document_path == repo.path / svg
            assert editor.state.source_format == "svg"
            assert not editor.dirty
            assert repo.read_bytes(svg) == saved
            assert repo.git_bytes("show", f":{svg}") == saved
            assert repo.git_bytes("show", f":{document}") == original.encode()
            inserted = repo.read_bytes(document)
            assert inserted.startswith(b"# Project\n\n<picture>")
            assert f'src="{svg}"'.encode() in inserted
            assert inserted.endswith(b"Details\n")

            await press(pilot, "t", "w")
            assert not editor.dirty
            assert parse_artifact(repo.read_bytes(svg)).document == editor.document()
            assert repo.read_bytes(document) == inserted

    asyncio.run(journey())


@pytest.mark.parametrize("update", [True, False])
def test_external_svg_change_stops_staging_without_overwriting(
    repo: Repo, editor: EditorController, update: bool
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            await press(pilot, "enter", "y")
            assert isinstance(app.screen, UpdateSvgScreen)
            repo.write("treestamp.svg", "Externally changed\n")
            before = editor.document()
            await press(pilot, "y" if update else "n")
            assert isinstance(app.screen, SvgRecoveryScreen)
            text = rendered_text(app.screen.query_one("#confirmation", Static))
            assert "changed" in text.lower()
            assert repo.read("treestamp.svg") == "Externally changed\n"
            assert "treestamp.svg" not in repo.git("ls-files").splitlines()
            assert editor.document() == before
            await press(pilot, "n")
            assert isinstance(app.screen, AddImageScreen)
            await press(pilot, "n")
            assert len(app.screen_stack) == 1

    asyncio.run(journey())


@pytest.mark.parametrize("retry", [True, False])
def test_failed_update_preserves_first_save_and_draft_until_retry(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch, retry: bool
) -> None:
    from treestamp import svg_staging

    publish = svg_staging.publish_write

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("disk unavailable")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            await press(pilot, "enter", "y")
            assert isinstance(app.screen, UpdateSvgScreen)
            saved = repo.read_bytes("treestamp.svg")
            before = editor.document()
            monkeypatch.setattr(svg_staging, "publish_write", fail)
            await press(pilot, "y")
            assert isinstance(app.screen, SvgRecoveryScreen)
            message = rendered_text(app.screen.query_one("#confirmation", Static))
            assert "disk unavailable" in message
            assert "stag" in message.lower()
            assert repo.read_bytes("treestamp.svg") == saved
            assert editor.document() == before
            assert "treestamp.svg" not in repo.git("ls-files").splitlines()
            monkeypatch.setattr(svg_staging, "publish_write", publish)
            await press(pilot, "y" if retry else "n")
            assert isinstance(app.screen, AddImageScreen)
            if retry:
                assert "treestamp.svg" in editor.preview()
                assert repo.git_bytes("show", ":treestamp.svg") == repo.read_bytes(
                    "treestamp.svg"
                )
            else:
                assert repo.read_bytes("treestamp.svg") == saved
                assert editor.document() == before
                assert "treestamp.svg" not in repo.git("ls-files").splitlines()
            await press(pilot, "n")
            assert len(app.screen_stack) == 1

    asyncio.run(journey())


@pytest.mark.parametrize("retry", [True, False])
def test_failed_staging_retains_update_and_can_retry_without_resaving(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch, retry: bool
) -> None:
    from treestamp.errors import GitEnvironmentError
    from treestamp.svg_staging import SvgStaging

    stage = SvgStaging.stage

    def fail(self: SvgStaging) -> None:
        raise GitEnvironmentError("index is locked")

    monkeypatch.setattr(SvgStaging, "stage", fail)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            await press(pilot, "enter", "y", "y")
            assert isinstance(app.screen, SvgRecoveryScreen)
            message = rendered_text(app.screen.query_one("#confirmation", Static))
            assert "SVG saved, but staging failed" in message
            assert "index is locked" in message
            assert "treestamp.svg" in editor.preview()
            saved = repo.read_bytes("treestamp.svg")
            modified = (repo.path / "treestamp.svg").stat().st_mtime_ns
            assert parse_artifact(saved).document == editor.document()
            assert "treestamp.svg" not in repo.git("ls-files").splitlines()
            monkeypatch.setattr(SvgStaging, "stage", stage)
            await press(pilot, "y" if retry else "n")
            assert isinstance(app.screen, AddImageScreen)
            assert repo.read_bytes("treestamp.svg") == saved
            assert (repo.path / "treestamp.svg").stat().st_mtime_ns == modified
            if retry:
                assert repo.git_bytes("show", ":treestamp.svg") == saved
            else:
                assert "treestamp.svg" not in repo.git("ls-files").splitlines()
            await press(pilot, "n")
            assert len(app.screen_stack) == 1

    asyncio.run(journey())


@pytest.mark.parametrize(
    "visibility", ["hidden", "collapsed-no-counts", "collapsed-counts"]
)
def test_update_question_depends_on_visible_rendering_change(
    repo: Repo, editor: EditorController, visibility: str
) -> None:
    from dataclasses import replace

    if visibility == "hidden":
        editor.state.session.hide("src")
    else:
        editor.state.session.collapse("src")
        editor.state.session.settings = replace(
            editor.state.session.settings, show_counts=visibility == "collapsed-counts"
        )
    before = editor.document()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            screen = app.screen
            assert isinstance(screen, SvgExportScreen)
            screen.query_one(Input).value = "src/treestamp.svg"
            await press(pilot, "enter", "y")
            if visibility == "collapsed-counts":
                assert isinstance(app.screen, UpdateSvgScreen)
                await press(pilot, "y")
                assert editor.document() != before
            else:
                assert editor.document() == before
            assert isinstance(app.screen, AddImageScreen)
            assert repo.git_bytes("show", ":src/treestamp.svg") == repo.read_bytes(
                "src/treestamp.svg"
            )
            await press(pilot, "n")
            assert len(app.screen_stack) == 1

    asyncio.run(journey())


def test_long_export_path_and_errors_keep_actions_visible_in_small_terminal(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import tui_export
    from treestamp.errors import GitEnvironmentError
    from treestamp.svg_staging import SvgStaging

    directory = (
        repo.path / ("nested-documentation-" + "a" * 60) / ("assets-" + "b" * 60)
    )
    directory.mkdir(parents=True)
    filename = "project-structure-" + "c" * 70 + ".svg"
    saved_path = directory / filename
    publish = tui_export.publish_write
    reason = "permission denied for export destination " * 30

    def save_failure(*args: object, **kwargs: object) -> None:
        raise OSError(reason)

    def stage_failure(self: SvgStaging) -> None:
        raise GitEnvironmentError(reason)

    def controls_inside_panel(
        screen: SvgExportScreen | StageSvgScreen | AddImageScreen,
        panel_selector: str,
        *selectors: str,
    ) -> None:
        panel = screen.query_one(panel_selector)
        for selector in selectors:
            button = screen.query_one(selector, Button)
            assert button.region.width > 0 and button.region.height > 0
            assert button.region.intersection(panel.content_region) == button.region

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(60, 16)) as pilot:
            await open_export(pilot)
            screen = app.screen
            assert isinstance(screen, SvgExportScreen)
            relative_path = saved_path.relative_to(repo.path).as_posix()
            screen.query_one(Input).value = relative_path
            await pilot.pause()
            monkeypatch.setattr(tui_export, "publish_write", save_failure)
            assert await pilot.click("#svg-export-save")
            await pilot.pause()
            assert reason in rendered_text(
                screen.query_one("#svg-export-error", Static)
            )
            controls_inside_panel(
                screen,
                "#svg-export-panel",
                "#svg-export-save",
                "#svg-export-back",
                "#svg-export-cancel",
            )
            assert await pilot.click("#svg-export-back")
            await pilot.pause()
            assert screen.query_one("#svg-action-step").display
            assert not saved_path.exists()
            monkeypatch.setattr(tui_export, "publish_write", publish)
            assert await pilot.click("#svg-action-save")
            await pilot.pause()
            assert screen.query_one(Input).value == relative_path
            assert await pilot.click("#svg-export-save")
            await pilot.pause()
            assert isinstance(app.screen, StageSvgScreen)
            controls_inside_panel(
                app.screen, ".confirm-panel", "#confirm-yes", "#confirm-no"
            )
            monkeypatch.setattr(SvgStaging, "stage", stage_failure)
            assert await pilot.click("#confirm-yes")
            await pilot.pause()
            assert isinstance(app.screen, UpdateSvgScreen)
            assert await pilot.click("#confirm-no")
            await pilot.pause()
            assert isinstance(app.screen, SvgRecoveryScreen)
            assert rendered_text(
                app.screen.query_one("#confirmation", Static)
            ).startswith("SVG saved, but staging failed")
            controls_inside_panel(
                app.screen, ".confirm-panel", "#confirm-yes", "#confirm-no"
            )
            assert await pilot.click("#confirm-no")
            await pilot.pause()
            assert isinstance(app.screen, AddImageScreen)
            controls_inside_panel(
                app.screen, ".confirm-panel", "#svg-add-yes", "#svg-add-no"
            )
            assert await pilot.click("#svg-add-no")
            await pilot.pause()
            assert len(app.screen_stack) == 1
            assert saved_path.exists()
            assert (
                saved_path.relative_to(repo.path).as_posix()
                not in repo.git("ls-files").splitlines()
            )

    asyncio.run(journey())


@pytest.mark.parametrize("failure", ["status", "candidate"])
@pytest.mark.parametrize("retry", [True, False])
def test_post_save_preparation_failure_can_retry_or_continue(
    repo: Repo,
    editor: EditorController,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    retry: bool,
) -> None:
    from treestamp import tui_export
    from treestamp.errors import GitEnvironmentError
    from treestamp.svg_staging import SvgStaging

    status = tui_export.repository_status
    rendering_changes = SvgStaging.rendering_changes

    def fail(*args: object, **kwargs: object) -> None:
        raise GitEnvironmentError("temporary preparation failure")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            # Visibility has already loaded: this failure occurs after publication.
            if failure == "status":
                monkeypatch.setattr(tui_export, "repository_status", fail)
            else:
                monkeypatch.setattr(SvgStaging, "rendering_changes", fail)
            await press(pilot, "enter")
            if failure == "candidate":
                assert isinstance(app.screen, StageSvgScreen)
                await press(pilot, "y")
            assert isinstance(app.screen, SvgRecoveryScreen)
            message = rendered_text(app.screen.query_one("#confirmation", Static))
            assert "temporary preparation failure" in message
            assert "Staging has not occurred" in message
            saved = repo.read_bytes("treestamp.svg")
            original = editor.document()
            assert "treestamp.svg" not in repo.git("ls-files").splitlines()
            monkeypatch.setattr(tui_export, "repository_status", status)
            monkeypatch.setattr(SvgStaging, "rendering_changes", rendering_changes)
            await press(pilot, "y" if retry else "n")
            if retry:
                if failure == "status":
                    assert isinstance(app.screen, StageSvgScreen)
                    await press(pilot, "y")
                assert isinstance(app.screen, UpdateSvgScreen)
                await press(pilot, "n")
                assert repo.git_bytes("show", ":treestamp.svg") == saved
            else:
                assert "treestamp.svg" not in repo.git("ls-files").splitlines()
            assert isinstance(app.screen, AddImageScreen)
            assert repo.read_bytes("treestamp.svg") == saved
            assert editor.document() == original
            await press(pilot, "n")
            assert len(app.screen_stack) == 1

    asyncio.run(journey())


def test_recreating_missing_tracked_svg_skips_staging_and_preserves_index(
    repo: Repo, editor: EditorController
) -> None:
    path = repo.write("missing.svg", "<svg/>\n")
    repo.add("missing.svg")
    index = (repo.path / ".git/index").read_bytes()
    path.unlink()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            app.screen.query_one(Input).value = "missing.svg"
            await press(pilot, "enter")
            assert isinstance(app.screen, AddImageScreen)
            assert path.exists()
            assert (repo.path / ".git/index").read_bytes() == index
            assert repo.git_bytes("show", ":missing.svg") == b"<svg/>\n"
            assert parse_artifact(path.read_bytes()).document == editor.document()
            await press(pilot, "n")
            assert len(app.screen_stack) == 1

    asyncio.run(journey())
