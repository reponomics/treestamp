"""Help and discoverable commands for the terminal editor."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.cells import cell_len
from textual.widgets import Footer

if TYPE_CHECKING:
    from textual.app import ComposeResult
    from textual.events import Resize


class EditorFooter(Footer):
    """Keep native clickable bindings visible by wrapping them into a grid."""

    DEFAULT_CSS = """
    EditorFooter { layout: grid; height: auto; grid-columns: 1fr; grid-rows: 1; }
    EditorFooter FooterKey { width: 1fr; }
    """

    def compose(self) -> ComposeResult:
        yield from super().compose()
        self._fit_columns(self.size.width or self.app.size.width)

    def on_resize(self, event: Resize) -> None:
        self._fit_columns(event.size.width)

    def _fit_columns(self, width: int) -> None:
        # Size each column to its own labels instead of letting the longest
        # action widen every column and force unnecessary footer rows.
        widths = [
            cell_len(self.app.get_key_display(binding))
            + cell_len(binding.description)
            + 2
            for _, binding, _, _ in self.screen.active_bindings.values()
            if binding.show
        ]
        for columns in range(len(widths), 0, -1):
            sizes = [max(widths[column::columns]) for column in range(columns)]
            if sum(sizes) <= width:
                self.styles.grid_size_columns = columns
                self.styles.grid_columns = " ".join(str(size) for size in sizes)
                return
        self.styles.grid_size_columns = 1
        self.styles.grid_columns = "1fr"


HELP = (
    "Edit your tree, then write, copy, or print the complete treestamp.",
    "The tree describes the staged file structure.",
    "SVG export can add its new path with your approval; other paths stay fixed.",
    "",
    "NAVIGATE",
    "Up / Down       Select an entry",
    "Right           Expand a directory or move to its first child",
    "Left            Collapse a directory or move to its parent",
    "Space           Toggle directory expansion",
    "Home / End      Select the first / last row",
    "Page Up / Down  Move the selection up / down by a page",
    "",
    "EDIT",
    "h               Hide or unhide the selected entry",
    "a               Edit the selected entry's note",
    "S               Unhide all entries",
    "",
    "VIEW AND APPEARANCE",
    "H               Show or conceal hidden entries in the editor",
    "                This does not change which entries are printed.",
    "c               Show or hide counts on collapsed directories",
    "s               Cycle Unicode, ASCII, and ASCII +-- styles",
    "t               Include or remove the Maintained with treestamp trailer",
    "A               Align annotations in printed and SVG output",
    "I               Set, change, or clear the treestamp ID",
    "",
    "OUTPUT",
    "v               Preview the printed tree",
    "y               Copy the complete Markdown treestamp",
    "e               Save SVG, insert an image link, or copy SVG",
    "p               Print the complete treestamp and exit",
    "",
    "?               Show this help",
    "Ctrl+P          Search editor commands",
    "q / Esc         Quit; confirm if there are unwritten changes",
    "",
    "ON DOCUMENT LOAD",
    "If saved paths are gone, choose where their notes belong in the new tree.",
    "One source stays at the top; navigate only the destination tree.",
    "Enter transfers; s skips; u undoes the last transfer decision.",
    "Directories carry matching notes recursively by relative path.",
    "Browsing folders leaves the draft unchanged. Transfer reveals the target.",
    "Transfer ends before editing. Skipped notes are left out.",
    "",
    "Collapsing a folder preserves its curation during this session.",
    "Reopening restores only printed rows and recorded hiding.",
)

# Actions route through the app's existing handlers and availability checks.
EDITOR_COMMANDS = (
    (
        "identifier",
        "Set treestamp ID",
        "Assign, change, or clear this treestamp's optional ID",
    ),
    ("hide", "Hide / unhide selected entry", "Change whether this entry is printed"),
    ("annotate", "Edit selected entry's note", "Add, change, or remove its annotation"),
    (
        "reveal",
        "Show / conceal hidden entries",
        "Inspect hidden rows without changing output",
    ),
    (
        "show_all",
        "Unhide all entries",
        "Include every entry, preserving directory expansion",
    ),
    (
        "toggle_fold",
        "Expand / collapse selected directory",
        "Change the tree's level of detail",
    ),
    (
        "counts",
        "Toggle directory counts",
        "Show or hide counts on collapsed directories",
    ),
    (
        "style",
        "Switch tree branch style",
        "Change the printed tree characters",
    ),
    (
        "attribution",
        "Toggle attribution footer",
        "Include or remove Maintained with treestamp",
    ),
    (
        "alignment",
        "Toggle output annotation alignment",
        "Align annotations in printed and SVG output",
    ),
    (
        "preview",
        "Preview printed tree",
        "Inspect the current output without writing a file",
    ),
    (
        "copy",
        "Copy Markdown treestamp",
        "Copy the complete block, including its markers",
    ),
    ("svg_export", "Export SVG", "Save SVG, insert its image link, or copy SVG source"),
    (
        "document_write",
        "Write to document",
        "Insert a new treestamp or update the loaded document",
    ),
    (
        "print",
        "Print treestamp and exit",
        "Write the complete block to standard output",
    ),
    ("help", "Keyboard shortcuts", "Show navigation, editing, and output commands"),
    (
        "change_theme",
        "Change application theme",
        "Change terminal colors without changing output",
    ),
    ("quit", "Quit editor", "Confirm before discarding unwritten changes"),
)
