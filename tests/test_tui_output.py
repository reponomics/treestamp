"""Editor output, clipboard delivery, and transactional document writes."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys

import pytest
from textual.widgets import TextArea

from treestamp.document import ATTRIBUTION, parse_document, write_document
from treestamp.editor import EditorController
from treestamp.tui import TreestampApp
from treestamp.tui_dialogs import PromptScreen

from .tui_support import editor_fixture as editor_fixture
from .tui_support import press, prompt, rendered_text


def test_loaded_write_collapse_and_restore_preserve_transient_state(
    editor: EditorController,
) -> None:
    destination = editor.state.root / "tree.md"
    write_document(
        editor.document(), editor.state.snapshot.repo / "tree.md", create=True
    )
    destination.write_text(
        "# Before\n\n" + destination.read_text(encoding="utf-8") + "\nAfter.\n",
        encoding="utf-8",
    )
    editor.adopt(editor.prepare_load("tree.md"))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "down", "right", "right", "right", "right")
            assert app.cursor.path == "src/pkg/leaf"
            field = await prompt(pilot, "a")
            field.value = "remember me"
            await press(pilot, "enter", "home", "down", "space")
            assert not app.editor.dirty  # hidden annotation is not in the output
            await press(pilot, "w")
            assert not isinstance(app.screen, PromptScreen)
            assert "remember me" not in destination.read_text(encoding="utf-8")
            assert not app.editor.dirty
            await press(pilot, "right")
            assert "remember me" in editor.preview()
            await press(pilot, "w")
            content = destination.read_text(encoding="utf-8")
            assert "remember me" in content and not app.editor.dirty
            assert content.startswith("# Before\n\n") and content.endswith("\nAfter.\n")
            assert app.editor.state.document_path == destination
            await press(pilot, "v")
            assert "remember me" in app.screen.query_one(TextArea).text

    asyncio.run(journey())


def test_attribution_toggle_loaded_write_and_print(editor: EditorController) -> None:
    write_document(
        editor.document(), editor.state.snapshot.repo / "attributed.md", create=True
    )
    editor.adopt(editor.prepare_load("attributed.md"))

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            assert not app.session.settings.attribution
            assert not app.attribution_widget.display
            await press(pilot, "t")
            assert app.editor.dirty
            assert "Footer: on" in rendered_text(app.summary_widget)
            assert ATTRIBUTION in app.editor.region_text()
            assert app.attribution_widget.display
            assert "Maintained with treestamp" in rendered_text(app.attribution_widget)
            await press(pilot, "v")
            assert app.screen.query_one(TextArea).text.endswith(f"\n\n{ATTRIBUTION}\n")
            await press(pilot, "escape", "w")
            assert not app.editor.dirty
            saved = parse_document((editor.state.root / "attributed.md").read_bytes())
            assert saved is not None and saved.settings.attribution
            await press(pilot, "t")
            assert ATTRIBUTION not in app.editor.region_text()
            assert not app.attribution_widget.display
            await press(pilot, "v")
            assert ATTRIBUTION not in app.screen.query_one(TextArea).text
            await press(pilot, "escape")
            assert app.editor.dirty
            await press(pilot, "p")
        assert app.return_value is True
        assert ATTRIBUTION not in app.editor.region_text()

    asyncio.run(journey())


def test_annotation_alignment_toggle_preview_write_and_print(
    editor: EditorController,
) -> None:
    destination = editor.state.snapshot.repo / "aligned.md"
    write_document(editor.document(), destination, create=True)
    editor.adopt(editor.prepare_load(destination.name))
    with editor.edit():
        editor.state.session.set_annotation("", "root note")
    editor.write(destination.name)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            assert not app.session.settings.align_annotations
            await press(pilot, "A")
            assert app.session.settings.align_annotations and app.editor.dirty
            await press(pilot, "v")
            assert "# root note" in app.screen.query_one(TextArea).text
            await press(pilot, "escape", "w")
            assert not app.editor.dirty
            assert parse_document(destination.read_bytes()).settings.align_annotations
            await press(pilot, "A", "p")
        assert app.return_value is True
        assert not app.editor.document().settings.align_annotations

    asyncio.run(journey())


@pytest.mark.parametrize(
    ("platform", "available", "expected"),
    [
        ("darwin", {"pbcopy"}, ["pbcopy"]),
        ("win32", {"clip"}, ["clip"]),
        ("linux", {"wl-copy", "xclip"}, ["wl-copy"]),
        ("linux", {"xclip", "xsel"}, ["xclip", "-selection", "clipboard"]),
        ("linux", {"xsel"}, ["xsel", "--clipboard", "--input"]),
        ("linux", set(), None),
        ("darwin", {"xclip"}, None),
    ],
)
def test_clipboard_selection_respects_platform_and_priority(
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    available: set[str],
    expected: list[str] | None,
) -> None:
    from treestamp import tui

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(
        shutil, "which", lambda name: name if name in available else None
    )
    assert tui._clipboard_command() == expected


@pytest.mark.parametrize("native", [True, False])
def test_clipboard_transport_delivers_exact_utf8_bytes(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch, native: bool
) -> None:
    from unittest.mock import Mock

    from treestamp import tui

    app = TreestampApp(editor)
    text = "tree café 🐍\nsecond line\n"
    command = ["clipboard-tool"] if native else None
    monkeypatch.setattr(tui, "_clipboard_command", lambda: command)
    run, terminal = Mock(), Mock()
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(app, "copy_to_clipboard", terminal)
    message = app._copy_text(text, "treestamp")
    if native:
        run.assert_called_once_with(
            command, input=text.encode("utf-8"), check=True, timeout=5
        )
        terminal.assert_not_called()
        assert "Copied" in message
    else:
        terminal.assert_called_once_with(text)
        run.assert_not_called()
        assert "paste to confirm" in message


@pytest.mark.parametrize("failure", ["native", "terminal-limit"])
def test_clipboard_failure_does_not_deliver(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    from unittest.mock import Mock

    from treestamp import tui
    from treestamp.errors import MarkerError

    app = TreestampApp(editor)
    terminal = Mock()
    monkeypatch.setattr(app, "copy_to_clipboard", terminal)
    monkeypatch.setattr(
        tui, "_clipboard_command", lambda: ["copy"] if failure == "native" else None
    )
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=OSError("unavailable")))
    with pytest.raises(MarkerError):
        app._copy_text("x" * 100_001, "treestamp")
    terminal.assert_not_called()


@pytest.mark.parametrize(
    ("method", "action"),
    [
        ("preview", "action_preview"),
        ("region_text", "action_copy"),
        ("region_text", "action_print"),
    ],
)
def test_output_errors_leave_draft_intact(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch, method: str, action: str
) -> None:
    from unittest.mock import Mock

    app = TreestampApp(editor)
    before = editor.state.session.state()
    status, push, leave = Mock(), Mock(), Mock()
    monkeypatch.setattr(app, "_set_status", status)
    monkeypatch.setattr(app, "push_screen", push)
    monkeypatch.setattr(app, "exit", leave)
    monkeypatch.setattr(editor, method, Mock(side_effect=OSError("unavailable")))
    getattr(app, action)()
    assert status.call_args.kwargs == {"error": True}
    push.assert_not_called()
    leave.assert_not_called()
    assert editor.state.session.state() == before


def test_copy_action_routes_output_and_reports_transport_failure(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    app = TreestampApp(editor)
    deliver = Mock(return_value="delivered")
    status = Mock()
    monkeypatch.setattr(app, "_copy_text", deliver)
    monkeypatch.setattr(app, "_set_status", status)
    app.action_copy()
    deliver.assert_called_once_with(editor.region_text(), "the treestamp")
    status.assert_called_once_with("delivered")
    deliver.side_effect = OSError("unavailable")
    app.action_copy()
    assert status.call_args.kwargs == {"error": True}


def test_failed_document_write_preserves_draft_and_reports_error(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import AsyncMock, Mock

    path = editor.state.root / "tree.md"
    write_document(editor.document(), path, create=True)
    editor.adopt(editor.prepare_load(path.name))
    editor.state.session.set_annotation("", "unsaved note")
    before = editor.document()
    app = TreestampApp(editor)
    refresh, status = AsyncMock(), Mock()
    monkeypatch.setattr(app, "refresh_tree", refresh)
    monkeypatch.setattr(app, "_set_status", status)
    monkeypatch.setattr(editor, "write", Mock(side_effect=OSError("disk full")))
    asyncio.run(app.action_document_write())
    assert editor.document() == before and editor.dirty
    assert "disk full" in status.call_args.args[0]
    assert status.call_args.kwargs == {"error": True}
    refresh.assert_not_awaited()
