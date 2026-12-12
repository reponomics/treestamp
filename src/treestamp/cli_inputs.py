"""Resolve command inputs from cwd while retaining repository-owned identities."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from treestamp.artifacts import Artifact, load_artifact, parse_artifact
from treestamp.document import (
    DEFAULT_DOCUMENT_FILE,
    Document,
    DocumentSnapshot,
    SelectionRequired,
    extract_region,
    generate_treestamp_id,
    render_region,
    validate_treestamp_id,
)
from treestamp.errors import MarkerError
from treestamp.gitio import capture_snapshot, checked_path, document_path, repo_root
from treestamp.model import Settings

if TYPE_CHECKING:
    from treestamp.editor import EditorController


def native_path(value: str) -> Path:
    """Reject symlink traversal before normalization can erase link/.. pairs."""
    path = Path(value)
    windows = PureWindowsPath(value)
    if (
        not value
        or "\x00" in value
        or ((windows.drive or windows.root) and not path.is_absolute())
    ):
        raise MarkerError("path must be a nonempty native filesystem path")
    absolute = path.absolute()
    for parent in reversed(absolute.parents):
        checked_path(parent)
    return checked_path(absolute)


def document_input(value: str | None) -> tuple[Path, Path]:
    """Explicit and implicit document paths both follow the caller's cwd."""
    destination = native_path(DEFAULT_DOCUMENT_FILE if value is None else value)
    if destination.is_dir():
        raise MarkerError("document path must name a file")
    repository = repo_root(destination)
    return repository, document_path(repository, destination.relative_to(repository))


@dataclass(frozen=True)
class LoadedSource:
    repository: Path
    path: Path
    artifact: Artifact | None
    saved: DocumentSnapshot | None

    @property
    def document(self) -> Document | None:
        return self.artifact.document if self.artifact else None

    def region_text(self) -> str:
        """Extract stored bytes without consulting a new source snapshot."""
        assert self.document is not None and self.saved is not None
        assert self.artifact is not None
        if self.artifact.format == "svg":
            return render_region(self.document)
        return extract_region(
            self.saved.content, region_index=self.artifact.region_index
        ).decode("utf-8-sig", "surrogateescape")

    def editor(self) -> EditorController:
        from treestamp.editor import EditorController

        assert self.document is not None and self.saved is not None
        assert self.artifact is not None
        settings = self.document.settings
        snapshot = capture_snapshot(
            self.repository / settings.root, repository=self.repository
        )
        return EditorController(
            snapshot,
            settings,
            document_path=self.path,
            document_snapshot=self.saved,
            loaded_document=self.document,
            source_format=self.artifact.format,
            svg_appearance=self.artifact.appearance,
            artifact_warnings=self.artifact.warnings,
            treestamp_id=self.document.id,
            region_index=self.artifact.region_index,
        )


def read_source(
    value: str | None,
    *,
    allow_absent: bool = False,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> LoadedSource:
    validate_treestamp_id(treestamp_id)
    repository, path = document_input(value)
    try:
        artifact, saved = load_artifact(
            path,
            allow_absent=allow_absent,
            treestamp_id=treestamp_id,
            region_index=region_index,
        )
    except SelectionRequired as exc:
        raise SourceSelectionError(repository, path, exc) from None
    return LoadedSource(repository, path, artifact, saved)


class SourceSelectionError(MarkerError):
    """Choose against the bytes already read, even if the file later changes."""

    def __init__(
        self, repository: Path, path: Path, selection: SelectionRequired
    ) -> None:
        super().__init__(str(selection))
        self.repository = repository
        self.path = path
        self.selection = selection

    def choose(self, index: int) -> LoadedSource:
        from treestamp.document_io import _read_snapshot

        current = _read_snapshot(self.path)
        if current is None or current.content != self.selection.content:
            raise MarkerError(
                "document changed; reopen it to choose a treestamp",
                location=str(self.path),
            )
        artifact = parse_artifact(
            self.selection.content, location=str(self.path), region_index=index
        )
        return LoadedSource(
            self.repository,
            self.path,
            artifact,
            DocumentSnapshot(self.path, self.selection.content),
        )


def new_editor(
    value: str | None, *, treestamp_id: str | None = None, no_id: bool = False
) -> EditorController:
    from treestamp.editor import EditorController

    if no_id and treestamp_id is not None:
        raise MarkerError("--id and --no-id are mutually exclusive")
    selected = native_path("." if value is None else value)
    if not selected.is_dir():
        raise MarkerError("new requires an existing directory")
    repository = repo_root(selected)
    settings = Settings(root=selected.relative_to(repository).as_posix())
    snapshot = capture_snapshot(selected, repository=repository)
    identifier = (
        treestamp_id if treestamp_id is not None or no_id else generate_treestamp_id()
    )
    return EditorController(snapshot, settings, treestamp_id=identifier)
