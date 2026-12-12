"""Stored previews and explicit selection work at narrow and wide terminal sizes."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from textual.widgets import ListView, TextArea

from treestamp.document import catalog_treestamps, render_region
from treestamp.editor import EditorController
from treestamp.tui_source import SourcePickerApp

from .tui_support import editor_fixture as editor_fixture


@pytest.mark.parametrize("size", [(60, 16), (110, 24)])
def test_picker_previews_selected_stored_tree_and_requires_open(
    editor: EditorController, size: tuple[int, int]
) -> None:
    documents = [
        replace(editor.document(), id=identity) for identity in (None, "a", "a")
    ]
    choices = catalog_treestamps("".join(map(render_region, documents)).encode())

    async def journey() -> None:
        app = SourcePickerApp("README.md", choices)
        async with app.run_test(size=size) as pilot:
            assert app.selected is None
            assert app.query_one("#source-open").disabled
            await pilot.press("down", "down")
            await pilot.pause()
            assert app.selected == choices[1]
            assert app.query_one(TextArea).text == choices[1].preview
            assert app.return_value is None
            if size[0] < 80:
                await pilot.press("enter")
                assert app.previewing
                await pilot.press("escape")
                assert not app.previewing
                assert app.query_one(ListView).index == 1
                await pilot.press("enter")
            await pilot.click("#source-open")
        assert app.return_value == choices[1].index

    asyncio.run(journey())


def test_picker_keeps_damaged_candidate_visible_but_cannot_open(
    editor: EditorController,
) -> None:
    valid = render_region(editor.document())
    broken = valid.replace("./", "not a tree", 1)
    choices = catalog_treestamps((valid + broken).encode())

    async def journey() -> None:
        app = SourcePickerApp("README.md", choices)
        async with app.run_test(size=(60, 16)) as pilot:
            await pilot.press("down", "down", "enter")
            await pilot.pause()
            assert app.selected is not None and app.selected.error
            assert app.query_one("#source-open").disabled
            assert app.query_one(TextArea).text
            await pilot.press("escape", "escape")
        assert app.return_value is None

    asyncio.run(journey())


def test_long_id_and_path_leave_narrow_preview_visible(
    editor: EditorController,
) -> None:
    document = replace(editor.document(), id="x" * 2000)
    choices = catalog_treestamps(render_region(document).encode())

    async def journey() -> None:
        app = SourcePickerApp("long/" * 100 + "README.md", choices)
        async with app.run_test(size=(60, 16)) as pilot:
            await pilot.press("down", "enter")
            await pilot.pause()
            preview = app.query_one(TextArea)
            assert preview.text == choices[0].preview
            assert preview.region.height >= 2
            assert preview.region.y >= 0
            assert preview.region.bottom <= app.size.height
            assert app.query_one("#source-open").region.bottom <= app.size.height

    asyncio.run(journey())
