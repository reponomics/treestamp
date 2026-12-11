"""Shared presentation for the guided file-writing screens."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeVar

from textual.containers import Vertical
from textual.screen import ModalScreen

if TYPE_CHECKING:
    from textual.events import Resize

Result = TypeVar("Result")


class FlowScreen(ModalScreen[Result]):
    """Keep successive steps on one quiet surface, without stacked frames."""

    DEFAULT_CSS = """
    FlowScreen { align: center middle; background: $background; }
    FlowScreen Toast { visibility: hidden !important; }
    """


class FlowPanel(Vertical):
    """A stable frame with a scrolling body and anchored actions."""

    DEFAULT_CSS = """
    FlowPanel {
        width: 94%; max-width: 96; height: 26; max-height: 95%;
        padding: 1 2; border: round $foreground 25%; background: $surface;
        border-title-color: $text-muted;
    }
    FlowPanel.compact { padding: 0 1; }
    FlowPanel Static { height: auto; }
    FlowPanel .flow-title { text-style: bold; margin-bottom: 1; }
    FlowPanel .flow-context {
        height: 1; color: $text-muted; text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    FlowPanel .flow-body { height: 1fr; min-height: 1; }
    FlowPanel .flow-actions { height: 1; margin-top: 1; }
    FlowPanel .flow-spacer { width: 1fr; height: 1; }
    FlowPanel .flow-hint { color: $text-muted; margin-top: 1; }
    FlowPanel .flow-error { color: $error; height: auto; max-height: 3; }
    FlowPanel Button.-style-default {
        width: auto; min-width: 8; height: 1; border: none;
        padding: 0 2; margin-right: 1; background: $surface-lighten-2;
    }
    FlowPanel Button.-style-default.-primary { background: $primary; }
    FlowPanel Button.-style-default:focus { text-style: bold reverse; }
    FlowPanel Button.-style-default:disabled { background: $boost; }
    FlowPanel Input { margin-bottom: 1; }
    FlowPanel RadioSet { height: auto; border: none; padding: 0; }
    FlowPanel RadioButton { height: 1; padding: 0 1; }
    FlowPanel.compact .flow-title { margin-bottom: 0; }
    FlowPanel.compact Input { margin-bottom: 0; }
    FlowPanel.compact Button { padding: 0 1; }
    """

    def on_resize(self, event: Resize) -> None:
        self.set_class(event.size.height < 22 or event.size.width < 70, "compact")
