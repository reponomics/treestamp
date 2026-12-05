"""Choose SVG appearance, save or copy, and optionally insert an image reference."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, ClassVar

from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DirectoryTree,
    Input,
    RadioButton,
    RadioSet,
    Static,
    Tree,
)

from treestamp.artifacts import capture_export_destination, is_source_destination
from treestamp.document import publish_write
from treestamp.errors import TreestampError
from treestamp.git_status import UNTRACKED_DOCUMENT_NOTICE, repository_status
from treestamp.gitio import _decode, _git, document_path
from treestamp.svg_insertion import SvgInsertion
from treestamp.tui_dialogs import ConfirmScreen
from treestamp.tui_insert import InsertDocumentScreen
from treestamp.tui_rows import safe_text
from treestamp.tui_svg_link import SvgLinkScreen

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from textual.app import ComposeResult
    from textual.binding import BindingType

    from treestamp.document import DocumentSnapshot, PreparedWrite
    from treestamp.editor import EditorController


class SvgDirectoryTree(DirectoryTree):
    """Include empty directories, but omit ignored directories and symlinks."""

    def __init__(self, repository: Path) -> None:
        super().__init__(repository, id="svg-export-directories")
        self.repository = repository
        self.error = ""
        self.allowed_paths: frozenset[str] = frozenset()
        self.ignored: tuple[str, ...] = ()
        try:
            self.allowed_paths = repository_status(repository).visible_paths()
            raw = _git(
                repository,
                "ls-files",
                "--others",
                "--ignored",
                "--exclude-standard",
                "--directory",
                "-z",
            )
            self.ignored = tuple(_decode(p).rstrip("/") for p in raw.split(b"\0") if p)
        except (TreestampError, OSError) as exc:
            self.error = f"Cannot read Git file visibility: {exc}"

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        if self.error:
            return []
        return [path for path in paths if self.allowed_directory(path)]

    def allowed_directory(self, path: Path) -> bool:
        if path.name == ".git" or path.is_symlink() or not path.is_dir():
            return False
        relative = path.relative_to(self.repository).as_posix()
        if relative in self.allowed_paths:
            return True
        return not any(
            relative == p or relative.startswith(p + "/") for p in self.ignored
        )


class AddImageScreen(ConfirmScreen):
    """The SVG already exists; Yes begins optional document insertion."""

    DEFAULT_CSS = """
    #svg-add-actions { height: 1; margin-top: 1; }
    #svg-add-actions Button { height: 1; min-width: 8; border: none; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(classes="confirm-panel"):
            yield Static(self.message, markup=False, id="confirmation")
            with Horizontal(id="svg-add-actions"):
                yield Button("Yes", variant="primary", id="svg-add-yes")
                yield Button("No", id="svg-add-no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == "svg-add-yes")


class SvgExportScreen(ModalScreen[str | None]):
    """A completed save remains successful when optional insertion is cancelled."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "back", "Back")]
    DEFAULT_CSS = """
    SvgExportScreen { align: center middle; }
    #svg-export-panel { width: 95%; height: 95%; max-width: 100; padding: 0 1;
                        border: round $accent; background: $surface; }
    #svg-export-panel Static { height: auto; }
    #svg-export-panel.choosing-theme { width: 90%; max-width: 76;
                                       height: auto; max-height: 95%; padding: 0 2; }
    #svg-theme-step { height: auto; }
    #svg-theme-actions { margin-top: 1; }
    #svg-export-panel.choosing-theme Button { width: auto; margin-right: 2; }
    #svg-export-theme { height: auto; }
    #svg-save-step { display: none; height: 1fr; }
    #svg-export-directories { height: 1fr; min-height: 2; }
    #svg-export-actions, #svg-theme-actions { height: 1; }
    #svg-export-panel Button { min-width: 8; width: 1fr; height: 1; border: none; }
    #svg-export-error { color: $warning; display: none; }
    """

    def __init__(
        self,
        editor: EditorController,
        copy: Callable[[str, str], str],
        *,
        on_saved: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.editor = editor
        self.copy_svg = copy
        self.on_saved = on_saved
        self.appearance = editor.state.svg_appearance
        self.directory = editor.state.snapshot.repo
        self.saved: DocumentSnapshot | None = None
        self.operation: SvgInsertion | None = None
        self.initial = "treestamp.svg"
        try:
            if is_source_destination(
                self.directory / self.initial, editor.state.document_path
            ):
                self.initial = ""
        except (TreestampError, OSError):
            self.initial = ""

    def compose(self) -> ComposeResult:
        with Vertical(id="svg-export-panel", classes="choosing-theme"):
            yield Static("Export SVG", markup=False)
            with Vertical(id="svg-theme-step"):
                yield Static("Theme", markup=False)
                with RadioSet(id="svg-export-theme"):
                    for theme in ("adaptive", "light", "dark"):
                        yield RadioButton(
                            theme.title(),
                            value=self.appearance.theme == theme,
                            id=f"theme-{theme}",
                        )
                yield Static(
                    "Adaptive automatically adjusts to light and dark mode.",
                    markup=False,
                )
                with Horizontal(id="svg-theme-actions"):
                    yield Button("Next", variant="primary", id="svg-theme-next")
                    yield Button("Esc Cancel", id="svg-theme-cancel")
            with Vertical(id="svg-save-step"):
                yield Static(
                    f"Repository: {safe_text(str(self.directory))}", markup=False
                )
                yield SvgDirectoryTree(self.directory)
                yield Static("Filename", markup=False)
                yield Input(
                    self.initial, placeholder="treestamp.svg", id="svg-export-path"
                )
                yield Static("", markup=False, id="svg-export-destination")
                yield Static("", markup=False, id="svg-export-error")
                with Horizontal(id="svg-export-actions"):
                    yield Button("Save", variant="primary", id="svg-export-save")
                    yield Button("Copy SVG", id="svg-export-copy")
                    yield Button("Esc Back", id="svg-export-back")
                    yield Button("Cancel", id="svg-export-cancel")

    def on_mount(self) -> None:
        self.query_one(RadioSet).focus()
        self.update_destination()

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        theme = ("adaptive", "light", "dark")[event.index]
        self.appearance = replace(self.appearance, theme=theme)

    def show_save(self) -> None:
        self.query_one("#svg-export-panel").remove_class("choosing-theme")
        self.query_one("#svg-theme-step").display = False
        self.query_one("#svg-save-step").display = True
        self.query_one(Input).focus()
        tree = self.query_one(SvgDirectoryTree)
        if tree.error:
            self.show_error(tree.error)
            self.query_one("#svg-export-save", Button).disabled = True

    def show_error(self, message: str) -> None:
        error = self.query_one("#svg-export-error", Static)
        error.update(safe_text(message))
        error.display = True

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted[object]) -> None:
        node = self.query_one(SvgDirectoryTree).cursor_node
        if node is not None and node.data is not None:
            self.directory = node.data.path
            self.update_destination()

    def on_directory_tree_directory_selected(
        self, event: DirectoryTree.DirectorySelected
    ) -> None:
        event.stop()
        self.directory = event.path
        self.update_destination()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.update_destination()

    def update_destination(self) -> None:
        directory = self.directory.relative_to(self.editor.state.snapshot.repo)
        name = self.query_one(Input).value
        self.query_one("#svg-export-destination", Static).update(
            safe_text(f"Save to: ./{directory / name}")
        )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.save()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "svg-theme-next": self.show_save,
            "svg-export-save": self.save,
            "svg-export-copy": self.copy,
            "svg-export-back": self.back,
        }
        actions.get(event.button.id or "", self.action_cancel)()

    def action_back(self) -> None:
        if self.query_one("#svg-save-step").display:
            self.back()
        else:
            self.action_cancel()

    def back(self) -> None:
        self.query_one("#svg-export-panel").add_class("choosing-theme")
        self.query_one("#svg-save-step").display = False
        self.query_one("#svg-theme-step").display = True
        self.query_one(RadioSet).focus()

    def save(self) -> None:
        if self.query_one(SvgDirectoryTree).error:
            return
        name = self.query_one(Input).value
        try:
            if (
                not name
                or name in (".", "..")
                or any(c in name for c in ("/", "\\", "\x00"))
            ):
                raise ValueError("Enter a filename; select its folder in the picker")
            repository = self.editor.state.snapshot.repo
            path = (self.directory / name).relative_to(repository).as_posix()
            destination = document_path(repository, path)
            previous = capture_export_destination(
                destination,
                repository=repository,
                source=self.editor.state.document_path,
            )
            prepared = self.editor.prepare_svg_export(
                path, expected=previous, appearance=self.appearance
            )
        except (TreestampError, OSError, ValueError) as exc:
            self.show_error(f"Cannot save SVG: {exc}")
            return
        if previous is not None:
            self.app.push_screen(
                ConfirmScreen(
                    f"Replace existing SVG file {safe_text(str(destination))}?",
                    accept_label="Replace",
                    cancel_label="Keep file",
                ),
                partial(self.confirm_replace, prepared),
            )
        else:
            self.publish(prepared)

    def confirm_replace(self, prepared: PreparedWrite, accepted: bool | None) -> None:
        if accepted:
            self.publish(prepared)
        else:
            self.show_error("Replacement cancelled; no file written.")

    def publish(self, prepared: PreparedWrite) -> None:
        try:
            saved = publish_write(prepared)
        except (TreestampError, OSError, ValueError) as exc:
            self.show_error(f"Cannot save SVG: {exc}")
            return
        self.saved = saved
        self.operation = SvgInsertion(self.editor, saved)
        if self.editor.state.document_path is None:
            self.editor.state.svg_appearance = self.appearance
            self.editor.accept_svg_save(saved)
            if self.on_saved is not None:
                self.on_saved()
            else:
                self.notify_saved(saved)
        else:
            self.notify_saved(saved)
        relative = saved.path.relative_to(self.editor.state.snapshot.repo)
        self.app.push_screen(
            AddImageScreen(
                f"Saved SVG to ./{safe_text(str(relative))}.\n\n"
                "Add the image to a Markdown file?"
            ),
            self.after_save,
        )

    def notify_saved(self, saved: DocumentSnapshot) -> None:
        if not saved.path.is_relative_to(self.editor.state.snapshot.root):
            return
        try:
            repository = self.editor.state.snapshot.repo
            relative = saved.path.relative_to(repository).as_posix()
            if relative not in repository_status(repository).tracked:
                self.notify(
                    UNTRACKED_DOCUMENT_NOTICE, title=safe_text(relative), timeout=10
                )
        except (TreestampError, OSError) as exc:
            self.notify(safe_text(f"Cannot inspect Git status: {exc}"), timeout=8)

    def after_save(self, accepted: bool | None) -> None:
        assert self.operation is not None
        if not accepted:
            self.dismiss(self.operation.cancelled_message())
            return
        self.app.push_screen(
            InsertDocumentScreen(
                self.editor,
                title="Add SVG image",
                cancel_label="Skip insertion",
                next_screen=self.link_screen,
            ),
            self.after_insert,
        )

    def link_screen(
        self, saved: DocumentSnapshot, untracked: bool
    ) -> ModalScreen[str | None]:
        assert self.operation is not None
        return SvgLinkScreen(self.operation, saved, untracked)

    def after_insert(self, message: str | None) -> None:
        assert self.operation is not None
        self.dismiss(message or self.operation.cancelled_message())

    def copy(self) -> None:
        try:
            message = self.copy_svg(self.editor.svg_text(self.appearance), "SVG source")
        except (TreestampError, OSError, ValueError) as exc:
            self.show_error(f"{exc}. Save is also available.")
            return
        self.dismiss(message)

    def action_cancel(self) -> None:
        self.dismiss(self.operation.cancelled_message() if self.operation else None)
