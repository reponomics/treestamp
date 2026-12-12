"""Live SVG workflow seams; domain combinations are tested without the UI."""

from __future__ import annotations

import asyncio
from unittest.mock import Mock

import pytest
from textual.widgets import Button, Input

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
from .tui_support import press


@pytest.fixture
def editor(repo: Repo) -> EditorController:
    return make_editor(repo)


def test_keyboard_guided_export_stages_current_svg_and_inserts_image(
    repo: Repo,
) -> None:
    document = "README.md"
    original = "# Project\n\nDetails\n"
    repo.write(document, original)
    original_lines = repo.read_bytes(document).splitlines(keepends=True)
    (repo.path / "docs").mkdir()
    editor = make_editor(repo)
    svg = "docs/structure.svg"

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(60, 16)) as pilot:
            await press(pilot, "e", "tab", "space", "tab", "tab", "enter")
            assert isinstance(app.screen, SvgExportScreen)
            assert app.screen.query_one("#svg-action-step").display
            await press(pilot, "enter")
            assert app.screen.query_one(Input).has_focus
            await press(pilot, "end", "ctrl+u", *svg)
            assert app.screen.query_one(Input).value == svg
            await press(pilot, "enter")
            assert isinstance(app.screen, StageSvgScreen)
            first_saved = repo.read_bytes(svg)
            assert parse_artifact(first_saved).appearance.icons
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

            await pilot.resize_terminal(80, 24)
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
            assert inserted.startswith(b"".join(original_lines[:2]) + b"<picture>")
            assert f'src="{svg}"'.encode() in inserted
            assert inserted.endswith(original_lines[-1])

            await press(pilot, "t", "w")
            assert not editor.dirty
            assert parse_artifact(repo.read_bytes(svg)).document == editor.document()
            assert repo.read_bytes(document) == inserted

    asyncio.run(journey())


