"""Read Git visibility and unstaged structure without refreshing the tree or index."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from treestamp.gitio import _decode, _git

if TYPE_CHECKING:
    from pathlib import Path

UNTRACKED_DOCUMENT_NOTICE = (
    "Saving this document does not add its path to the captured tree."
)
STRUCTURAL_CHANGES_NOTICE = (
    "This tree reflects the staged file structure. Untracked files and unstaged "
    "structural changes under this root are not reflected."
)


@dataclass(frozen=True)
class RepositoryStatus:
    tracked: frozenset[str]
    untracked: frozenset[str]
    structural_changes: frozenset[str]

    def visible_paths(self) -> frozenset[str]:
        """Include ancestors so tracked files remain reachable under ignore rules."""
        paths = set(self.tracked | self.untracked)
        for path in tuple(paths):
            paths.update(str(parent) for parent in PurePosixPath(path).parents)
        return frozenset(paths)

    def has_unstaged_structure(self, root: str) -> bool:
        return any(
            root == "." or path == root or path.startswith(root + "/")
            for path in self.untracked | self.structural_changes
        )


def _changes_structure(metadata: bytes) -> bool:
    old_mode, new_mode, _, _, status = metadata.split()
    return status in (b"A", b"D", b"T") or (
        status == b"M" and b"120000" in (old_mode.removeprefix(b":"), new_mode)
    )


def repository_status(repository: Path) -> RepositoryStatus:
    """Respect Git's local/global exclusions while retaining all indexed paths."""
    tracked = _git(repository, "ls-files", "--cached", "-z")
    untracked = _git(repository, "ls-files", "--others", "--exclude-standard", "-z")
    changes = _git(
        repository,
        "diff-files",
        "--raw",
        "-z",
        "--no-renames",
        "--no-ext-diff",
        "--ignore-submodules=all",
    ).split(b"\0")
    return RepositoryStatus(
        frozenset(_decode(path) for path in tracked.split(b"\0") if path),
        frozenset(_decode(path) for path in untracked.split(b"\0") if path),
        frozenset(
            _decode(path)
            for metadata, path in zip(changes[::2], changes[1::2], strict=False)
            if _changes_structure(metadata)
        ),
    )
