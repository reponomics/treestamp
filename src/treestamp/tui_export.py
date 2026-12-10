"""Choose SVG appearance, save or copy, and optionally insert an image reference."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from textual.binding import Binding
from textual.widgets import (
    Button,
    DirectoryTree,
    Input,
    RadioSet,
    Static,
    Tree,
)

from treestamp.artifacts import capture_export_destination, is_source_destination
from treestamp.document import publish_write
from treestamp.errors import TreestampError
from treestamp.git_status import UNTRACKED_DOCUMENT_NOTICE, repository_status
from treestamp.gitio import document_path
from treestamp.svg_insertion import SvgInsertion
from treestamp.svg_staging import SvgStaging
from treestamp.tui_export_form import EXPORT_CSS, export_form
from treestamp.tui_export_steps import (
    AddImageScreen,
    StageSvgScreen,
    SvgDecisionScreen,
    SvgDirectoryTree,
    SvgRecoveryScreen,
    UpdateSvgScreen,
)
from treestamp.tui_flow import FlowScreen
from treestamp.tui_insert import InsertDocumentScreen
from treestamp.tui_rows import safe_text
from treestamp.tui_svg_link import SvgLinkScreen

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.app import ComposeResult
    from textual.binding import BindingType
    from textual.screen import ModalScreen

    from treestamp.document import DocumentSnapshot, PreparedWrite
    from treestamp.editor import EditorController


class SvgExportScreen(FlowScreen[str | None]):
    """A completed save remains successful when optional insertion is cancelled."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "back", "Back")]
    DEFAULT_CSS = EXPORT_CSS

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
        self.target_path: Path | None = None
        self.initial = "treestamp.svg"
        try:
            if is_source_destination(
                self.directory / self.initial, editor.state.document_path
            ):
                self.initial = ""
        except (TreestampError, OSError):
            self.initial = ""

    def compose(self) -> ComposeResult:
        yield from export_form(
            self.initial, self.appearance, self.editor.state.snapshot.repo
        )

    def on_mount(self) -> None:
        self.query_one(RadioSet).focus()
        self.update_destination()
        self.update_theme_help()

    def update_theme_help(self) -> None:
        descriptions = {
            "adaptive": "Adapts to light and dark backgrounds.",
            "light": "Dark text for a light background.",
            "dark": "Light text for a dark background.",
        }
        self.query_one("#svg-theme-help", Static).update(
            descriptions[self.appearance.theme]
        )

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        theme = ("adaptive", "light", "dark")[event.index]
        self.appearance = replace(self.appearance, theme=theme)
        self.update_theme_help()

    def show_save(self) -> None:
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
        tree = self.query_one(SvgDirectoryTree)
        node = tree.cursor_node
        if tree.has_focus and node is not None and node.data is not None:
            self.select_directory(node.data.path)

    def on_directory_tree_directory_selected(
        self, event: DirectoryTree.DirectorySelected
    ) -> None:
        event.stop()
        self.select_directory(event.path)

    def select_directory(self, directory: Path) -> None:
        self.directory = directory
        field = self.query_one(Input)
        name = field.value.rsplit("/", 1)[-1]
        relative = directory.relative_to(self.editor.state.snapshot.repo)
        prefix = "" if relative == Path(".") else relative.as_posix() + "/"
        field.value = prefix + name
        field.select_on_focus = False
        field.cursor_position = len(field.value)
        self.update_destination()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.query_one("#svg-export-error").display = False
        self.update_destination()

    def update_destination(self) -> None:
        name = self.query_one(Input).value
        destination = self.editor.state.snapshot.repo / name
        text = safe_text(f"Will save to: {destination}")
        label = self.query_one("#svg-export-destination", Static)
        label.update(text)
        label.tooltip = text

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
        self.query_one("#svg-save-step").display = False
        self.query_one("#svg-theme-step").display = False
        self.query_one("#svg-action-step").display = True
        self.query_one("#svg-action-theme", Static).update(
            f"Theme: {self.appearance.theme.title()}"
        )
        self.query_one("#svg-action-save").focus()

    def show_theme(self) -> None:
        self.query_one("#svg-save-step").display = False
        self.query_one("#svg-action-step").display = False
        self.query_one("#svg-theme-step").display = True
        self.query_one(RadioSet).focus()

    def save(self) -> None:
        if self.query_one(SvgDirectoryTree).error:
            return
        name = self.query_one(Input).value
        try:
            repository = self.editor.state.snapshot.repo
            path = name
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
                    "The existing SVG will be replaced.",
                    path=safe_text(path),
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
        relative = saved.path.relative_to(self.editor.state.snapshot.repo)
        self.outcome = f"Saved SVG: {safe_text(str(relative))}."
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
                "Add this SVG to Git’s staging area. This does not create a commit.",
                title="Stage the new SVG?",
                path=safe_text(relative),
                accept_label="Stage SVG",
                cancel_label="Leave unstaged",
                primary_focus=True,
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
                "Include this new file in the draft and saved SVG before staging.",
                title="Update treestamp before staging?",
                path="+ "
                + safe_text(
                    str(
                        self.staging.saved.path.relative_to(
                            self.editor.state.snapshot.repo
                        )
                    )
                ),
                accept_label="Update and stage",
                cancel_label="Stage as saved",
                primary_focus=True,
            ),
            self.after_update_choice,
        )

    def after_update_choice(self, accepted: bool | None) -> None:
        if accepted is None:
            self.offer_staging()
        elif accepted:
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
        self.outcome += " Tree updated."
        self.stage_saved()

    def stage_saved(self) -> None:
        assert self.staging is not None
        try:
            self.staging.stage()
        except (TreestampError, OSError, ValueError) as exc:
            self.recover(f"SVG saved, but staging failed. {exc}", self.stage_saved)
            return
        self.outcome += " SVG staged."
        self.offer_insertion()

    def recover(self, reason: str, retry: Callable[[], None]) -> None:
        self.app.push_screen(
            SvgRecoveryScreen(
                safe_text(reason),
                title="Finish staging the SVG",
                accept_label="Retry",
                cancel_label="Continue without staging",
                primary_focus=True,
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
                self.outcome,
                title="Add the image to a document?",
                accept_label="Choose document",
                cancel_label="Finish",
                primary_focus=True,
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
        self.target_path = saved.path.relative_to(self.editor.state.snapshot.repo)
        return SvgLinkScreen(self.operation, saved, untracked)

    def after_insert(self, message: str | None) -> None:
        assert self.operation is not None
        result = (
            f"Image inserted in {safe_text(str(self.target_path))}. "
            "Document not staged."
            if message
            else "Image not inserted."
        )
        self.dismiss(self.outcome + " " + result)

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
