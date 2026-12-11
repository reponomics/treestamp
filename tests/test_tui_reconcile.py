"""Single-tree placement journeys use real document loads and keyboard input."""

from __future__ import annotations

import asyncio

from textual.widgets import ListView

from treestamp.editor import EditorController
from treestamp.tui import TreestampApp
from treestamp.tui_reconcile import (
    PlacementConfirmScreen,
)

from .conftest import Repo
from .tui_reconcile_support import NOTES, current, opened, press, selected
from .tui_reconcile_support import stale_fixture as stale_fixture


def test_browse_one_tree_place_each_annotation_and_write(
    stale: EditorController, repo: Repo
) -> None:
    async def journey() -> None:
        app = TreestampApp(stale)
        before = stale.region_text()
        collapsed = stale.state.session.collapsed.copy()
        saved = repo.read_bytes("tree.md")
        async with app.run_test() as pilot:
            screen = await opened(pilot)
            assert len(screen.query(ListView)) == 1
            assert screen.tree_view.has_focus
            assert current(screen).path == "old/a.py"
            assert selected(screen) == ""
            await press(pilot, "down", "right", "right", "down")
            assert selected(screen) == "pkg/first.py"
            assert current(screen).path == "old/a.py"
            assert stale.state.session.collapsed == collapsed
            assert stale.region_text() == before
            await press(pilot, "enter")
            assert stale.state.session.annotations["pkg/first.py"] == NOTES["old/a.py"]
            assert "pkg" not in stale.state.session.collapsed
            assert NOTES["old/a.py"] in stale.region_text()
            assert current(screen).path == "old/b.py"
            assert selected(screen) == "pkg/first.py"
            await press(pilot, "down", "enter")
            assert screen.state.current is None
            assert screen.state.remaining == 0
            assert len(screen.state.placed) == 2
            assert app.screen is not screen
            assert stale.state.reconciliation is None
            assert repo.read_bytes("tree.md") == saved
            await press(pilot, "w")
        assert NOTES["old/a.py"] in repo.read("tree.md")
        assert NOTES["old/b.py"] in repo.read("tree.md")

    asyncio.run(journey())


def test_replacement_confirmation_cancel_accept_and_undo(
    stale: EditorController,
) -> None:
    stale.state.session.set_annotation("pkg/existing.py", "Keep this note")

    async def journey() -> None:
        app = TreestampApp(stale)
        async with app.run_test() as pilot:
            screen = await opened(pilot)
            await press(pilot, "down", "right", "right", "enter")
            assert isinstance(app.screen, PlacementConfirmScreen)
            await press(pilot, "escape")
            assert (
                stale.state.session.annotations["pkg/existing.py"] == "Keep this note"
            )
            assert current(screen).path == "old/a.py"
            await press(pilot, "enter", "y")
            assert (
                stale.state.session.annotations["pkg/existing.py"] == NOTES["old/a.py"]
            )
            assert current(screen).path == "old/b.py"
            await press(pilot, "u")
            assert (
                stale.state.session.annotations["pkg/existing.py"] == "Keep this note"
            )
            assert current(screen).path == "old/a.py"

    asyncio.run(journey())
