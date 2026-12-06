"""Choose accessible text and image syntax before selecting an insertion line."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, RadioButton, RadioSet, Static

from treestamp.tui_insert import InsertLineScreen
from treestamp.tui_rows import safe_text

if TYPE_CHECKING:
    from textual.app import ComposeResult
    from textual.binding import BindingType

    from treestamp.document import DocumentSnapshot
    from treestamp.svg_insertion import SvgInsertion


class SvgLinkScreen(ModalScreen[str | None]):
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "back", "Back")]
    DEFAULT_CSS = """
    SvgLinkScreen { align: center middle; }
    #svg-link-panel { width: 95%; max-width: 88; height: 28; max-height: 95%;
                      padding: 0 2;
                      border: round $accent; background: $surface; }
    #svg-link-panel Static { height: auto; }
    #svg-link-options { height: 1fr; margin: 1 0; }
    #svg-link-syntax { height: auto; border: none; padding: 0; }
    #svg-link-syntax RadioButton { width: 1fr; }
    #svg-link-syntax { margin-bottom: 1; }
    .svg-syntax-preview { border: round $border; padding: 0 1;
                          margin-bottom: 1; color: $text; }
    .svg-syntax-preview.chosen { border: round $accent; }
    #svg-link-panel > Static { text-style: bold; }
    #svg-link-actions Button { margin-right: 2; }
    #svg-link-actions { height: 1; }
    #svg-link-actions Button { height: 1; min-width: 8; border: none; }
    """

    def __init__(
        self, operation: SvgInsertion, document: DocumentSnapshot, untracked: bool
    ) -> None:
        super().__init__()
        self.operation = operation
        self.document = document
        self.untracked = untracked

    def compose(self) -> ComposeResult:
        path = self.document.path.relative_to(self.operation.editor.state.snapshot.repo)
        with Vertical(id="svg-link-panel"):
            yield Static(f"Add image · {safe_text(str(path))}", markup=False)
            with VerticalScroll(id="svg-link-options"):
                yield Static("Alt text", markup=False)
                yield Input(self.operation.alt_text, id="svg-alt-text")
                yield Static("Image syntax", markup=False)
                with RadioSet(id="svg-link-syntax"):
                    for syntax, label in (
                        ("picture", "HTML Picture"),
                        ("markdown", "Simple Markdown"),
                        ("html", "HTML Image"),
                    ):
                        yield RadioButton(
                            label,
                            value=self.operation.syntax == syntax,
                            id=f"syntax-{syntax}",
                        )
                for syntax, helper in (
                    ("picture", "Renders the SVG without making it a clickable link"),
                    (
                        "markdown",
                        "Renders the SVG as a clickable link to the image file",
                    ),
                    ("html", "Renders the SVG in an img tag as a clickable link"),
                ):
                    yield Static(helper, markup=False, id=f"helper-{syntax}")
                    yield Static(
                        "",
                        markup=False,
                        id=f"preview-{syntax}",
                        classes="svg-syntax-preview",
                    )
                yield Static(
                    "All three forms are accepted by GitHub’s Markdown renderer.",
                    markup=False,
                )
            with Horizontal(id="svg-link-actions"):
                yield Button("Choose line", variant="primary", id="svg-link-next")
                yield Button("Esc Back", id="svg-link-back")

    def on_mount(self) -> None:
        self.query_one(Input).focus()
        self.update_previews()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.operation.alt_text = event.value
        self.update_previews()

    def update_previews(self) -> None:
        for syntax in ("picture", "markdown", "html"):
            preview = self.query_one(f"#preview-{syntax}", Static)
            preview.border_title = {
                "picture": "HTML Picture",
                "markdown": "Simple Markdown",
                "html": "HTML Image",
            }[syntax]
            preview.set_class(self.operation.syntax == syntax, "chosen")
            preview.update(safe_text(self.operation.image_link(self.document, syntax)))

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        self.operation.syntax = ("picture", "markdown", "html")[event.index]
        self.update_previews()
        self.query_one(f"#preview-{self.operation.syntax}").scroll_visible()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.choose_line()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "svg-link-next":
            self.choose_line()
        else:
            self.action_back()

    def choose_line(self) -> None:
        self.app.push_screen(
            InsertLineScreen(
                self.operation.editor,
                self.document,
                insert=self.operation.insert,
                title="Insert SVG image",
                preview=self.operation.image_link,
                untracked=self.untracked,
            ),
            self.after_line,
        )

    def after_line(self, message: str | None) -> None:
        if message is not None:
            self.dismiss(message)

    def action_back(self) -> None:
        self.dismiss(None)
