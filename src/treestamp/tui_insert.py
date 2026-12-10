"""Choose an existing document and a source line for a new treestamp."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, ClassVar

from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import Button, DirectoryTree, Input, Static, TextArea, Tree

from treestamp.errors import TreestampError
from treestamp.git_status import UNTRACKED_DOCUMENT_NOTICE, repository_status
from treestamp.tui_flow import FlowPanel, FlowScreen
from treestamp.tui_rows import safe_text

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from textual.app import ComposeResult
    from textual.binding import BindingType
    from textual.screen import ModalScreen

    from treestamp.document import DocumentSnapshot
    from treestamp.editor import EditorController


DOCUMENT_SUFFIXES = frozenset(
    {".md", ".markdown", ".mdown", ".mkd", ".txt", ".rst", ".adoc"}
)


def is_document_name(path: str) -> bool:
    name = PurePosixPath(path)
    return name.suffix.lower() in DOCUMENT_SUFFIXES or name.name.lower() == "readme"


class DocumentTree(DirectoryTree):
    """Browse indexed and non-ignored untracked files and their ancestors."""

    def __init__(self, root: Path, visible: frozenset[str]) -> None:
        super().__init__(root, id="insert-files")
        self.repository = root
        self.allowed_paths = visible
        self.show_all = False

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return (
            path
            for path in paths
            if path.name != ".git"
            and path.relative_to(self.repository).as_posix() in self.allowed_paths
            and (path.is_dir() or self.show_all or is_document_name(path.name))
        )


class InsertDocumentScreen(FlowScreen[str | None]):
    """Select an existing document within the target repository."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    #insert-document-root { height: 1; text-wrap: nowrap; text-overflow: ellipsis; }
    #insert-document-path { margin-bottom: 1; }
    #insert-files { height: 1fr; min-height: 2; background: $surface; }
    #insert-filter { height: 1; margin-bottom: 1; }
    #insert-filter-label { width: 1fr; color: $text-muted; }
    #insert-document-error { display: none; max-height: 2; overflow-y: auto; }
    #insert-document-actions Button { min-width: 8; }
    FlowPanel.compact #insert-document-path { margin-bottom: 0; }
    FlowPanel.compact #insert-filter { margin-bottom: 0; }
    """

    def __init__(
        self,
        editor: EditorController,
        *,
        insert: Callable[[DocumentSnapshot, int], str] | None = None,
        title: str = "Insert treestamp",
        preview: Callable[[DocumentSnapshot], str] | None = None,
        cancel_label: str = "Cancel",
        next_screen: Callable[[DocumentSnapshot, bool], ModalScreen[str | None]]
        | None = None,
    ) -> None:
        super().__init__()
        self.editor = editor
        self.insert = insert or editor.insert
        self.title_text = title
        self.preview = preview
        self.next_screen = next_screen
        self.cancel_label = cancel_label
        self.git_error = ""
        self.repository_status = None
        try:
            self.repository_status = repository_status(editor.state.snapshot.repo)
        except (TreestampError, OSError) as exc:
            self.git_error = f"Cannot read Git file visibility: {exc}"

    def compose(self) -> ComposeResult:
        repository = self.editor.state.snapshot.repo
        with FlowPanel(id="insert-document-panel"):
            yield Static("Choose a document", classes="flow-title")
            yield Static(
                f"Repository root: {safe_text(str(repository))}",
                markup=False,
                id="insert-document-root",
                classes="flow-context",
            )
            yield Static("Document path · relative to repository root", markup=False)
            yield Input(
                self.suggested_document(),
                placeholder="README.md",
                id="insert-document-path",
                compact=True,
            )
            yield DocumentTree(
                repository,
                self.repository_status.visible_paths()
                if self.repository_status
                else frozenset(),
            )
            with Horizontal(id="insert-filter"):
                yield Static("Markdown & text documents", id="insert-filter-label")
                yield Button("Show all files", id="insert-all-files", compact=True)
            yield Static(
                "", markup=False, id="insert-document-error", classes="flow-error"
            )
            with Horizontal(id="insert-document-actions", classes="flow-actions"):
                yield Button(self.cancel_label, id="insert-cancel", compact=True)
                yield Static("", classes="flow-spacer")
                yield Button(
                    "Choose document",
                    variant="primary",
                    id="insert-choose",
                    compact=True,
                    disabled=not self.suggested_document(),
                )

    def suggested_document(self) -> str:
        if self.repository_status is None:
            return ""
        candidates = self.repository_status.tracked | self.repository_status.untracked
        return next(
            (name for name in sorted(candidates) if name.lower() == "readme.md"), ""
        )

    def on_mount(self) -> None:
        self.query_one(FlowPanel).border_title = self.title_text
        root = self.query_one("#insert-document-root", Static)
        root.tooltip = safe_text(str(self.editor.state.snapshot.repo))
        field = self.query_one(Input)
        (field if field.value else self.query_one(DirectoryTree)).focus()
        if self.git_error:
            self.show_error(self.git_error)

    def show_error(self, message: str) -> None:
        error = self.query_one("#insert-document-error", Static)
        error.update(safe_text(message))
        error.display = True

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted[object]) -> None:
        node = self.query_one(DirectoryTree).cursor_node
        if node is not None and node.data is not None and node.data.path.is_file():
            self.query_one(Input).value = node.data.path.relative_to(
                self.editor.state.snapshot.repo
            ).as_posix()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.query_one("#insert-choose", Button).disabled = not event.value
        self.query_one("#insert-document-error", Static).display = False

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.choose()

    def on_directory_tree_file_selected(
        self, event: DirectoryTree.FileSelected
    ) -> None:
        event.stop()
        self.choose(event.path)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "insert-choose":
            self.choose()
        elif event.button.id == "insert-all-files":
            tree = self.query_one(DocumentTree)
            tree.show_all = not tree.show_all
            tree.reload()
            event.button.label = "Show documents" if tree.show_all else "Show all files"
            self.query_one("#insert-filter-label", Static).update(
                "All non-ignored files"
                if tree.show_all
                else "Markdown & text documents"
            )
            tree.focus()
        else:
            self.action_cancel()

    def choose(self, path: Path | None = None) -> None:
        try:
            relative = (
                path.relative_to(self.editor.state.snapshot.repo).as_posix()
                if path is not None
                else self.query_one(Input).value
            )
            saved = self.editor.insertion_destination(relative)
        except (TreestampError, OSError, ValueError) as exc:
            self.show_error(f"Cannot open document: {exc}")
            return
        self.query_one("#insert-document-error", Static).display = False
        untracked = (
            self.repository_status is not None
            and saved.path.is_relative_to(self.editor.state.snapshot.root)
            and saved.path.relative_to(self.editor.state.snapshot.repo).as_posix()
            not in self.repository_status.tracked
        )
        screen = (
            self.next_screen(saved, untracked)
            if self.next_screen is not None
            else InsertLineScreen(
                self.editor,
                saved,
                insert=self.insert,
                title=self.title_text,
                preview=self.preview,
                untracked=untracked,
            )
        )
        self.app.push_screen(screen, self.after_line)

    def after_line(self, message: str | None) -> None:
        if message is not None:
            self.dismiss(message)

    def action_cancel(self) -> None:
        self.dismiss(None)


class InsertionSource(TextArea):
    """Keep the chosen insertion boundary visible when the terminal resizes."""

    def on_resize(self) -> None:
        self.call_after_refresh(self.scroll_cursor_visible)


class InsertLineScreen(FlowScreen[str | None]):
    """A read-only source view whose cursor selects the insertion boundary."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "back", "Back", priority=True),
        Binding("enter", "insert", "Insert", priority=True),
    ]
    DEFAULT_CSS = """
    #insert-source { height: 1fr; min-height: 3; border: round $border; }
    #insert-source:focus { border: round $primary; }
    #insert-source .text-area--cursor-line { background: $primary 20%; }
    #insert-preview { height: auto; max-height: 2; overflow-y: auto;
                      padding: 0 1; background: $primary 10%; }
    #insert-reopen { display: none; width: auto; }
    #insert-position { height: 1; color: $primary; text-style: bold; }
    #insert-line-error { max-height: 2; overflow-y: auto; display: none; }
    #insert-line-actions Button { min-width: 8; padding: 0 1; margin-right: 1; }
    #insert-tracking-notice { height: auto; max-height: 2; color: $text-muted; }
    FlowPanel.compact #insert-source { border: none; }
    FlowPanel.compact #insert-preview {
        max-height: 1; text-wrap: nowrap; text-overflow: ellipsis;
    }
    FlowPanel.compact #insert-tracking-notice {
        height: 1; text-wrap: nowrap; text-overflow: ellipsis;
    }
    """

    def __init__(
        self,
        editor: EditorController,
        saved: DocumentSnapshot,
        *,
        insert: Callable[[DocumentSnapshot, int], str] | None = None,
        title: str = "Insert treestamp",
        preview: Callable[[DocumentSnapshot], str] | None = None,
        untracked: bool = False,
    ) -> None:
        super().__init__()
        self.editor = editor
        self.insert = insert or editor.insert
        self.title_text = title
        self.preview = preview
        self.saved = saved
        self.untracked = untracked
        text = saved.content.decode("utf-8-sig")
        self.line_count = len(text.splitlines())
        # Include a selectable EOF row even when the file has no final newline.
        self.source = text + ("\n" if text and not text.endswith("\n") else "")

    def compose(self) -> ComposeResult:
        path = self.saved.path.relative_to(self.editor.state.snapshot.repo)
        with FlowPanel(id="insert-line-panel"):
            yield Static("Choose where to insert", classes="flow-title")
            yield Static(safe_text(str(path)), markup=False, classes="flow-context")
            if self.untracked:
                yield Static(
                    UNTRACKED_DOCUMENT_NOTICE,
                    markup=False,
                    id="insert-tracking-notice",
                )
            yield InsertionSource(
                self.source,
                read_only=True,
                show_line_numbers=True,
                soft_wrap=False,
                id="insert-source",
            )
            yield Static("", markup=False, id="insert-position")
            if self.preview is not None:
                yield Static(
                    safe_text(self.preview(self.saved)),
                    markup=False,
                    id="insert-preview",
                )
            yield Static("", markup=False, id="insert-line-error", classes="flow-error")
            yield Button("Reopen document", id="insert-reopen", compact=True)
            with Horizontal(id="insert-line-actions", classes="flow-actions"):
                yield Button("Back", id="insert-back", compact=True)
                yield Button("End of file", id="insert-end", compact=True)
                yield Static("", classes="flow-spacer")
                yield Button(
                    "Insert image" if self.preview is not None else "Insert treestamp",
                    variant="primary",
                    id="insert-write",
                    compact=True,
                )

    def on_mount(self) -> None:
        self.query_one(FlowPanel).border_title = self.title_text
        self.query_one(TextArea).focus()
        if self.preview is not None:
            self.query_one("#insert-preview").tooltip = safe_text(
                self.preview(self.saved)
            )
        if self.untracked:
            self.query_one(
                "#insert-tracking-notice"
            ).tooltip = UNTRACKED_DOCUMENT_NOTICE
        self.update_position()

    def on_text_area_selection_changed(self, event: TextArea.SelectionChanged) -> None:
        self.update_position()

    @property
    def selected_line(self) -> int:
        return min(self.query_one(TextArea).cursor_location[0], self.line_count)

    def update_position(self) -> None:
        line = self.selected_line
        message = (
            "Append to document"
            if line == self.line_count
            else f"Insert before line {line + 1}"
        )
        self.query_one("#insert-position", Static).update(message)
        self.query_one(TextArea).border_subtitle = "Insert above highlighted line"

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "insert-write":
            self.action_insert()
        elif event.button.id == "insert-reopen":
            self.reopen_document()
        elif event.button.id == "insert-end":
            area = self.query_one(TextArea)
            area.move_cursor((self.line_count, 0))
            area.focus()
        else:
            self.action_back()

    def action_insert(self) -> None:
        try:
            message = self.insert(self.saved, self.selected_line)
        except (TreestampError, OSError, ValueError) as exc:
            error = self.query_one("#insert-line-error", Static)
            changed = self.document_changed()
            message = (
                "The document changed. Reopen it to choose a line again."
                if changed
                else f"Insert failed: {exc}"
            )
            error.update(safe_text(message))
            error.tooltip = safe_text(str(exc))
            self.query_one("#insert-reopen", Button).display = changed
            error.display = True
            return
        self.dismiss(message)

    def document_changed(self) -> bool:
        path = self.saved.path.relative_to(self.editor.state.snapshot.repo).as_posix()
        try:
            return self.editor.insertion_destination(path) != self.saved
        except (TreestampError, OSError, ValueError):
            return True

    def reopen_document(self) -> None:
        path = self.saved.path.relative_to(self.editor.state.snapshot.repo).as_posix()
        try:
            saved = self.editor.insertion_destination(path)
        except (TreestampError, OSError, ValueError) as exc:
            self.query_one("#insert-line-error", Static).update(
                safe_text(
                    "Cannot reopen document: "
                    + str(exc).removeprefix(str(self.saved.path) + ": ")
                )
            )
            return
        self.saved = saved
        text = saved.content.decode("utf-8-sig")
        self.line_count = len(text.splitlines())
        self.source = text + ("\n" if text and not text.endswith("\n") else "")
        self.query_one(TextArea).load_text(self.source)
        self.query_one("#insert-line-error", Static).display = False
        self.query_one("#insert-reopen", Button).display = False
        self.query_one(TextArea).focus()
        self.update_position()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "insert":
            return self.query_one(TextArea).has_focus
        return True

    def action_back(self) -> None:
        self.dismiss(None)