@pytest.fixture
def export(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> SvgExportScreen:
    """Exercise workflow callbacks without starting Textual's event loop."""
    screen = SvgExportScreen(editor, Mock(), on_saved=Mock())
    application = Mock()
    monkeypatch.setattr(SvgExportScreen, "app", property(lambda _: application))
    monkeypatch.setattr(screen, "dismiss", Mock())
    screen.publish(editor.prepare_svg_export("treestamp.svg"))
    application.reset_mock()
    return screen


@pytest.mark.parametrize("choice", [None, False, True])
def test_update_choice_controls_only_the_requested_operation(
    export: SvgExportScreen, repo: Repo, choice: bool | None
) -> None:
    first_saved = repo.read_bytes("treestamp.svg")
    export.after_update_choice(choice)
    target = export.app.push_screen.call_args.args[0]
    if choice is None:
        assert isinstance(target, StageSvgScreen)
        assert "treestamp.svg" not in repo.git("ls-files").splitlines()
    else:
        assert isinstance(target, AddImageScreen)
        assert repo.git_bytes("show", ":treestamp.svg") == repo.read_bytes(
            "treestamp.svg"
        )
    if choice:
        assert export.editor.state.session.entry("treestamp.svg") is not None
    else:
        assert repo.read_bytes("treestamp.svg") == first_saved
        assert export.editor.state.session.entry("treestamp.svg") is None


@pytest.mark.parametrize("choice", [False, True])
def test_stage_choice_connects_to_update_or_insertion(
    export: SvgExportScreen, repo: Repo, choice: bool
) -> None:
    export.after_stage_choice(choice)
    target = export.app.push_screen.call_args.args[0]
    assert isinstance(target, UpdateSvgScreen if choice else AddImageScreen)
    assert "treestamp.svg" not in repo.git("ls-files").splitlines()


@pytest.mark.parametrize("failure", ["status", "candidate", "update", "stage"])
@pytest.mark.parametrize("retry", [False, True])
def test_recovery_resumes_the_failed_step_without_republishing(
    export: SvgExportScreen,
    repo: Repo,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    retry: bool,
) -> None:
    from treestamp import tui_export

    operations = {
        "status": (tui_export, "repository_status", export.offer_staging),
        "candidate": (export.staging, "rendering_changes", export.check_tree_update),
        "update": (export.staging, "update_saved", export.update_and_stage),
        "stage": (export.staging, "stage", export.stage_saved),
    }
    owner, name, execute = operations[failure]
    saved = repo.read_bytes("treestamp.svg")
    with monkeypatch.context() as failure_patch:
        failure_patch.setattr(owner, name, Mock(side_effect=OSError("unavailable")))
        execute()
    recovery, respond = export.app.push_screen.call_args.args
    assert isinstance(recovery, SvgRecoveryScreen)
    assert repo.read_bytes("treestamp.svg") == saved
    assert "treestamp.svg" not in repo.git("ls-files").splitlines()

    respond(retry)

    target = export.app.push_screen.call_args.args[0]
    if not retry:
        assert isinstance(target, AddImageScreen)
        assert repo.read_bytes("treestamp.svg") == saved
        assert "treestamp.svg" not in repo.git("ls-files").splitlines()
    elif failure in ("update", "stage"):
        assert isinstance(target, AddImageScreen)
        assert repo.git_bytes("show", ":treestamp.svg") == repo.read_bytes(
            "treestamp.svg"
        )
        if failure == "stage":
            assert repo.read_bytes("treestamp.svg") == saved
    else:
        assert isinstance(
            target, StageSvgScreen if failure == "status" else UpdateSvgScreen
        )
        assert repo.read_bytes("treestamp.svg") == saved


@pytest.mark.parametrize("tracked", [False, True])
def test_post_save_offer_uses_existing_git_state(
    export: SvgExportScreen, repo: Repo, tracked: bool
) -> None:
    if tracked:
        repo.add("treestamp.svg")
    index = (repo.path / ".git/index").read_bytes()
    export.offer_staging()
    target = export.app.push_screen.call_args.args[0]
    assert isinstance(target, AddImageScreen if tracked else StageSvgScreen)
    assert (repo.path / ".git/index").read_bytes() == index


def test_invisible_tree_change_stages_without_an_update_question(
    export: SvgExportScreen, repo: Repo
) -> None:
    export.editor.state.session.hidden.add("treestamp.svg")
    export.check_tree_update()
    assert isinstance(export.app.push_screen.call_args.args[0], AddImageScreen)
    assert repo.git_bytes("show", ":treestamp.svg") == repo.read_bytes("treestamp.svg")


def test_optional_insertion_callbacks_preserve_the_saved_export(
    export: SvgExportScreen, repo: Repo
) -> None:
    repo.write("README.md", "# Project\n")
    saved = repo.read_bytes("treestamp.svg")
    export.after_save(True)
    assert isinstance(export.app.push_screen.call_args.args[0], InsertDocumentScreen)
    document = export.editor.insertion_destination("README.md")
    link = export.link_screen(document, untracked=True)
    assert isinstance(link, SvgLinkScreen)
    assert link.operation is export.operation
    export.after_insert(None)
    assert "Image not inserted" in export.dismiss.call_args.args[0]
    assert repo.read_bytes("treestamp.svg") == saved
    export.after_insert("inserted")
    assert "README.md" in export.dismiss.call_args.args[0]
    export.after_save(False)
    assert "Image not inserted" in export.dismiss.call_args.args[0]
    assert repo.read("README.md") == "# Project\n"


@pytest.mark.parametrize(
    ("action", "choice"),
    [("action_accept", True), ("action_decline", False), ("action_back", False)],
)
def test_decision_keyboard_actions_return_the_consent_choice(
    monkeypatch: pytest.MonkeyPatch, action: str, choice: bool
) -> None:
    screen = StageSvgScreen("Stage SVG?")
    monkeypatch.setattr(screen, "dismiss", Mock())
    getattr(screen, action)()
    screen.dismiss.assert_called_once_with(choice)
