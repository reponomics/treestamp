"""Choose one captured treestamp before opening its editable draft."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, ClassVar

from textual.app import App
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Label, ListItem, ListView, Static, TextArea

from treestamp.tui_rows import safe_text

if TYPE_CHECKING:
    from collections.abc import Sequence

    from textual.app import ComposeResult
    from textual.binding import BindingType
    from textual.events import Resize

    from treestamp.document import RegionDescriptor


class SourcePickerApp(App[int | None]):
    """Preview stored trees without maintenance, editing, or filesystem rereads."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "source_back", "Back / cancel")
    ]
    CSS = """
    Screen { layout: vertical; padding: 1; }
    #source-title {
        height: 1; margin-bottom: 1; text-wrap: nowrap; text-overflow: ellipsis;
    }
    #source-panes { height: 1fr; }
    #source-choices { width: 1fr; height: 1fr; border: round $accent; }
    #source-choices ListItem { height: auto; padding: 0 1; }
    #source-choices Label {
        width: 1fr; height: auto; max-height: 3;
        text-wrap: nowrap; text-overflow: ellipsis;
    }
    #source-detail { width: 2fr; padding-left: 1; }
    #source-caption { height: auto; max-height: 3; overflow-y: auto; }
    #source-preview { height: 1fr; min-height: 2; }
    #source-actions { height: 3; margin-top: 1; }
    #source-actions Button { margin-right: 1; }
    Screen.narrow #source-choices, Screen.narrow #source-detail { width: 1fr; }
    Screen.narrow #source-detail { padding-left: 0; }
    """

    def __init__(self, path: str, choices: Sequence[RegionDescriptor]) -> None:
        super().__init__()
        self.path = path
        self.choices = choices
        self.id_counts = Counter(
            choice.id
            for choice in choices
            if choice.identity_known and choice.id is not None
        )
        self.selected: RegionDescriptor | None = None
        self.previewing = False

    def compose(self) -> ComposeResult:
        yield Static(
            f"Choose a treestamp · {safe_text(self.path)}",
            markup=False,
            id="source-title",
        )
        with Horizontal(id="source-panes"):
            yield ListView(
                *(
                    ListItem(Label(self._label(choice), markup=False))
                    for choice in self.choices
                ),
                initial_index=None,
                id="source-choices",
            )
            with Vertical(id="source-detail"):
                yield Static(
                    "Select a treestamp to preview", markup=False, id="source-caption"
                )
                yield TextArea(read_only=True, soft_wrap=False, id="source-preview")
        with Horizontal(id="source-actions"):
            yield Button("Cancel", id="source-back")
            yield Button("Preview", disabled=True, id="source-next")
            yield Button(
                "Open treestamp", variant="primary", disabled=True, id="source-open"
            )

    def _label(self, choice: RegionDescriptor) -> str:
        status = (
            f" · {choice.error}"
            if choice.error
            else " · Duplicate ID"
            if choice.id is not None and self.id_counts[choice.id] > 1
            else ""
        )
        return (
            safe_text(f"{choice.index}. {choice.id or 'Unnamed'}")
            + "\n"
            + safe_text(
                f"{choice.root or 'Unknown root'} · "
                f"lines {choice.start_line}–{choice.end_line}{status}"
            )
        )

    def on_mount(self) -> None:
        self._layout()
        self.query_one(ListView).focus()

    def on_resize(self, event: Resize) -> None:
        if self.query("#source-panes"):
            self._layout()

    def _layout(self) -> None:
        narrow = self.size.width < 80
        self.screen.set_class(narrow, "narrow")
        self.query_one("#source-choices").display = not narrow or not self.previewing
        self.query_one("#source-detail").display = not narrow or self.previewing
        self.query_one("#source-next").display = narrow and not self.previewing
        self.query_one("#source-open").display = not narrow or self.previewing
        self.query_one("#source-back", Button).label = (
            "Back" if narrow and self.previewing else "Cancel"
        )

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        index = event.list_view.index
        if index is None:
            return
        self.selected = self.choices[index]
        choice = self.selected
        self.query_one("#source-caption", Static).update(self._label(choice))
        preview = (
            choice.preview
            or choice.error
            or (
                "Preview unavailable (catalog limit)"
                if choice.preview_truncated
                else ""
            )
        )
        self.query_one(TextArea).load_text(
            "\n".join(safe_text(line) for line in preview.split("\n"))
        )
        self.query_one("#source-next", Button).disabled = False
        self.query_one("#source-open", Button).disabled = bool(choice.error)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        self._preview()

    def _preview(self) -> None:
        if self.selected is None:
            return
        self.previewing = True
        self._layout()
        self.query_one(TextArea).focus()

    def action_source_back(self) -> None:
        if self.size.width < 80 and self.previewing:
            self.previewing = False
            self._layout()
            self.query_one(ListView).focus()
        else:
            self.exit(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if (
            event.button.id == "source-open"
            and self.selected is not None
            and not self.selected.error
        ):
            self.exit(self.selected.index)
        elif event.button.id == "source-next":
            self._preview()
        elif event.button.id == "source-back":
            self.action_source_back()


def choose_source(path: str, choices: Sequence[RegionDescriptor]) -> int | None:
    return SourcePickerApp(path, choices).run()
