"""Textual curation against one fixed Git snapshot."""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, ClassVar

from textual.app import App, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Header, Label, ListItem, ListView, Static

from treestamp.document import ATTRIBUTION_URL
from treestamp.errors import MarkerError, TreestampError
from treestamp.git_status import (
    STRUCTURAL_CHANGES_NOTICE,
    UNTRACKED_DOCUMENT_NOTICE,
    repository_status,
)
from treestamp.model import TEXT_STYLES
from treestamp.tui_chrome import EDITOR_COMMANDS, HELP, EditorFooter
from treestamp.tui_dialogs import (
    ConfirmScreen,
    IdentifierScreen,
    NoticeScreen,
    PreviewScreen,
    PromptScreen,
)
from treestamp.tui_export import SvgExportScreen
from treestamp.tui_insert import InsertDocumentScreen
from treestamp.tui_reconcile import PlacementChoiceScreen, ReconcileScreen
from treestamp.tui_rows import Cursor as Cursor
from treestamp.tui_rows import row_label as _row_label
from treestamp.tui_rows import safe_text as _safe_text
from treestamp.tui_rows import tree_prefixes

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from textual.app import ComposeResult
    from textual.binding import BindingType
    from textual.screen import Screen
    from textual.timer import Timer

    from treestamp.editor import EditorController
    from treestamp.session import TreeSession


STYLES = TEXT_STYLES
STYLE_LABELS = {"unicode": "Unicode", "ascii": "ASCII", "ascii-plus": "ASCII +--"}


def _toggle_counts(session: TreeSession) -> str:
    session.show_counts = not session.show_counts
    return (
        "Counts shown on collapsed directories."
        if session.show_counts
        else "Counts hidden."
    )


def _cycle_style(session: TreeSession) -> str:
    style = STYLES[(STYLES.index(session.settings.style) + 1) % len(STYLES)]
    session.settings = replace(session.settings, style=style)
    return f"Printed style: {style}."


def _toggle_attribution(session: TreeSession) -> str:
    enabled = not session.settings.attribution
    session.settings = replace(session.settings, attribution=enabled)
    return (
        "Attribution trailer included." if enabled else "Attribution trailer removed."
    )


def _toggle_alignment(session: TreeSession) -> str:
    enabled = not session.settings.align_annotations
    session.settings = replace(session.settings, align_annotations=enabled)
    return "Output annotations aligned." if enabled else "Output annotations inline."


