"""Image options reveal one preview and retain choices during placement."""

from __future__ import annotations

import asyncio

import pytest
from textual.app import App
from textual.widgets import Button, Input, RadioButton, Static

from treestamp.document import publish_write
from treestamp.editor import EditorController
from treestamp.svg_insertion import SvgInsertion
from treestamp.tui_insert import InsertLineScreen
from treestamp.tui_svg_link import SvgLinkScreen

from .tui_support import editor_fixture as editor_fixture
from .tui_support import press, rendered_text


def test_selected_image_preview_and_choices_survive_back_navigation(
    editor: EditorController,
) -> None:
    path = editor.state.snapshot.repo / "README.md"
    content = "# Project\n\nDetails\n"
    path.write_text(content, encoding="utf-8")
    saved = publish_write(editor.prepare_svg_export("diagram.svg"))
    operation = SvgInsertion(editor, saved)
    document = editor.insertion_destination(path.name)

    async def journey() -> None:
        app: App[bool] = App()
        async with app.run_test(size=(80, 24)) as pilot:
            screen = SvgLinkScreen(operation, document, untracked=False)
            await app.push_screen(screen)
            await pilot.pause()
            field = screen.query_one(Input)
            assert field.has_focus
            preview = screen.query_one("#svg-link-preview", Static)
            assert preview.display
            assert rendered_text(preview) == operation.image_link(document)
            field.value = 'Tree with "quoted" notes'
            assert await pilot.click("#syntax-markdown")
            await pilot.pause()
            assert operation.syntax == "markdown"
            assert rendered_text(preview) == operation.image_link(document)
            for button in screen.query("#svg-link-actions Button"):
                assert button.region.intersection(screen.region) == button.region
            await pilot.resize_terminal(60, 16)
            await pilot.pause()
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


def test_position_buttons_forward_completion_and_back_without_writing(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    path = editor.state.snapshot.repo / "README.md"
    path.write_text("# Project\n", encoding="utf-8")
    document = editor.insertion_destination(path.name)
    operation = SvgInsertion(
        editor, publish_write(editor.prepare_svg_export("tree.svg"))
    )
    screen = SvgLinkScreen(operation, document, untracked=False)
    application = Mock()
    monkeypatch.setattr(SvgLinkScreen, "app", property(lambda _: application))
    monkeypatch.setattr(screen, "dismiss", Mock())
    screen.on_button_pressed(Button.Pressed(Button(id="svg-link-next")))
    position, complete = application.push_screen.call_args.args
    assert isinstance(position, InsertLineScreen)
    complete(None)
    screen.dismiss.assert_not_called()
    complete("Image inserted")
    screen.dismiss.assert_called_once_with("Image inserted")
    screen.dismiss.reset_mock()
    screen.on_button_pressed(Button.Pressed(Button(id="svg-link-back")))
    screen.dismiss.assert_called_once_with(None)
    assert path.read_text(encoding="utf-8") == "# Project\n"
