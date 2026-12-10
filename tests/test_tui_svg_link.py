"""Image options reveal one preview and retain choices during placement."""

from __future__ import annotations

import asyncio

import pytest
from textual.widgets import Button, Input, RadioButton, Static

from treestamp.document import publish_write
from treestamp.editor import EditorController
from treestamp.svg_insertion import SvgInsertion
from treestamp.tui import TreestampApp
from treestamp.tui_insert import InsertLineScreen
from treestamp.tui_svg_link import SvgLinkScreen

from .tui_support import editor_fixture as editor_fixture
from .tui_support import press, rendered_text


@pytest.mark.parametrize("size", [(80, 24), (60, 16)])
def test_selected_image_preview_and_choices_survive_back_navigation(
    editor: EditorController, size: tuple[int, int]
) -> None:
    path = editor.state.snapshot.repo / "README.md"
    content = "# Project\n\nDetails\n"
    path.write_text(content, encoding="utf-8")
    saved = publish_write(editor.prepare_svg_export("diagram.svg"))
    operation = SvgInsertion(editor, saved)
    document = editor.insertion_destination(path.name)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=size) as pilot:
            screen = SvgLinkScreen(operation, document, untracked=False)
            await app.push_screen(screen)
            await pilot.pause()
            field = screen.query_one(Input)
            assert field.has_focus
            assert [p.id for p in screen.query(".svg-syntax-preview") if p.display] == [
                "preview-picture"
            ]
            field.value = 'Tree with "quoted" notes'
            assert await pilot.click("#syntax-markdown")
            await pilot.pause()
            assert operation.syntax == "markdown"
            assert [p.id for p in screen.query(".svg-syntax-preview") if p.display] == [
                "preview-markdown"
            ]
            assert rendered_text(screen.query_one("#preview-markdown", Static)) == (
                operation.image_link(document)
            )
            for button in screen.query("#svg-link-actions Button"):
                assert button.region.intersection(screen.region) == button.region
            field.focus()
            await press(pilot, "enter")
            assert isinstance(app.screen, InsertLineScreen)
            assert rendered_text(app.screen.query_one("#insert-preview", Static)) == (
                operation.image_link(document)
            )
            app.screen.query_one("#insert-back", Button).focus()
            await press(pilot, "enter")
            assert app.screen is screen
            assert field.value == operation.alt_text
            assert screen.query_one("#syntax-markdown", RadioButton).value
            assert path.read_text(encoding="utf-8") == content

    asyncio.run(journey())
