"""Textual dialogs used by the tree editor."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static, TextArea

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.app import ComposeResult
    from textual.binding import BindingType


class PromptScreen(ModalScreen[str | None]):
    """Native single-line editing; accepting returns text without writing files."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    PromptScreen { align: center middle; }
    .prompt-panel { width: 90%; max-width: 90; height: auto; padding: 1 2;
                    border: round $accent; background: $surface; }
    .prompt-panel Label { width: 1fr; text-style: bold; margin-bottom: 1; }
    #prompt-description { margin-bottom: 1; }
    .prompt-panel Input { margin-bottom: 1; }
    #prompt-actions { height: 1; }
    #prompt-actions Button { height: 1; min-width: 8; border: none; margin-right: 2; }
    """

    def __init__(self, title: str, value: str = "", *, description: str = "") -> None:
        super().__init__()
        self.prompt_title = title
        self.initial = value
        self.description = description

    def compose(self) -> ComposeResult:
        with Vertical(classes="prompt-panel"):
            yield Label(self.prompt_title, markup=False)
            if self.description:
                yield Static(self.description, markup=False, id="prompt-description")
            yield Input(self.initial, select_on_focus=False, id="prompt-input")
            with Horizontal(id="prompt-actions"):
                yield Button("Enter Apply", variant="primary", id="prompt-apply")
                yield Button("Esc Cancel", id="prompt-cancel")

    def on_mount(self) -> None:
        field = self.query_one(Input)
        field.focus()
        field.cursor_position = len(field.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.dismiss(event.value)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "prompt-apply":
            self.dismiss(self.query_one(Input).value)
        else:
            self.action_cancel()

    def action_cancel(self) -> None:
        self.dismiss(None)


class IdentifierScreen(PromptScreen):
    """Edit metadata explicitly; generating a candidate does not apply it."""

    def __init__(
        self,
        title: str,
        value: str = "",
        *,
        description: str = "",
        generate: Callable[[], str],
    ) -> None:
        super().__init__(title, value, description=description)
        self.generate = generate

    def on_mount(self) -> None:
        self.query_one("#prompt-actions").mount(
            Button("Assign ID", id="identifier-assign"), before=0
        )
        super().on_mount()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "identifier-assign":
            from treestamp.errors import MarkerError

            event.stop()
            event.prevent_default()
            try:
                candidate = self.generate()
            except MarkerError as exc:
                self.query_one("#prompt-description", Static).update(str(exc))
                return
            field = self.query_one(Input)
            field.value = candidate
            field.focus()
            field.cursor_position = len(field.value)


class NoticeScreen(ModalScreen[None]):
    """Acknowledge opening information before any note-transfer workflow."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape,enter", "close", "Close"),
    ]
    DEFAULT_CSS = """
    NoticeScreen { align: center middle; }
    .notice-panel { width: 90%; max-width: 90; height: 90%; max-height: 20;
                    padding: 1 2; border: round $accent; background: $surface; }
    .notice-panel Label { text-style: bold; margin-bottom: 1; }
    #notice-body { height: 1fr; }
    #notice-close { height: 1; min-width: 8; border: none; margin-top: 1; }
    """

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(classes="notice-panel"):
            yield Label("Treestamp selection", markup=False)
            with VerticalScroll(id="notice-body"):
                yield Static(self.message, markup=False, id="opening-notice")
            yield Button("Close", id="notice-close")

    def on_mount(self) -> None:
        self.query_one(Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()

    def action_close(self) -> None:
        self.dismiss(None)


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("y,Y", "accept", "Yes"),
        Binding("n,N,escape,enter", "cancel", "No"),
    ]
    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; }
    .confirm-panel { width: 90%; max-width: 90; height: auto; padding: 1 2;
                     border: round $warning; background: $surface; }
    #confirm-actions { height: 1; margin-top: 1; }
    #confirm-actions Button { height: 1; min-width: 8; border: none; margin-right: 2; }
    """

    def __init__(
        self, message: str, *, accept_label: str = "Yes", cancel_label: str = "No"
    ) -> None:
        super().__init__()
        self.message = message
        self.accept_label = accept_label
        self.cancel_label = cancel_label

    def compose(self) -> ComposeResult:
        with Vertical(classes="confirm-panel"):
            yield Static(self.message, markup=False, id="confirmation")
            with Horizontal(id="confirm-actions"):
                yield Button(f"Y {self.accept_label}", id="confirm-yes")
                yield Button(
                    f"Esc {self.cancel_label}", variant="primary", id="confirm-no"
                )

    def on_mount(self) -> None:
        # Replacement and discard decisions start on the non-destructive action.
        buttons = self.query("#confirm-no")
        if buttons:
            buttons.first().focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id in ("confirm-yes", "confirm-no"):
            event.stop()
            self.dismiss(event.button.id == "confirm-yes")

    def action_accept(self) -> None:
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


class PreviewScreen(ModalScreen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape,q,enter", "close", "Close", priority=True),
        Binding("home", "first", "Top", priority=True),
        Binding("end", "last", "Bottom", priority=True),
    ]
    DEFAULT_CSS = """
    PreviewScreen { align: center middle; }
    .preview-panel { width: 95%; height: 95%; padding: 1;
                     border: round $accent; background: $surface; }
    #preview { height: 1fr; }
    #preview-close { height: 1; width: auto; border: none; }
    """

    def __init__(self, title: str, text: str, *, soft_wrap: bool = False) -> None:
        super().__init__()
        self.preview_title = title
        self.text = text
        self.soft_wrap = soft_wrap

    def compose(self) -> ComposeResult:
        with Vertical(classes="preview-panel"):
            yield Static(self.preview_title, markup=False)
            yield TextArea(
                self.text,
                read_only=True,
                soft_wrap=self.soft_wrap,
                show_line_numbers=False,
                id="preview",
            )
            yield Button("Esc Close", id="preview-close")

    def on_mount(self) -> None:
        self.query_one(TextArea).focus()

    def action_first(self) -> None:
        self.query_one(TextArea).move_cursor((0, 0))

    def action_last(self) -> None:
        area = self.query_one(TextArea)
        lines = self.text.splitlines() or [""]
        area.move_cursor((len(lines) - 1, len(lines[-1])))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_close()

    def action_close(self) -> None:
        self.dismiss(None)
