"""Editable metadata retains a captured source target through publication."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from textual.widgets import Input

from treestamp.document import extract_region, parse_document, render_region
from treestamp.editor import EditorController
from treestamp.tui import TreestampApp
from treestamp.tui_dialogs import PromptScreen

from .conftest import Repo
from .tui_support import editor_fixture as editor_fixture
from .tui_support import press, rendered_text


def test_fresh_identifier_can_be_cancelled_validated_set_and_cleared(
    editor: EditorController,
) -> None:
    identifier = uuid4().hex
    initial = editor.state.session.state()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(60, 16)) as pilot:
            await press(pilot, "I", "escape")
            assert editor.document().id is None
            await press(pilot, "I")
            app.screen.query_one(Input).value = "invalid identifier"
            await press(pilot, "enter")
            assert isinstance(app.screen, PromptScreen)
            assert editor.document().id is None
            app.screen.query_one(Input).value = identifier
            await press(pilot, "enter")
            assert len(app.screen_stack) == 1
            assert editor.document().id == identifier
            assert identifier in rendered_text(app.document_controls)
            assert editor.dirty
            assert editor.state.session.state() == initial
            await press(pilot, "I")
            app.screen.query_one(Input).value = ""
            await press(pilot, "enter")
            assert editor.document().id is None
            assert not editor.dirty

    asyncio.run(journey())


def test_loaded_identifier_can_change_and_write_preserves_its_sibling(
    repo: Repo,
    editor: EditorController,
) -> None:
    selected_id, sibling_id = uuid4().hex, uuid4().hex
    selected = replace(editor.document(), id=selected_id)
    sibling = replace(selected, id=sibling_id)
    sibling_bytes = render_region(sibling).replace("\n", "\r\n").encode()
    prose = b"\nOther content: \x80\n"
    repo.write_bytes(
        "multiple.md", render_region(selected).encode() + prose + sibling_bytes
    )
    editor.adopt(editor.prepare_load("multiple.md", treestamp_id=selected_id))
    annotation = uuid4().hex
    renamed = uuid4().hex

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(60, 16)) as pilot:
            assert app.check_action("identifier", ())
            assert selected_id in rendered_text(app.document_controls)
            await press(pilot, "I")
            app.screen.query_one(Input).value = renamed
            await press(pilot, "enter", "w")
            assert not editor.dirty
            assert editor.document().id == renamed
            await press(pilot, "home", "a")
            app.screen.query_one(Input).value = annotation
            await press(pilot, "enter", "w")
            assert not editor.dirty

    asyncio.run(journey())
    content = repo.read_bytes("multiple.md")
    assert parse_document(content, treestamp_id=renamed).tree.annotation == annotation
    assert extract_region(content, treestamp_id=sibling_id) == sibling_bytes
    assert prose + sibling_bytes in content


def test_assign_identifier_requires_apply_and_can_be_cancelled(
    editor: EditorController,
) -> None:
    import re

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(60, 16)) as pilot:
            await press(pilot, "I")
            await pilot.click("#identifier-assign")
            value = app.screen.query_one(Input).value
            assert re.fullmatch(r"tree-[a-z2-7]{4}", value)
            assert editor.document().id is None
            await press(pilot, "escape")
            assert editor.document().id is None
            await press(pilot, "I")
            await pilot.click("#identifier-assign")
            value = app.screen.query_one(Input).value
            await press(pilot, "enter")
            assert editor.document().id == value
            assert editor.dirty

    asyncio.run(journey())


def test_opening_notice_precedes_placement_and_does_not_repeat(
    repo: Repo,
    editor: EditorController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import Mock

    from treestamp.cli_inputs import read_source
    from treestamp.tui_dialogs import NoticeScreen

    identity = uuid4().hex
    document = replace(editor.document(), id=identity)
    repo.write_bytes("multiple.md", (render_region(document) * 2).encode())
    loaded = read_source("multiple.md").editor()
    assert loaded.state.opening_notice
    assert loaded.state.artifact_warnings
    placement = Mock()
    monkeypatch.setattr(TreestampApp, "_offer_placement", placement)

    async def journey() -> None:
        app = TreestampApp(loaded)
        async with app.run_test(size=(80, 24)) as pilot:
            assert isinstance(app.screen, NoticeScreen)
            assert loaded.state.opening_notice in app.screen.message
            assert all(w in app.screen.message for w in loaded.state.artifact_warnings)
            placement.assert_not_called()
            await press(pilot, "escape")
            placement.assert_called_once()
            assert len(app.screen_stack) == 1
            await press(pilot, "c")
            assert len(app.screen_stack) == 1
            placement.assert_called_once()

    asyncio.run(journey())


def test_notice_close_button_continues_opening(editor: EditorController) -> None:
    from treestamp.tui_dialogs import NoticeScreen

    editor.state.opening_notice = uuid4().hex

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(80, 24)) as pilot:
            assert isinstance(app.screen, NoticeScreen)
            await pilot.click("#notice-close")
            await pilot.pause()
            assert len(app.screen_stack) == 1

    asyncio.run(journey())


@pytest.mark.parametrize("size", [(60, 16), (80, 24)])
def test_opening_warnings_keep_close_reachable(
    editor: EditorController, size: tuple[int, int]
) -> None:
    from treestamp.artifacts import parse_artifact
    from treestamp.tui_dialogs import NoticeScreen

    document = replace(editor.document(), id=uuid4().hex)
    broken = render_region(document).replace(f'id = "{document.id}"', "id = [")
    artifact = parse_artifact((render_region(document) * 2 + broken).encode())
    editor.state.opening_notice = artifact.opening_notice
    editor.state.artifact_warnings = artifact.warnings

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=size) as pilot:
            assert isinstance(app.screen, NoticeScreen)
            assert await pilot.click("#notice-close")
            await pilot.pause()
            assert len(app.screen_stack) == 1

    asyncio.run(journey())
