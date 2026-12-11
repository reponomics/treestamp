"""Placement callbacks use the controller transaction without a mounted UI."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from treestamp.errors import MarkerError
from treestamp.tui_reconcile import ReconcileScreen

from .conftest import Repo
from .tui_reconcile_support import load_stale
from .tui_support import rendered_text


@pytest.mark.parametrize("error_type", [MarkerError, OSError, ValueError])
@pytest.mark.parametrize("operation", ["place", "undo"])
def test_failed_edit_restores_draft_and_decisions_and_can_retry(
    repo: Repo,
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[Exception],
    operation: str,
) -> None:
    editor = load_stale(repo)
    screen = ReconcileScreen(editor)
    screen.state.skip_current()
    editor.state.session.hide("pkg/first.py")
    if operation == "undo":
        screen.state.place("pkg/first.py")
    draft = editor.state.session.state()
    decisions = screen.state.snapshot()
    saved = repo.read_bytes("tree.md")
    action = (
        screen.state.undo
        if operation == "undo"
        else lambda: screen.state.place("pkg/first.py")
    )
    with monkeypatch.context() as patch:

        def fail():
            raise error_type("cannot publish")

        patch.setattr(editor, "document", fail)
        assert not screen._edit(action)
    assert "cannot publish" in rendered_text(screen.message_widget)
    assert editor.state.session.state() == draft
    assert screen.state.snapshot() == decisions
    assert repo.read_bytes("tree.md") == saved
    assert screen._edit(action)
    assert screen.state.snapshot() != decisions
    assert repo.read_bytes("tree.md") == saved


def test_skip_undo_and_declined_replacement_callbacks(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    screen = ReconcileScreen(load_stale(repo))
    refresh = AsyncMock()
    monkeypatch.setattr(screen, "_refresh", refresh)
    before = screen.state.snapshot()
    asyncio.run(screen.action_undo())
    assert screen.state.snapshot() == before
    asyncio.run(screen.action_skip())
    assert screen.state.snapshot() != before
    asyncio.run(screen.action_undo())
    assert screen.state.snapshot() == before
    asyncio.run(screen._confirm_place("pkg/first.py", False))
    assert screen.state.snapshot() == before
    assert "cancelled" in rendered_text(screen.message_widget)


def test_details_and_close_preserve_current_placement(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    screen = ReconcileScreen(load_stale(repo))
    screen.state.skip_current()
    screen.session.set_annotation("pkg/existing.py", "Existing destination note")
    screen.browser.expand("pkg")
    screen.cursor.repair("pkg/existing.py")
    monkeypatch.setattr(screen, "_sync_cursor", Mock())
    host, dismiss = Mock(), Mock()
    monkeypatch.setattr(ReconcileScreen, "app", property(lambda self: host))
    monkeypatch.setattr(screen, "dismiss", dismiss)
    before = screen.state.snapshot()
    screen.action_details()
    preview = host.push_screen.call_args.args[0]
    assert screen.state.current.annotation in preview.text
    assert "pkg/existing.py" in preview.text
    assert "Existing destination note" in preview.text
    screen.action_back()
    assert dismiss.call_count == 1
    assert screen.state.snapshot() == before


@pytest.mark.parametrize("directory_source", [False, True])
def test_placement_rejects_target_of_different_kind(
    repo: Repo, monkeypatch: pytest.MonkeyPatch, directory_source: bool
) -> None:
    from unittest.mock import Mock

    screen = ReconcileScreen(load_stale(repo))
    if not directory_source:
        screen.state.skip_current()
    screen.browser.expand("pkg")
    screen.rows = screen.browser.visible_rows()
    target = "pkg/first.py" if directory_source else "pkg"
    screen.cursor.repair(target)
    monkeypatch.setattr(screen, "_sync_cursor", Mock())
    draft = screen.session.state()
    decisions = screen.state.snapshot()
    asyncio.run(screen.action_place())
    assert rendered_text(screen.message_widget)
    assert screen.session.state() == draft
    assert screen.state.snapshot() == decisions


def test_placement_browser_controls_do_not_edit_draft(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    screen = ReconcileScreen(load_stale(repo))
    screen.session.hide("pkg/first.py")
    screen.browser.hidden = screen.session.hidden.copy()
    screen.cursor.repair("pkg")
    monkeypatch.setattr(screen, "_sync_cursor", Mock())
    refresh = AsyncMock()
    monkeypatch.setattr(screen, "_refresh", refresh)
    draft = screen.session.state()
    decisions = screen.state.snapshot()
    asyncio.run(screen.action_hidden())
    assert screen.browser.show_hidden
    asyncio.run(screen.action_fold("right"))
    assert "pkg" not in screen.browser.collapsed
    asyncio.run(screen.action_fold("right"))
    assert screen.cursor.path.startswith("pkg/")
    asyncio.run(screen.action_fold("left"))
    assert screen.cursor.path == "pkg"
    assert screen.session.state() == draft
    assert screen.state.snapshot() == decisions
    assert refresh.await_count == 4
