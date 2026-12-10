"""A single widget harness checks preview navigation and confirmation focus."""

from __future__ import annotations

import asyncio

from textual.app import App
from textual.widgets import Button, TextArea

from treestamp.tui_dialogs import ConfirmScreen, PreviewScreen


def test_dialog_keyboard_navigation_and_confirmation() -> None:
    results: list[bool | None] = []

    async def journey() -> None:
        app: App[None] = App()
        async with app.run_test() as pilot:
            for text in ("", "first\nsecond\nthird\n"):
                await app.push_screen(PreviewScreen("Preview", text))
                await pilot.pause()
                area = app.screen.query_one(TextArea)
                assert area.read_only
                await pilot.press("end")
                lines = text.splitlines() or [""]
                assert area.cursor_location == (len(lines) - 1, len(lines[-1]))
                await pilot.press("home")
                assert area.cursor_location == (0, 0)
                assert area.text == text
                await pilot.press("escape")
                assert len(app.screen_stack) == 1
            await app.push_screen(
                ConfirmScreen(
                    "Replace?", accept_label="Replace", cancel_label="Keep file"
                ),
                results.append,
            )
            await pilot.pause()
            assert app.screen.query_one("#confirm-no", Button).has_focus
            await pilot.press("enter")
            await pilot.pause()
            assert results == [False]
            await app.push_screen(ConfirmScreen("Replace?"), results.append)
            await pilot.pause()
            assert await pilot.click("#confirm-yes")
            await pilot.pause()
            assert results == [False, True]

    asyncio.run(journey())


def test_prompt_buttons_return_current_input_or_cancel(monkeypatch) -> None:
    from unittest.mock import Mock

    from textual.widgets import Input

    from treestamp.tui_dialogs import PromptScreen

    screen = PromptScreen("Note", "original")
    field = Mock(spec=Input, value="edited note")
    results = []
    monkeypatch.setattr(screen, "query_one", lambda *args: field)
    monkeypatch.setattr(screen, "dismiss", results.append)
    screen.on_button_pressed(Button.Pressed(Button(id="prompt-apply")))
    screen.on_button_pressed(Button.Pressed(Button(id="prompt-cancel")))
    assert results == ["edited note", None]
    assert field.value == "edited note"


def test_preview_close_button_returns_without_a_value(monkeypatch) -> None:
    screen = PreviewScreen("Preview", "content")
    results = []
    monkeypatch.setattr(screen, "dismiss", results.append)
    screen.on_button_pressed(Button.Pressed(Button(id="preview-close")))
    assert results == [None]
    assert screen.text == "content"
