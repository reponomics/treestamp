"""Add one exported SVG to a captured tree and explicitly stage its saved bytes."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from treestamp.artifacts import prepare_svg_export
from treestamp.codec import render_tree
from treestamp.document import Document, _read_snapshot, publish_write
from treestamp.errors import MarkerError
from treestamp.git_status import repository_status
from treestamp.gitio import _git, document_path
from treestamp.model import Entry, build_tree, repo_path
from treestamp.session import TreeSession

if TYPE_CHECKING:
    from treestamp.document import DocumentSnapshot
    from treestamp.editor import EditorController
    from treestamp.gitio import Snapshot
    from treestamp.svg_metadata import SvgAppearance


def _document(session: TreeSession) -> Document:
    return Document(
        session.printed_tree(),
        session.settings,
        frozenset(
            repo_path(path, session.settings.root) for path in session.saved_hidden()
        ),
    )


class SvgStaging:
    """Keep publication and staging separate so either completed action survives.

    The caller offers this operation only for a newly created, untracked export.
    Neither construction nor preview reads a fresh Git tree or changes the draft.
    """

    def __init__(
        self,
        editor: EditorController,
        saved: DocumentSnapshot,
        appearance: SvgAppearance,
    ) -> None:
        self.editor = editor
        self.saved = saved
        self.appearance = appearance

    def _candidate(self) -> tuple[Snapshot, TreeSession]:
        state = self.editor.state
        snapshot, session = state.snapshot, state.session
        if not self.saved.path.is_relative_to(snapshot.root):
            return snapshot, session
        relative = self.saved.path.relative_to(snapshot.root).as_posix()
        if session.entry(relative) is not None:
            return snapshot, session
        entries = [
            Entry(node.path, node.kind, node.target)
            for node in snapshot.tree.walk()
            if not node.is_dir
        ]
        tree = build_tree([*entries, Entry(relative)])
        candidate = TreeSession.restore(tree, session.state())
        candidate.show_hidden = session.show_hidden
        return replace(snapshot, tree=tree), candidate

    def rendering_changes(self) -> bool:
        """Compare visible tree output, including collapsed-directory counts."""
        _, candidate = self._candidate()
        current = self.editor.state.session
        return render_tree(candidate.printed_tree(), candidate.settings) != render_tree(
            current.printed_tree(), current.settings
        )

    def verify_saved(self) -> None:
        """Reject edits, deletion, symlinks, and repository-boundary changes."""
        repository = self.editor.state.snapshot.repo
        document_path(repository, self.saved.path.relative_to(repository))
        if _read_snapshot(self.saved.path, allow_missing=True) != self.saved:
            raise MarkerError(
                "The saved SVG changed externally; it has not been replaced or staged."
            )

    def update_saved(self) -> DocumentSnapshot:
        """Adopt only this path after the guarded replacement succeeds."""
        self.verify_saved()
        snapshot, session = self._candidate()
        prepared = prepare_svg_export(
            _document(session),
            self.saved.path,
            repository=snapshot.repo,
            appearance=self.appearance,
            expected=self.saved,
        )
        saved = publish_write(prepared)
        state = self.editor.state
        state.snapshot, state.session = snapshot, session
        if state.reconciliation is not None:
            state.reconciliation.session = session
        self.saved = saved
        if state.document_path == saved.path:
            state.svg_appearance = self.appearance
            self.editor.accept_svg_save(saved)
        return saved

    def stage(self) -> None:
        """Stage saved bytes using Git's filters and atomic index-entry update.

        Hashing the captured bytes avoids staging an external edit between the
        filesystem check and Git reading the file. Git locks its index for the
        single-entry update; no unrelated index entries enter the captured tree.
        """
        self.verify_saved()
        repository = self.editor.state.snapshot.repo
        relative = self.saved.path.relative_to(repository).as_posix()
        status = repository_status(repository)
        if relative not in status.tracked | status.untracked:
            raise MarkerError("The saved SVG is ignored by Git and cannot be staged.")
        object_id = (
            _git(
                repository,
                "hash-object",
                "-w",
                "--path",
                relative,
                "--stdin",
                input_bytes=self.saved.content,
            )
            .decode("ascii")
            .strip()
        )
        filemode = (
            _git(
                repository,
                "config",
                "--default",
                "true",
                "--type=bool",
                "--get",
                "core.filemode",
            ).strip()
            == b"true"
        )
        executable = bool(self.saved.path.stat().st_mode & 0o111)
        mode = "100755" if filemode and executable else "100644"
        self.verify_saved()
        _git(
            repository,
            "update-index",
            "--add",
            "--cacheinfo",
            mode,
            object_id,
            relative,
        )
