"""Repository browsing and concise decisions in the SVG export journey."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, DirectoryTree, Static

from treestamp.errors import TreestampError
from treestamp.git_status import repository_status
from treestamp.gitio import _decode, _git
from treestamp.tui_flow import FlowPanel, FlowScreen

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from textual.app import ComposeResult
    from textual.binding import BindingType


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


class SvgDecisionScreen(FlowScreen[bool | None]):
    """One explicit decision, with a scrollable body and stable action bar."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("y,Y", "accept", "Continue", show=False),
        Binding("n,N", "decline", "Skip", show=False),
        Binding("escape", "back", "Back", show=False),
    ]
    DEFAULT_CSS = """
    SvgDecisionScreen #confirmation { margin-top: 1; }
    SvgDecisionScreen .decision-path { margin: 1 0; color: $text-primary; }
    SvgDecisionScreen .flow-actions { height: auto; min-height: 1; }
    SvgDecisionScreen .flow-actions Button { max-width: 100%; }
    """
    YES_ID = "confirm-yes"
    NO_ID = "confirm-no"
    BACK_LABEL: ClassVar[str | None] = None

    def __init__(
        self,
        message: str,
        *,
        title: str = "Replace this SVG?",
        path: str = "",
        accept_label: str = "Replace SVG",
        cancel_label: str = "Keep file",
        primary_focus: bool = False,
    ) -> None:
        super().__init__()
        self.message = message
        self.heading = title
        self.path = path
        self.accept_label = accept_label
        self.cancel_label = cancel_label
        self.primary_focus = primary_focus

    def compose(self) -> ComposeResult:
        with FlowPanel(classes="confirm-panel") as panel:
            panel.border_title = "Export SVG"
            yield Static(self.heading, markup=False, classes="flow-title")
            with VerticalScroll(classes="flow-body"):
                if self.path:
                    yield Static(self.path, markup=False, classes="decision-path")
                yield Static(self.message, markup=False, id="confirmation")
            with Horizontal(id="confirm-actions", classes="flow-actions"):
                yield Button(self.cancel_label, id=self.NO_ID, compact=True)
                yield Static(classes="flow-spacer")
                yield Button(
                    self.accept_label,
                    variant="primary",
                    id=self.YES_ID,
                    compact=True,
                )
            yield Static(
                f"Esc {self.BACK_LABEL or self.cancel_label}",
                classes="flow-hint",
            )

    def on_mount(self) -> None:
        self.query_one(f"#{self.YES_ID if self.primary_focus else self.NO_ID}").focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == self.YES_ID)

    def action_accept(self) -> None:
        self.dismiss(True)

    def action_decline(self) -> None:
        self.dismiss(False)

    def action_back(self) -> None:
        self.dismiss(False)


class AddImageScreen(SvgDecisionScreen):
    """The SVG is saved; the next step chooses its containing document."""

    YES_ID = "svg-add-yes"
    NO_ID = "svg-add-no"


class StageSvgScreen(SvgDecisionScreen):
    """Consent applies only to the SVG, never the containing document."""


class UpdateSvgScreen(SvgDecisionScreen):
    """Escape goes back without executing either staging action."""

    BACK_LABEL = "Back"

    def action_back(self) -> None:
        self.dismiss(None)


class SvgRecoveryScreen(SvgDecisionScreen):
    """Retry the failed step without repeating completed work."""
