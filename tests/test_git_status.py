"""Git-aware document visibility and relevant structural notices."""

import os

import pytest

from treestamp.git_status import repository_status

from .conftest import Repo


def test_visibility_keeps_tracked_exceptions_and_hides_ignored_files(
    repo: Repo,
) -> None:
    repo.write("tracked-dir/guide.md")
    repo.write(".gitignore", "tracked-dir/\nignored/\n*.tmp\n")
    repo.add(".gitignore")
    repo.git("add", "-f", "tracked-dir/guide.md")
    repo.write("tracked-dir/ignored.md")
    repo.write("ignored/deep/file.md")
    repo.write("draft.tmp")
    repo.write("docs/untracked.md")
    before = (repo.path / ".git/index").read_bytes()
    status = repository_status(repo.path)
    assert "tracked-dir/guide.md" in status.tracked
    assert status.untracked == frozenset({"docs/untracked.md"})
    visible = status.visible_paths()
    assert {
        "tracked-dir",
        "tracked-dir/guide.md",
        "docs",
        "docs/untracked.md",
    } <= visible
    assert not {"ignored", "draft.tmp", "tracked-dir/ignored.md"} & visible
    assert (repo.path / ".git/index").read_bytes() == before


def test_git_local_global_nested_and_negated_ignore_rules(repo: Repo) -> None:
    repo.write(".gitignore", "*.tmp\n!keep.tmp\n")
    repo.write("docs/.gitignore", "private.md\n")
    repo.write(".git/info/exclude", "local.md\n")
    global_ignore = repo.write(".git/global-ignore", "global.md\n")
    repo.git("config", "core.excludesFile", str(global_ignore))
    for name in (
        "keep.tmp",
        "omit.tmp",
        "local.md",
        "global.md",
        "docs/private.md",
        "docs/public.md",
    ):
        repo.write(name)
    paths = repository_status(repo.path).visible_paths()
    assert {"keep.tmp", "docs/public.md", "docs"} <= paths
    assert not {"omit.tmp", "local.md", "global.md", "docs/private.md"} & paths


def test_content_and_executable_bit_changes_are_not_structural(repo: Repo) -> None:
    path = repo.write("guide.md", "Original\n")
    repo.add(".")
    repo.write("guide.md", "Changed prose\n")
    path.chmod(0o755)
    status = repository_status(repo.path)
    assert not status.has_unstaged_structure(".")
    assert not status.structural_changes


@pytest.mark.parametrize(
    "change", ["deleted", "renamed", "type", "untracked", "intent-to-add"]
)
def test_structural_changes_are_reported_and_scoped_to_root(
    repo: Repo, change: str
) -> None:
    path = repo.write("docs/guide.md", "Original\n")
    repo.add(".")
    if change == "deleted":
        path.unlink()
    elif change == "renamed":
        path.rename(path.with_name("renamed.md"))
    elif change == "type":
        path.unlink()
        path.symlink_to("other.md")
    else:
        repo.write("docs/new.md")
        if change == "intent-to-add":
            repo.git("add", "-N", "docs/new.md")
    status = repository_status(repo.path)
    assert status.has_unstaged_structure("docs")
    assert status.has_unstaged_structure(".")
    assert not status.has_unstaged_structure("src")
    assert not status.has_unstaged_structure("doc")
    if change == "deleted":
        assert "docs/guide.md" in status.tracked
        assert "docs/guide.md" in status.structural_changes


def test_changed_symlink_target_affects_printed_structure(repo: Repo) -> None:
    path = repo.path / "link"
    path.symlink_to("first")
    repo.add(".")
    path.unlink()
    path.symlink_to("second")
    assert repository_status(repo.path).has_unstaged_structure(".")


def test_staged_only_changes_and_ignored_files_do_not_warn(repo: Repo) -> None:
    repo.write(".gitignore", "ignored/\n")
    repo.write("staged.md")
    repo.add(".")
    repo.write("ignored/cache.md")
    assert not repository_status(repo.path).has_unstaged_structure(".")


@pytest.mark.parametrize(
    "extra_name",
    [
        "docs/spaced name.md",
        pytest.param(
            "docs/a\nb.md",
            marks=pytest.mark.skipif(
                os.name == "nt", reason="Windows filenames cannot contain newlines"
            ),
        ),
    ],
)
def test_nul_delimited_paths_preserve_unusual_names(
    repo: Repo, extra_name: str
) -> None:
    names = {extra_name, "docs/[guide].md", "docs/café.md"}
    for name in names:
        repo.write(name)
    status = repository_status(repo.path)
    assert status.untracked == names
    repo.add(".")
    for name in names:
        (repo.path / name).unlink()
    status = repository_status(repo.path)
    assert status.structural_changes == names
