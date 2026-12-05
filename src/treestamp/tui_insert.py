"""Choose an existing document and a source line for a new treestamp."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Static, TextArea, Tree

from treestamp.errors import TreestampError
from treestamp.git_status import UNTRACKED_DOCUMENT_NOTICE, repository_status
from treestamp.tui_rows import safe_text

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from textual.app import ComposeResult
    from textual.binding import BindingType

    from treestamp.document import DocumentSnapshot
    from treestamp.editor import EditorController


class DocumentTree(DirectoryTree):
    """Browse indexed and non-ignored untracked files and their ancestors."""

    def __init__(self, root: Path, visible: frozenset[str]) -> None:
        super().__init__(root, id="insert-files")
        self.repository = root
        self.allowed_paths = visible

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return (
            path
            for path in paths
            if path.name != ".git"
            and path.relative_to(self.repository).as_posix() in self.allowed_paths
        )


class InsertDocumentScreen(ModalScreen[str | None]):
    """Select an existing document within the target repository."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    InsertDocumentScreen { align: center middle; }
    #insert-document-panel { width: 95%; height: 95%; padding: 0 1;
                             border: round $accent; background: $surface; }
    #insert-files { height: 1fr; }
    #insert-document-error { height: auto; color: $warning; display: none; }
    #insert-document-actions { height: auto; }
    #insert-document-actions Button { min-width: 10; height: 1; border: none; }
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
        with Vertical(id="insert-document-panel"):
            yield Static(f"{self.title_text} · Choose a document", markup=False)
            yield Static(
                f"Repository: {safe_text(str(self.editor.state.snapshot.repo))}",
                markup=False,
            )
            yield DocumentTree(
                self.editor.state.snapshot.repo,
                self.repository_status.visible_paths()
                if self.repository_status
                else frozenset(),
            )
            yield Static("", markup=False, id="insert-document-error")
            with Horizontal(id="insert-document-actions"):
                yield Button(
                    "Enter Choose file",
                    variant="primary",
                    id="insert-choose",
                    disabled=True,
                )
                yield Button(f"Esc {self.cancel_label}", id="insert-cancel")

    def on_mount(self) -> None:
        self.query_one(DirectoryTree).focus()
        if self.git_error:
            error = self.query_one("#insert-document-error", Static)
            error.update(safe_text(self.git_error))
            error.display = True

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted[object]) -> None:
        tree = self.query_one(DirectoryTree)
        node = tree.cursor_node
        self.query_one("#insert-choose", Button).disabled = not (
            node is not None and node.data is not None and node.data.path.is_file()
        )

    def on_directory_tree_file_selected(
        self, event: DirectoryTree.FileSelected
    ) -> None:
        event.stop()
        self.choose(event.path)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "insert-choose":
            self.choose()
        else:
            self.action_cancel()

    def choose(self, path: Path | None = None) -> None:
        node = self.query_one(DirectoryTree).cursor_node
        if path is None and node is not None and node.data is not None:
            path = node.data.path
        try:
            if path is None or path.is_dir():
                raise ValueError("Select an existing document")
            saved = self.editor.insertion_destination(
                path.relative_to(self.editor.state.snapshot.repo).as_posix()
            )
        except (TreestampError, OSError, ValueError) as exc:
            error = self.query_one("#insert-document-error", Static)
            error.update(safe_text(f"Cannot open document: {exc}"))
            error.display = True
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


class InsertLineScreen(ModalScreen[str | None]):
    """A read-only source view whose cursor selects the insertion boundary."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "back", "Back", priority=True),
        Binding("enter", "insert", "Insert", priority=True),
    ]
    DEFAULT_CSS = """
    InsertLineScreen { align: center middle; }
    #insert-line-panel { width: 95%; height: 95%; padding: 0 1;
                         border: round $accent; background: $surface; }
    #insert-source { height: 1fr; min-height: 1; }
    #insert-preview { height: auto; max-height: 3; overflow-y: auto; }
    #insert-reopen { display: none; height: 1; width: auto; border: none; }
    #insert-position, #insert-line-error { height: auto; }
    #insert-position { color: $accent; }
    #insert-line-error { max-height: 2; overflow-y: auto; }
    #insert-line-error { color: $warning; display: none; }
    #insert-line-actions { height: auto; }
    #insert-line-actions Button { min-width: 8; height: 1; border: none; }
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
        with Vertical(id="insert-line-panel"):
            yield Static(f"{self.title_text} · {safe_text(str(path))}", markup=False)
            if self.untracked:
                yield Static(
                    UNTRACKED_DOCUMENT_NOTICE,
                    markup=False,
                    id="insert-tracking-notice",
                )
            if self.preview is not None:
                yield Static(
                    safe_text(self.preview(self.saved)),
                    markup=False,
                    id="insert-preview",
                )
            yield TextArea(
                self.source,
                read_only=True,
                show_line_numbers=True,
                soft_wrap=False,
                id="insert-source",
            )
            yield Static("", markup=False, id="insert-position")
            yield Static("", markup=False, id="insert-line-error")
            yield Button("Reopen document", id="insert-reopen")
            with Horizontal(id="insert-line-actions"):
                yield Button(
                    "Enter Insert",
                    variant="primary",
                    id="insert-write",
                )
                yield Button("End of file", id="insert-end")
                yield Button("Esc Back", id="insert-back")

    def on_mount(self) -> None:
        self.query_one(TextArea).focus()
        self.update_position()

    def on_text_area_selection_changed(self, event: TextArea.SelectionChanged) -> None:
        self.update_position()

    @property
    def selected_line(self) -> int:
        return min(self.query_one(TextArea).cursor_location[0], self.line_count)

    def update_position(self) -> None:
        line = self.selected_line
        message = (
            "Insert at end of file"
            if line == self.line_count
            else f"Insert at line {line + 1}"
        )
        self.query_one("#insert-position", Static).update(message)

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
