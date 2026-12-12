"""Presentation of the sequential appearance, output and destination steps."""

from __future__ import annotations

from typing import TYPE_CHECKING

from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Checkbox, Input, RadioButton, RadioSet, Static

from treestamp.tui_export_steps import SvgDirectoryTree
from treestamp.tui_flow import FlowPanel
from treestamp.tui_rows import safe_text

if TYPE_CHECKING:
    from pathlib import Path

    from textual.app import ComposeResult

    from treestamp.svg_metadata import SvgAppearance

EXPORT_CSS = """
#svg-theme-step, #svg-action-step, #svg-save-step { height: 1fr; }
#svg-action-step, #svg-save-step { display: none; }
#svg-theme-body, #svg-action-body, #svg-save-fields { height: 1fr; }
#svg-export-theme { margin: 1 0; }
#svg-action-body Button { margin-top: 1; }
#svg-action-theme { margin-bottom: 1; }
#svg-export-directories { height: 1fr; min-height: 2; margin: 1 0; }
#svg-export-error, #svg-action-error { display: none; }
#svg-export-destination { height: 1; text-wrap: nowrap;
                          text-overflow: ellipsis; color: $text-muted; }
FlowPanel.compact #svg-export-directories { margin: 0; }
"""


def export_form(
    initial: str, appearance: SvgAppearance, repository: Path
) -> ComposeResult:
    with FlowPanel(id="svg-export-panel") as panel:
        panel.border_title = "Export SVG"
        with Vertical(id="svg-theme-step"):
            yield Static("Choose an appearance", classes="flow-title")
            with VerticalScroll(id="svg-theme-body", classes="flow-body"):
                with RadioSet(id="svg-export-theme", compact=True):
                    for theme in ("adaptive", "light", "dark"):
                        yield RadioButton(
                            theme.title(),
                            value=appearance.theme == theme,
                            id=f"theme-{theme}",
                        )
                yield Checkbox(
                    "File-type icons", value=appearance.icons, id="svg-icons"
                )
                yield Static("", markup=False, id="svg-theme-help", classes="flow-hint")
            with Horizontal(id="svg-theme-actions", classes="flow-actions"):
                yield Button("Cancel", id="svg-theme-cancel", compact=True)
                yield Static(classes="flow-spacer")
                yield Button(
                    "Continue", variant="primary", id="svg-theme-next", compact=True
                )
        with Vertical(id="svg-action-step"):
            yield Static("Save or copy the SVG?", classes="flow-title")
            with VerticalScroll(id="svg-action-body", classes="flow-body"):
                yield Static(
                    "", markup=False, id="svg-action-theme", classes="flow-context"
                )
                yield Button(
                    "Save SVG to file",
                    variant="primary",
                    id="svg-action-save",
                    compact=True,
                )
                yield Static(
                    "Continue to staging and document insertion.",
                    classes="flow-hint",
                )
                yield Button("Copy SVG source", id="svg-export-copy", compact=True)
                yield Static(
                    "", markup=False, id="svg-action-error", classes="flow-error"
                )
            with Horizontal(classes="flow-actions"):
                yield Button("Back", id="svg-action-back", compact=True)
                yield Static(classes="flow-spacer")
                yield Button("Cancel", id="svg-action-cancel", compact=True)
        with Vertical(id="svg-save-step"):
            yield Static("Choose where to save", classes="flow-title")
            with VerticalScroll(id="svg-save-fields", classes="flow-body"):
                root = safe_text(str(repository))
                yield Static(
                    f"Repository root: {root}", markup=False, classes="flow-context"
                ).with_tooltip(root)
                yield SvgDirectoryTree(repository)
                yield Static("SVG path · relative to repository root", markup=False)
                yield Input(initial, placeholder="treestamp.svg", id="svg-export-path")
                yield Static("", markup=False, id="svg-export-destination")
                yield Static(
                    "", markup=False, id="svg-export-error", classes="flow-error"
                )
            with Horizontal(id="svg-export-actions", classes="flow-actions"):
                yield Button("Back", id="svg-export-back", compact=True)
                yield Button("Cancel", id="svg-export-cancel", compact=True)
                yield Static(classes="flow-spacer")
                yield Button(
                    "Save SVG",
                    variant="primary",
                    id="svg-export-save",
                    compact=True,
                )
