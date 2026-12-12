"""Live SVG workflow seams; domain combinations are tested without the UI."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from unittest.mock import Mock

import pytest
from textual.widgets import Checkbox

from treestamp.artifacts import parse_artifact
from treestamp.editor import EditorController
from treestamp.tui import TreestampApp
from treestamp.tui_export import SvgExportScreen

from .conftest import Repo
from .test_editor import make_editor


@pytest.fixture
def editor(repo: Repo) -> EditorController:
    return make_editor(repo)


@pytest.mark.parametrize("initial_icons", [False, True])
def test_copy_from_action_choice_never_opens_destination_picker(
    repo: Repo,
    initial_icons: bool,
) -> None:
    from .test_editor_svg import load_svg

    editor = load_svg(repo)
    repo.write(
        "tree.svg",
        editor.svg_text(replace(editor.state.svg_appearance, icons=initial_icons)),
    )
    editor.adopt(editor.prepare_load("tree.svg"))
    baseline = editor.state.baseline
    appearance = editor.state.svg_appearance
    sent: list[str] = []
    results: list[str | None] = []
    original = editor.document()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            screen = SvgExportScreen(
                editor,
                lambda text, kind: sent.append(text) or "Copied",
                on_saved=app._notify_repository_state,
            )
            app.push_screen(screen, results.append)
            await pilot.pause()
            assert screen.query_one("#svg-theme-step").display
            assert not screen.query_one("#svg-action-step").display
            assert not screen.query_one("#svg-save-step").display
            assert screen.query_one("#svg-icons", Checkbox).value is initial_icons
            assert await pilot.click("#svg-icons")
            assert await pilot.click("#theme-light")
            assert await pilot.click("#svg-theme-next")
            await pilot.pause()
            assert screen.query_one("#svg-action-step").display
            assert not screen.query_one("#svg-save-step").display
            assert await pilot.click("#svg-export-copy")
            await pilot.pause()
            assert len(app.screen_stack) == 1
            assert results == ["SVG copied"]
            assert len(sent) == 1
            assert parse_artifact(sent[0].encode()).appearance == replace(
                appearance, theme="light", icons=not initial_icons
            )
            assert editor.document() == original
            assert editor.state.document_path == repo.path / "tree.svg"
            assert editor.state.baseline is baseline
            assert editor.state.svg_appearance == appearance
            assert not (repo.path / "treestamp.svg").exists()

    asyncio.run(journey())


@pytest.mark.parametrize("loaded", [False, True])
def test_publication_adopts_only_a_new_source(
    repo: Repo, monkeypatch: pytest.MonkeyPatch, loaded: bool
) -> None:
    from .test_editor_svg import load_svg

    controller = load_svg(repo) if loaded else make_editor(repo)
    baseline = controller.state.baseline
    source = controller.state.document_path
    screen = SvgExportScreen(controller, Mock(), on_saved=Mock())
    monkeypatch.setattr(screen, "offer_staging", Mock())
    monkeypatch.setattr(screen, "offer_insertion", Mock())
    screen.publish(controller.prepare_svg_export("copy.svg"))
    assert parse_artifact(repo.read_bytes("copy.svg")).document == controller.document()
    if loaded:
        assert controller.state.baseline is baseline
        assert controller.state.document_path == source
    else:
        assert controller.state.document_path == repo.path / "copy.svg"
        assert not controller.dirty
    # Replacement has a different consent boundary: staging must not be offered.
    from treestamp.artifacts import capture_export_destination

    screen.offer_staging.reset_mock()
    repo.write("replacement.svg", repo.read("copy.svg"))
    previous = capture_export_destination(
        repo.path / "replacement.svg", repository=repo.path
    )
    screen.publish(controller.prepare_svg_export("replacement.svg", expected=previous))
    screen.offer_staging.assert_not_called()
    screen.offer_insertion.assert_called_once_with()


def test_publication_failure_keeps_the_draft_and_destination(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    screen = SvgExportScreen(editor, Mock(), on_saved=Mock())
    monkeypatch.setattr(screen, "show_error", Mock())
    prepared = editor.prepare_svg_export("copy.svg")
    with monkeypatch.context() as failure:
        failure.setattr(
            "treestamp.tui_export.publish_write", Mock(side_effect=OSError("disk full"))
        )
        screen.publish(prepared)
    assert screen.saved is None
    assert editor.state.document_path is None
    assert not prepared.path.exists()
    assert "disk full" in screen.show_error.call_args.args[0]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Copied", "SVG copied"),
        ("Sent via terminal; paste to confirm", "Sent via terminal; paste to confirm"),
    ],
)
def test_copy_preserves_transport_result_without_adopting_a_source(
    editor: EditorController,
    monkeypatch: pytest.MonkeyPatch,
    message: str,
    expected: str,
) -> None:
    copy = Mock(return_value=message)
    screen = SvgExportScreen(editor, copy, on_saved=Mock())
    monkeypatch.setattr(screen, "dismiss", Mock())
    screen.copy()
    assert copy.call_args.args[0] == editor.svg_text()
    assert screen.dismiss.call_args.args[0] == expected
    assert editor.state.document_path is None


def test_copy_error_keeps_the_screen_available_for_save(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = Mock(side_effect=OSError("clipboard unavailable"))
    screen = SvgExportScreen(editor, copy, on_saved=Mock())
    error = Mock()
    monkeypatch.setattr(screen, "query_one", Mock(return_value=error))
    monkeypatch.setattr(screen, "dismiss", Mock())
    screen.copy()
    screen.dismiss.assert_not_called()
    assert error.display
    assert "clipboard unavailable" in error.update.call_args.args[0]


@pytest.mark.parametrize("initial", ["", "other/", "other/structure.svg"])
def test_selected_directory_keeps_the_filename_and_cursor_at_its_end(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch, initial: str
) -> None:
    field = Mock(value=initial)
    screen = SvgExportScreen(editor, Mock(), on_saved=Mock())
    monkeypatch.setattr(screen, "query_one", Mock(return_value=field))
    monkeypatch.setattr(screen, "update_destination", Mock())
    folder = editor.state.snapshot.repo / "images"
    screen.select_directory(folder)
    assert field.value == "images/" + initial.rsplit("/", 1)[-1]
    assert field.cursor_position == len(field.value)
    assert not field.select_on_focus


def test_uninspectable_source_has_no_suggested_destination(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "treestamp.tui_export.is_source_destination",
        Mock(side_effect=PermissionError()),
    )
    screen = SvgExportScreen(editor, Mock(), on_saved=Mock())
    assert screen.initial == ""


@pytest.mark.parametrize("accept", [None, False, True])
def test_existing_export_requires_consent_before_replacement(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch, accept: bool | None
) -> None:
    from textual.widgets import Input

    path = editor.state.snapshot.repo / "copy.svg"
    original = editor.svg_text().encode()
    path.write_bytes(original)
    editor.state.session.set_annotation("src/a", "new annotation")
    screen = SvgExportScreen(editor, Mock(), on_saved=Mock())
    application = Mock()
    monkeypatch.setattr(SvgExportScreen, "app", property(lambda _: application))
    monkeypatch.setattr(
        screen,
        "query_one",
        lambda widget: Mock(value=path.name) if widget is Input else Mock(error=""),
    )
    monkeypatch.setattr(screen, "show_error", Mock())
    monkeypatch.setattr(screen, "offer_insertion", Mock())
    screen.save()
    assert path.read_bytes() == original
    confirmation, respond = application.push_screen.call_args.args
    assert confirmation.path == path.name
    respond(accept)
    if accept:
        assert parse_artifact(path.read_bytes()).document == editor.document()
        assert path.read_bytes() != original
    else:
        assert path.read_bytes() == original
        assert screen.saved is None


def test_invalid_destination_is_reported_before_publication(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from textual.widgets import Input

    screen = SvgExportScreen(editor, Mock(), on_saved=Mock())
    monkeypatch.setattr(
        screen,
        "query_one",
        lambda widget: (
            Mock(value="missing/tree.svg") if widget is Input else Mock(error="")
        ),
    )
    monkeypatch.setattr(screen, "show_error", Mock())
    screen.save()
    assert screen.saved is None
    assert editor.state.document_path is None
    assert screen.show_error.called
    assert not (editor.state.snapshot.repo / "missing").exists()


def test_back_returns_through_export_steps_before_cancelling(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    screen = SvgExportScreen(editor, Mock(), on_saved=Mock())
    widgets = {
        name: Mock(display=name == "#svg-save-step")
        for name in ("#svg-save-step", "#svg-action-step", "#svg-theme-step")
    }
    monkeypatch.setattr(
        screen, "query_one", lambda selector, *args: widgets.get(selector, Mock())
    )
    monkeypatch.setattr(screen, "dismiss", Mock())
    screen.action_back()
    assert widgets["#svg-action-step"].display and not widgets["#svg-save-step"].display
    screen.action_back()
    assert (
        widgets["#svg-theme-step"].display and not widgets["#svg-action-step"].display
    )
    screen.dismiss.assert_not_called()
    screen.action_back()
    screen.dismiss.assert_called_once_with(None)
