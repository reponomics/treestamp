"""Choose accessible text and image syntax before selecting an insertion line."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Input, RadioButton, RadioSet, Static

from treestamp.tui_flow import FlowPanel, FlowScreen
from treestamp.tui_insert import InsertLineScreen
from treestamp.tui_rows import safe_text

if TYPE_CHECKING:
    from textual.app import ComposeResult
    from textual.binding import BindingType

    from treestamp.document import DocumentSnapshot
    from treestamp.svg_insertion import SvgInsertion


class SvgLinkScreen(FlowScreen[str | None]):
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "back", "Back")]
    DEFAULT_CSS = """
    #svg-link-options { height: 1fr; }
    #svg-alt-text { margin-bottom: 1; }
    #svg-link-syntax { height: auto; border: none; padding: 0; margin-bottom: 1; }
    #svg-link-syntax RadioButton { width: 1fr; }
    .svg-syntax-preview { height: auto; padding: 0 1; margin-top: 1;
                          border-left: solid $primary; background: $primary 10%; }
    .svg-syntax-helper { height: auto; color: $text-muted; }
    FlowPanel.compact #svg-alt-text { margin-bottom: 0; }
    FlowPanel.compact #svg-link-syntax { margin-bottom: 0; }
    FlowPanel.compact .svg-syntax-preview { margin-top: 0; }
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
        with FlowPanel(id="svg-link-panel"):
            yield Static("Describe the image", classes="flow-title")
            yield Static(safe_text(str(path)), markup=False, classes="flow-context")
            with VerticalScroll(id="svg-link-options", classes="flow-body"):
                yield Static("Alt text", markup=False)
                yield Input(self.operation.alt_text, id="svg-alt-text", compact=True)
                yield Static("Image format", markup=False)
                with RadioSet(id="svg-link-syntax", compact=True):
                    for syntax, label in (
                        ("picture", "Picture (HTML)"),
                        ("markdown", "Markdown"),
                        ("html", "Image (HTML)"),
                    ):
                        yield RadioButton(
                            label,
                            value=self.operation.syntax == syntax,
                            id=f"syntax-{syntax}",
                            compact=True,
                        )
                for syntax, helper in (
                    ("picture", "Display-only image on GitHub."),
                    ("markdown", "Clickable image on GitHub."),
                    ("html", "HTML image, clickable on GitHub."),
                ):
                    description = Static(
                        helper,
                        markup=False,
                        id=f"helper-{syntax}",
                        classes="svg-syntax-helper",
                    )
                    description.display = self.operation.syntax == syntax
                    yield description
                    preview = Static(
                        "",
                        markup=False,
                        id=f"preview-{syntax}",
                        classes="svg-syntax-preview",
                    )
                    preview.display = self.operation.syntax == syntax
                    yield preview
            with Horizontal(id="svg-link-actions", classes="flow-actions"):
                yield Button("Back", id="svg-link-back", compact=True)
                yield Static("", classes="flow-spacer")
                yield Button(
                    "Choose position",
                    variant="primary",
                    id="svg-link-next",
                    compact=True,
                )

    def on_mount(self) -> None:
        self.query_one(FlowPanel).border_title = "Add SVG image"
        self.query_one(Input).focus()
        self.update_previews()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.operation.alt_text = event.value
        self.update_previews()

    def update_previews(self) -> None:
        for syntax in ("picture", "markdown", "html"):
            chosen = self.operation.syntax == syntax
            self.query_one(f"#helper-{syntax}").display = chosen
            preview = self.query_one(f"#preview-{syntax}", Static)
            preview.display = chosen
            preview.update(safe_text(self.operation.image_link(self.document, syntax)))

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        self.operation.syntax = ("picture", "markdown", "html")[event.index]
        self.update_previews()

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