class TreestampApp(App[bool]):
    """Edit a TreeSession; File operations are delegated to the controller."""

    TITLE = "treestamp"
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("left", "left", "Close / parent", show=False),
        Binding("right", "right", "Open / child", show=False),
        Binding("space", "toggle_fold", "Expand/collapse", show=False),
        Binding("home", "first", "First", show=False),
        Binding("end", "last", "Last", show=False),
        Binding("pageup", "page(-1)", "Page up", show=False),
        Binding("pagedown", "page(1)", "Page down", show=False),
        Binding("h", "hide", "Hide", tooltip="Hide or unhide the selected entry"),
        Binding("H", "reveal", "Reveal", tooltip="Show or conceal hidden rows"),
        Binding("S", "show_all", "Show all", tooltip="Unhide every entry"),
        Binding("a", "annotate", "Note"),
        Binding("c", "counts", "Counts"),
        Binding("s", "style", "Style"),
        Binding("t", "attribution", "Footer", tooltip="Toggle the attribution trailer"),
        Binding("A", "alignment", "Align", tooltip="Align annotations in output"),
        Binding("I", "identifier", "Treestamp ID", show=False),
        Binding("v", "preview", "Preview"),
        Binding("y", "copy", "Copy MD", tooltip="Copy the complete Markdown treestamp"),
        Binding("e", "svg_export", "SVG", tooltip="Save or copy SVG"),
        Binding("w", "document_write", "Insert"),
        Binding("p", "print", "Print & exit", tooltip="Print the treestamp and exit"),
        Binding("question_mark", "help", "Help", key_display="?"),
        Binding("q,escape", "quit", "Quit"),
    ]
    CSS = """
    Screen { layout: vertical; }
    Header, Header.-tall { height: 1; background: $surface; }
    HeaderIcon { width: 3; color: $accent; }
    HeaderTitle { content-align: left middle; }
    HeaderClockSpace { display: none; }
    #document-context { height: 1; padding: 0 1; background: $surface;
                        color: $text-muted; }
    #document { width: 1fr; text-wrap: nowrap; text-overflow: ellipsis; }
    #save-state { width: auto; padding-left: 2; }
    #save-state.modified { color: $accent; }
    #tree { height: 1fr; background: $background; padding: 0 1; }
    #tree ListItem { height: 1; padding: 0; }
    #tree Label { height: 1; text-wrap: nowrap; }
    #tree .hidden-entry Label { text-style: dim; }
    #attribution { height: auto; margin-top: 1; padding: 0 1; }
    #status, #summary { height: auto; padding: 0 1; }
    #status { color: $text-muted; border-top: solid $primary-muted; }
    #summary { color: $text-muted; }
    #status.error { color: $warning; }
    Footer { background: $surface; }
    """

    def __init__(self, editor: EditorController) -> None:
        super().__init__()
        self.editor = editor
        self.session = editor.state.session
        self.cursor = Cursor(self.session)
        self.tree_view = ListView(id="tree")
        self.attribution_widget = Static(
            f'Maintained with [link="{ATTRIBUTION_URL}"]treestamp[/link]',
            id="attribution",
        )
        self.attribution_widget.display = False
        self.status_widget = Static("", markup=False, id="status")
        self.summary_widget = Static("", id="summary")
        self.document_controls = Static("", markup=False, id="document")
        self.save_state = Static("", markup=False, id="save-state")
        self._rebuilding = False
        self._notified_untracked: set[str] = set()
        self._status_is_error = False
        self._status_timer: Timer | None = None

    def compose(self) -> ComposeResult:
        yield Header(id="title", icon="≡")
        with Horizontal(id="document-context"):
            yield self.document_controls
            yield self.save_state
        yield self.tree_view
        yield self.attribution_widget
        yield self.status_widget
        yield self.summary_widget
        yield EditorFooter(compact=True, show_command_palette=False)

    async def on_mount(self) -> None:
        status = self.editor.state.status
        if not self.session.root.children:
            status = (
                "No staged files beneath this root. "
                "Stage files with git add and reopen."
            )
        elif (
            self.editor.state.source_format == "markdown"
            and not self.editor.state.artifact_warnings
        ):
            self.notify(_safe_text(status), timeout=4)
            status = ""
        await self.refresh_tree(status)
        if self.editor.state.artifact_warnings:
            self._set_status(status, error=True)
        self._notify_repository_state(include_tree=True)
        messages = (
            [self.editor.state.opening_notice]
            if self.editor.state.opening_notice
            else []
        )
        if self.editor.state.source_format == "markdown":
            messages.extend(self.editor.state.artifact_warnings)
        if messages:
            self.push_screen(
                NoticeScreen("\n\n".join(messages)),
                lambda _: self._offer_placement(),
            )
        else:
            self._offer_placement()

    def _notify_repository_state(self, *, include_tree: bool = False) -> None:
        repository = self.editor.state.snapshot.repo
        try:
            status = repository_status(repository)
        except (TreestampError, OSError) as exc:
            self.notify(_safe_text(f"Cannot inspect Git status: {exc}"), timeout=8)
            return
        if include_tree and status.has_unstaged_structure(self.session.settings.root):
            self.notify(STRUCTURAL_CHANGES_NOTICE, title="Staged tree", timeout=10)
        path = self.editor.state.document_path
        if path is None or not path.is_relative_to(self.editor.state.snapshot.root):
            return
        relative = path.relative_to(repository).as_posix()
        captured = self.editor.state.session.entry(
            path.relative_to(self.editor.state.snapshot.root).as_posix()
        )
        if relative in status.tracked or captured is not None:
            self._notified_untracked.discard(relative)
        elif relative not in self._notified_untracked:
            self.notify(
                UNTRACKED_DOCUMENT_NOTICE, title=_safe_text(relative), timeout=10
            )
            self._notified_untracked.add(relative)

    def _set_status(
        self, text: str, *, error: bool = False, transient: bool = True
    ) -> None:
        if self._status_timer is not None:
            self._status_timer.stop()
            self._status_timer = None
        self._status_is_error = error
        self.status_widget.update(_safe_text(text))
        self.status_widget.display = bool(text)
        self.status_widget.set_class(error, "error")
        if text and transient and not error:
            self._status_timer = self.set_timer(6, lambda: self._set_status(""))

    def _set_selection_status(self) -> None:
        if not self._status_is_error:
            self._set_status("Selected: " + (self.cursor.path or "."), transient=False)

    def _sync_cursor(self) -> None:
        self.cursor.selected = self.tree_view.index or 0
        self.cursor.move(0)

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if event.list_view is not self.tree_view or self._rebuilding:
            return
        previous = self.cursor.selected
        self._sync_cursor()
        if self.cursor.selected != previous:
            self._set_selection_status()

    def _tree_items(self) -> list[ListItem]:
        rows = self.session.visible_rows()
        return [
            ListItem(
                Label(
                    _safe_text(prefix + _row_label(node, self.session)), markup=False
                ),
                classes="hidden-entry" if self.session.is_hidden(node.path) else "",
            )
            for (node, _), prefix in zip(rows, tree_prefixes(rows), strict=True)
        ]

    async def refresh_tree(self, status: str | None = None) -> None:
        self._rebuilding = True
        self.cursor.move(0)
        selected = self.cursor.selected
        try:
            await self.tree_view.clear()
            await self.tree_view.extend(self._tree_items())
            self.tree_view.index = selected
        finally:
            self._rebuilding = False
        files, dirs = self.session.hidden_stats()
        self.attribution_widget.display = self.session.settings.attribution
        self._refresh_header()
        self.summary_widget.update(
            f"Counts: {'on' if self.session.show_counts else 'off'} · "
            f"{STYLE_LABELS[self.session.settings.style]} · "
            f"Footer: {'on' if self.session.settings.attribution else 'off'} · "
            f"Align: {'on' if self.session.settings.align_annotations else 'off'} · "
            f"Hidden: {files + dirs}"
        )
        if status is None:
            self._set_selection_status()
        else:
            self._set_status(
                status,
                transient=bool(self.session.root.children),
            )
        self.tree_view.focus()

    def _refresh_header(self) -> None:
        self.sub_title = _safe_text(
            f"{self.editor.state.snapshot.repo.name} · "
            f"Root: {self.session.settings.root}"
        )
        dirty = self.editor.dirty
        if self.editor.state.document_path is not None:
            relative = self.editor.state.document_path.relative_to(
                self.editor.state.snapshot.repo
            )
            container = self.editor.state.source_format.upper()
            context = f"{container} · {relative}"
            state = "Unsaved changes" if dirty else "Saved"
        else:
            context = "New treestamp"
            state = "Modified draft" if dirty else "New draft"
        if self.editor.state.treestamp_id is not None:
            context = f"ID: {self.editor.state.treestamp_id} · {context}"
        self.document_controls.update(_safe_text(context))
        self.document_controls.tooltip = _safe_text(context)
        self.save_state.update(state)
        self.save_state.set_class(dirty, "modified")
        # Update the existing binding, preserving one footer action for this key.
        self._bindings.key_to_bindings["w"] = [
            replace(
                binding,
                description="Save" if self.editor.state.document_path else "Insert",
            )
            for binding in self._bindings.key_to_bindings["w"]
        ]
        self.refresh_bindings()
        self.query_one(EditorFooter).refresh(recompose=True)

    def get_system_commands(self, screen: Screen[object]) -> Iterable[SystemCommand]:
        if screen is not self.screen_stack[0]:
            return
        for action, title, description in EDITOR_COMMANDS:
            if self.check_action(action, ()):
                yield SystemCommand(
                    title, description, partial(self.run_action, action)
                )

    async def _browse(self, operation: Callable[[], None]) -> None:
        self._sync_cursor()
        before = self.session.collapsed.copy()
        accepted, _ = self._apply_edit(operation)
        if not accepted:
            return
        if self.session.collapsed == before:
            self.tree_view.index = self.cursor.selected
            self._set_selection_status()
            return
        await self.refresh_tree()

    def _apply_edit(self, operation: Callable[[], str | None]) -> tuple[bool, str]:
        selected = self.cursor.selected
        try:
            with self.editor.edit():
                message = operation()
        except (TreestampError, OSError, ValueError) as exc:
            self.cursor.selected = selected
            message = f"Edit rejected; draft retained: {exc}"
            self._set_status(message, error=True)
            return False, message
        return True, message or ""

    async def _edit_and_refresh(self, operation: Callable[[], str | None]) -> None:
        accepted, message = self._apply_edit(operation)
        if accepted:
            await self.refresh_tree(message)

    async def action_left(self) -> None:
        await self._browse(self.cursor.left)

    async def action_right(self) -> None:
        await self._browse(self.cursor.right)

    async def action_toggle_fold(self) -> None:
        await self._browse(self.cursor.toggle)

    def _move(self, delta: int) -> None:
        self._sync_cursor()
        self.cursor.move(delta)
        self.tree_view.index = self.cursor.selected
        self._set_selection_status()

    def action_first(self) -> None:
        self._move(-len(self.session.visible_rows()))

    def action_last(self) -> None:
        self._move(len(self.session.visible_rows()))

    def action_page(self, direction: int) -> None:
        self._move(direction * max(1, self.tree_view.size.height - 1))

    async def action_hide(self) -> None:
        self._sync_cursor()
        await self._edit_and_refresh(self.cursor.toggle_hidden)

    async def action_reveal(self) -> None:
        self._sync_cursor()
        await self.refresh_tree(self.cursor.reveal_hidden())

    async def action_show_all(self) -> None:
        self._sync_cursor()
        await self._edit_and_refresh(self.cursor.show_all)

    async def action_counts(self) -> None:
        await self._edit_and_refresh(partial(_toggle_counts, self.session))

    async def action_style(self) -> None:
        await self._edit_and_refresh(partial(_cycle_style, self.session))

    async def action_attribution(self) -> None:
        await self._edit_and_refresh(partial(_toggle_attribution, self.session))

    async def action_alignment(self) -> None:
        await self._edit_and_refresh(partial(_toggle_alignment, self.session))

    def action_identifier(self) -> None:
        self.push_screen(
            IdentifierScreen(
                "Treestamp ID",
                self.editor.state.treestamp_id or "",
                description="Optional; leave blank for an anonymous treestamp.",
                generate=self.editor.identifier_candidate,
            ),
            self._accept_identifier,
        )

    async def _accept_identifier(self, value: str | None) -> None:
        if value is None:
            self._set_status("Treestamp ID edit cancelled.")
            return
        accepted, error = self._apply_edit(
            partial(self.editor.set_identifier, value or None)
        )
        if not accepted:
            self.push_screen(
                IdentifierScreen(
                    "Treestamp ID",
                    value,
                    description=error,
                    generate=self.editor.identifier_candidate,
                ),
                self._accept_identifier,
            )
            return
        await self.refresh_tree("Treestamp ID updated in draft.")

    def action_annotate(self) -> None:
        self._sync_cursor()
        path = self.cursor.path
        self.push_screen(
            PromptScreen("Note", self.session.annotations.get(path, "")),
            partial(self._accept_annotation, path),
        )

    async def _accept_annotation(self, path: str, value: str | None) -> None:
        if value is None:
            self._set_status("Note edit cancelled.")
            return
        accepted, error = self._apply_edit(
            partial(self.session.set_annotation, path, value)
        )
        if not accepted:
            self.push_screen(
                PromptScreen("Note", value, description=error),
                partial(self._accept_annotation, path),
            )
            return
        message = (
            "Note updated in draft." if value.strip() else "Note removed from draft."
        )
        await self.refresh_tree(message)

    def action_preview(self) -> None:
        try:
            text = self.editor.preview()
        except (TreestampError, OSError) as exc:
            self._set_status(f"Cannot preview tree: {exc}", error=True)
            return
        self.push_screen(PreviewScreen("Printed tree preview | no file written", text))

    def action_copy(self) -> None:
        """Copy the complete treestamp; a native tool if present, else OSC 52."""
        try:
            text = self.editor.region_text()
        except (TreestampError, OSError) as exc:
            self._set_status(f"Cannot copy treestamp: {exc}", error=True)
            return
        try:
            self._set_status(self._copy_text(text, "the treestamp"))
        except (TreestampError, OSError, ValueError) as exc:
            self._set_status(str(exc), error=True)

    def _copy_text(self, text: str, label: str) -> str:
        """Report native delivery separately from an unacknowledged OSC 52 request."""
        lines = text.count("\n")
        command = _clipboard_command()
        if command is not None:
            try:
                subprocess.run(  # noqa: S603
                    command, input=text.encode("utf-8"), check=True, timeout=5
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise MarkerError(f"Cannot copy with {command[0]}: {exc}") from exc
            return f"Copied {label} ({lines} lines) with {command[0]}."
        if len(text.encode("utf-8")) > 100_000:
            raise MarkerError(
                "Clipboard output exceeds the 100 KB terminal transport limit"
            )
        self.copy_to_clipboard(text)
        return (
            f"Sent {label} ({lines} lines) to the terminal's clipboard; "
            "paste to confirm your terminal supports it."
        )

    def action_svg_export(self) -> None:
        self.push_screen(
            SvgExportScreen(
                self.editor, self._copy_text, on_saved=self._notify_repository_state
            ),
            self._after_export,
        )

    async def _after_export(self, message: str | None) -> None:
        selected = self.cursor.path
        self.session = self.editor.state.session
        self.cursor.session = self.session
        self.cursor.repair(selected)
        await self.refresh_tree(message or "SVG export cancelled; draft retained.")
        self._notify_repository_state()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "command_palette":
            return len(self.screen_stack) == 1
        return True

    def action_help(self) -> None:
        lines = list(HELP)
        if self.editor.state.document_path is not None:
            index = lines.index("OUTPUT") + 1
            lines.insert(index, "w               Write back to the loaded document")
        else:
            index = lines.index("OUTPUT") + 1
            lines.insert(
                index, "w               Insert into a document at a selected line"
            )
        self.push_screen(
            PreviewScreen("Keyboard shortcuts", "\n".join(lines), soft_wrap=True)
        )

    def _offer_placement(self) -> None:
        state = self.editor.state.reconciliation
        if state is None or not state.total:
            self.editor.state.reconciliation = None
            return
        self.push_screen(PlacementChoiceScreen(state.total), self._accept_placement)

    async def _accept_placement(self, accepted: bool | None) -> None:
        if accepted:
            self.push_screen(ReconcileScreen(self.editor), self._after_reconcile)
        else:
            await self._after_reconcile(
                "Continued without these notes. w writes the draft."
            )

    async def _after_reconcile(self, status: str | None) -> None:
        # Placement belongs to loading, not the subsequent editing session.
        self.editor.state.reconciliation = None
        await self.refresh_tree(status or "")

    async def action_document_write(self) -> None:
        path = self.editor.state.document_path
        if path is None:
            self.push_screen(InsertDocumentScreen(self.editor), self._after_insert)
            return
        try:
            destination = str(path.relative_to(self.editor.state.snapshot.repo))
            message = self.editor.write(destination)
        except (TreestampError, OSError, ValueError) as exc:
            self._set_status(f"Write failed: {exc}", error=True)
            return
        await self.refresh_tree(message)
        self._notify_repository_state()

    async def _after_insert(self, message: str | None) -> None:
        await self.refresh_tree(message or "Insertion cancelled; draft retained.")
        self._notify_repository_state()

    async def action_quit(self) -> None:
        if self.editor.dirty:
            self.push_screen(
                ConfirmScreen(
                    "Discard unwritten changes and quit?",
                    accept_label="Discard",
                    cancel_label="Keep editing",
                ),
                self._confirm_quit,
            )
        else:
            self.exit(False)

    def _confirm_quit(self, confirmed: bool | None) -> None:
        if confirmed:
            self.exit(False)
        else:
            self._set_status("Quit cancelled; draft retained.")

    def action_print(self) -> None:
        try:
            self.editor.region_text()
        except (TreestampError, OSError) as exc:
            self._set_status(f"Cannot print tree: {exc}", error=True)
            return
        self.exit(True)


def _clipboard_command() -> list[str] | None:
    """A native clipboard writer on PATH, if any; the terminal is the fallback."""
    candidates = (
        [["pbcopy"]]
        if sys.platform == "darwin"
        else [["clip"]]
        if sys.platform.startswith("win")
        else [
            ["wl-copy"],
            ["xclip", "-selection", "clipboard"],
            ["xsel", "--clipboard", "--input"],
        ]
    )
    for command in candidates:
        if shutil.which(command[0]):
            return command
    return None


def explore(editor: EditorController) -> bool:
    return bool(TreestampApp(editor).run())
