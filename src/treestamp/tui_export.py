"""Choose SVG appearance, save or copy, and optionally insert an image reference."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, ClassVar

from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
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
from treestamp.svg_staging import SvgStaging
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
    AddImageScreen .confirm-panel { max-height: 95%; }
    #svg-add-body { height: auto; max-height: 50vh; }
    #svg-add-actions { height: auto; layout: vertical; margin-top: 1; }
    #svg-add-actions Button { height: 1; width: auto; min-width: 8; border: none; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(classes="confirm-panel"):
            with VerticalScroll(id="svg-add-body"):
                yield Static(self.message, markup=False, id="confirmation")
            with Horizontal(id="svg-add-actions"):
                yield Button(
                    "Y Yes, choose document", variant="primary", id="svg-add-yes"
                )
                yield Button("Esc No, finish", id="svg-add-no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == "svg-add-yes")


class SvgDecisionScreen(ConfirmScreen):
    """Keep decisions reachable while long paths and errors scroll."""

    DEFAULT_CSS = """
    SvgDecisionScreen .confirm-panel { max-height: 95%; }
    #svg-question-body { height: auto; max-height: 50vh; }
    SvgDecisionScreen #confirm-actions { height: 2; layout: vertical; }
    SvgDecisionScreen Button { width: auto; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(classes="confirm-panel"):
            with VerticalScroll(id="svg-question-body"):
                yield Static(self.message, markup=False, id="confirmation")
            with Vertical(id="confirm-actions"):
                yield Button(f"Y {self.accept_label}", id="confirm-yes")
                yield Button(
                    f"Esc {self.cancel_label}", variant="primary", id="confirm-no"
                )


class StageSvgScreen(SvgDecisionScreen):
    """Consent applies only to the new SVG, never the containing document."""


class UpdateSvgScreen(SvgDecisionScreen):
    """Ask separately before changing the draft and the published SVG."""


class SvgRecoveryScreen(SvgDecisionScreen):
    """Retry the failed step without repeating completed work."""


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
    #svg-action-step { display: none; height: auto; }
    #svg-action-step Button { width: auto; margin-bottom: 1; }
    #svg-action-error { display: none; color: $warning;
                        max-height: 3; overflow-y: auto; }
    #svg-theme-actions { margin-top: 1; }
    #svg-export-panel.choosing-theme Button { width: auto; margin-right: 2; }
    #svg-export-theme { height: auto; }
    #svg-save-step { display: none; height: 1fr; }
    #svg-save-fields { height: 1fr; }
    #svg-export-directories { height: 1fr; min-height: 4; }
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
        self.staging: SvgStaging | None = None
        self.outcome = ""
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
            with Vertical(id="svg-action-step"):
                yield Static("", markup=False, id="svg-action-theme")
                yield Button("Copy SVG", id="svg-export-copy")
                yield Button("Save SVG…", variant="primary", id="svg-action-save")
                yield Button("Esc Back", id="svg-action-back")
                yield Button("Cancel", id="svg-action-cancel")
                yield Static("", markup=False, id="svg-action-error")
            with Vertical(id="svg-save-step"):
                with VerticalScroll(id="svg-save-fields"):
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
        self.query_one("#svg-action-step").display = False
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
        error.scroll_visible()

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
        name = self.query_one(Input).value
        self.query_one("#svg-export-destination", Static).update(
            safe_text(f"Save to: {self.directory / name}")
        )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.save()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        actions = {
            "svg-theme-next": self.show_actions,
            "svg-action-save": self.show_save,
            "svg-action-back": self.show_theme,
            "svg-export-save": self.save,
            "svg-export-copy": self.copy,
            "svg-export-back": self.back,
        }
        actions.get(event.button.id or "", self.action_cancel)()

    def action_back(self) -> None:
        if self.query_one("#svg-save-step").display:
            self.back()
        elif self.query_one("#svg-action-step").display:
            self.show_theme()
        else:
            self.action_cancel()

    def back(self) -> None:
        self.show_actions()

    def show_actions(self) -> None:
        self.query_one("#svg-export-panel").add_class("choosing-theme")
        self.query_one("#svg-save-step").display = False
        self.query_one("#svg-theme-step").display = False
        self.query_one("#svg-action-step").display = True
        self.query_one("#svg-action-theme", Static).update(
            f"Theme: {self.appearance.theme.title()}"
        )
        self.query_one("#svg-action-save").focus()

    def show_theme(self) -> None:
        self.query_one("#svg-export-panel").add_class("choosing-theme")
        self.query_one("#svg-save-step").display = False
        self.query_one("#svg-action-step").display = False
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
                SvgDecisionScreen(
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
        self.staging = SvgStaging(self.editor, saved, self.appearance)
        if self.editor.state.document_path is None:
            self.editor.state.svg_appearance = self.appearance
            self.editor.accept_svg_save(saved)
        self.outcome = f"Saved SVG to {safe_text(str(saved.path))}."
        if prepared.previous is None:
            self.offer_staging()
        else:
            self.outcome += " Existing staging state unchanged."
            self.offer_insertion()

    def offer_staging(self) -> None:
        assert self.saved is not None
        repository = self.editor.state.snapshot.repo
        relative = self.saved.path.relative_to(repository).as_posix()
        try:
            tracked = relative in repository_status(repository).tracked
        except (TreestampError, OSError) as exc:
            self.recover(
                f"Cannot inspect Git status: {exc}. Staging has not occurred.",
                self.offer_staging,
            )
            return
        if tracked:
            self.outcome += " Existing staging state unchanged."
            self.offer_insertion()
            return
        self.app.push_screen(
            StageSvgScreen(
                self.outcome + "\n\nStage this SVG in Git?\n"
                "This adds the saved SVG to Git’s staging area. "
                "It does not create a commit.",
                accept_label="Yes, stage SVG",
                cancel_label="No, leave unstaged",
            ),
            self.after_stage_choice,
        )

    def after_stage_choice(self, accepted: bool | None) -> None:
        if not accepted:
            self.outcome += " SVG left unstaged."
            self.offer_insertion()
            return
        self.check_tree_update()

    def check_tree_update(self) -> None:
        assert self.staging is not None
        try:
            changed = self.staging.rendering_changes()
        except (TreestampError, OSError, ValueError) as exc:
            self.recover(
                f"Cannot prepare the tree update: {exc}. Staging has not occurred.",
                self.check_tree_update,
            )
            return
        if not changed:
            self.stage_saved()
            return
        self.app.push_screen(
            UpdateSvgScreen(
                "Update the treestamp to reflect the new file?\n\n"
                "This updates your draft and replaces the saved SVG with the "
                "updated tree before staging it.",
                accept_label="Yes, update and stage",
                cancel_label="No, stage as saved",
            ),
            self.after_update_choice,
        )

    def after_update_choice(self, accepted: bool | None) -> None:
        if accepted:
            self.update_and_stage()
        else:
            self.stage_saved()

    def update_and_stage(self) -> None:
        assert self.staging is not None and self.operation is not None
        try:
            self.staging.update_saved()
        except (TreestampError, OSError, ValueError) as exc:
            self.recover(
                "SVG update failed; the draft was not changed and staging has "
                f"not occurred. {exc}",
                self.update_and_stage,
            )
            return
        self.saved = self.staging.saved
        self.operation.saved = self.staging.saved
        self.outcome += " Draft and saved SVG updated."
        self.stage_saved()

    def stage_saved(self) -> None:
        assert self.staging is not None
        try:
            self.staging.stage()
        except (TreestampError, OSError, ValueError) as exc:
            self.recover(f"SVG saved, but staging failed. {exc}", self.stage_saved)
            return
        self.outcome += " SVG staged in Git; no commit created."
        self.offer_insertion()

    def recover(self, reason: str, retry: Callable[[], None]) -> None:
        self.app.push_screen(
            SvgRecoveryScreen(
                safe_text(reason) + "\n\n" + self.outcome,
                accept_label="Retry",
                cancel_label="Continue without staging",
            ),
            partial(self.after_recovery, retry),
        )

    def after_recovery(self, retry: Callable[[], None], accepted: bool | None) -> None:
        if accepted:
            retry()
        else:
            self.outcome += " Continued without staging."
            self.offer_insertion()

    def offer_insertion(self) -> None:
        assert self.saved is not None
        if self.on_saved is not None:
            self.on_saved()
        else:
            self.notify_saved(self.saved)
        self.app.push_screen(
            AddImageScreen(
                self.outcome + "\n\nAdd the SVG image to a Markdown document?\n"
                "Skipping insertion keeps completed work."
            ),
            self.after_save,
        )

    def notify_saved(self, saved: DocumentSnapshot) -> None:
        if not saved.path.is_relative_to(self.editor.state.snapshot.root):
            return
        relative_to_root = saved.path.relative_to(self.editor.state.snapshot.root)
        if self.editor.state.session.entry(relative_to_root.as_posix()) is not None:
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
            self.dismiss(self.outcome + " Image not inserted.")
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
        self.dismiss(self.outcome + " " + (message or "Image not inserted."))

    def copy(self) -> None:
        try:
            message = self.copy_svg(self.editor.svg_text(self.appearance), "SVG source")
        except (TreestampError, OSError, ValueError) as exc:
            error = self.query_one("#svg-action-error", Static)
            error.update(safe_text(f"{exc}. Save SVG is also available."))
            error.display = True
            return
        # OSC 52 requests have no delivery acknowledgement; preserve that detail.
        self.dismiss(message if message.startswith("Sent ") else "SVG copied")

    def action_cancel(self) -> None:
        self.dismiss(self.operation.cancelled_message() if self.operation else None)
