"""Targeted SVG updates retain the draft and unrelated index entries."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

import treestamp.svg_staging as staging_module
from treestamp.artifacts import parse_artifact
from treestamp.document import Document, publish_write, write_document
from treestamp.editor import EditorController
from treestamp.errors import GitEnvironmentError, MarkerError
from treestamp.gitio import capture_snapshot
from treestamp.model import Entry, Settings, build_tree
from treestamp.svg_metadata import SvgAppearance
from treestamp.svg_staging import SvgStaging

from .conftest import Repo
from .test_editor import make_editor


def operation(editor: EditorController, path: str = "tree.svg") -> SvgStaging:
    saved = publish_write(editor.prepare_svg_export(path))
    return SvgStaging(editor, saved, SvgAppearance())


def test_update_adds_only_export_and_preserves_all_curation(repo: Repo) -> None:
    editor = make_editor(repo)
    editor.set_identifier("staged-tree")
    session = editor.state.session
    session.set_annotation("src/pkg/leaf", "remembered under collapsed directory")
    session.collapse("src/pkg")
    session.hide("src/b")
    session.show_hidden = True
    session.settings = replace(session.settings, attribution=True, style="ascii")
    original = session.state()
    export = operation(editor)
    repo.write("unrelated-staged", "later")
    repo.add("unrelated-staged")
    repo.write("unrelated-untracked", "later")
    assert export.rendering_changes()
    assert editor.state.session is session
    export.update_saved()
    current = editor.state.session
    assert current.state() == original
    assert current.show_hidden
    assert current.entry("tree.svg") is not None
    assert current.entry("unrelated-staged") is None
    assert current.entry("unrelated-untracked") is None
    assert editor.state.snapshot.tree == current.root
    assert "tree.svg" not in repo.git("ls-files").splitlines()
    parsed = parse_artifact(export.saved.content, location="tree.svg")
    assert parsed.document == editor.document()
    current.expand("src/pkg")
    assert "remembered under collapsed directory" in editor.preview()
    assert current.is_hidden("src/b")


@pytest.mark.parametrize(
    ("hidden", "counts", "changes"),
    [(False, True, True), (False, False, False), (True, True, False)],
)
def test_collapsed_and_hidden_directory_rendering(
    repo: Repo, hidden: bool, counts: bool, changes: bool
) -> None:
    editor = make_editor(repo)
    session = editor.state.session
    session.collapse("src")
    session.show_counts = counts
    if hidden:
        session.hide("src")
    export = operation(editor, "src/tree.svg")
    assert export.rendering_changes() is changes
    export.stage()
    assert editor.state.session is session
    assert session.entry("src/tree.svg") is None
    assert repo.git_bytes("show", ":src/tree.svg") == export.saved.content


def test_explicit_hidden_new_path_does_not_change_rendering(repo: Repo) -> None:
    editor = make_editor(repo)
    editor.state.session.hidden.add("tree.svg")
    export = operation(editor)
    assert not export.rendering_changes()


def test_svg_outside_selected_root_stages_without_changing_draft(repo: Repo) -> None:
    make_editor(repo)
    editor = EditorController(capture_snapshot(repo.path / "src"), Settings(root="src"))
    snapshot = editor.state.snapshot
    export = operation(editor)
    assert not export.rendering_changes()
    export.stage()
    assert editor.state.snapshot is snapshot
    assert repo.git_bytes("show", ":tree.svg") == export.saved.content


def test_new_parent_directories_are_collapsed_and_existing_layout_survives(
    repo: Repo,
) -> None:
    editor = make_editor(repo)
    (repo.path / "assets/nested").mkdir(parents=True)
    export = operation(editor, "assets/nested/tree.svg")
    assert export.rendering_changes()
    export.update_saved()
    session = editor.state.session
    assert "assets" in session.collapsed
    assert "assets/nested" in session.collapsed
    assert "src" not in session.collapsed
    assert session.entry("assets/nested/tree.svg") is not None


def test_already_captured_path_does_not_change_tree(repo: Repo) -> None:
    editor = make_editor(repo)
    export = operation(editor)
    export.update_saved()
    assert not export.rendering_changes()


def test_failed_update_leaves_first_saved_svg_and_draft_intact(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = make_editor(repo)
    export = operation(editor)
    initial = export.saved
    state, snapshot, session = editor.state, editor.state.snapshot, editor.state.session
    index = (repo.path / ".git/index").read_bytes()

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(staging_module, "publish_write", fail)
    with pytest.raises(OSError, match="disk full"):
        export.update_saved()
    assert export.saved is initial
    assert initial.path.read_bytes() == initial.content
    assert editor.state is state
    assert state.snapshot is snapshot
    assert state.session is session
    assert (repo.path / ".git/index").read_bytes() == index


def test_failed_stage_retains_completed_update_and_can_retry(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = make_editor(repo)
    export = operation(editor)
    export.update_saved()
    saved, session = export.saved, editor.state.session
    lock = repo.path / ".git/index.lock"
    lock.write_text("locked", encoding="utf-8")
    with pytest.raises(GitEnvironmentError, match="index.lock"):
        export.stage()
    assert export.saved is saved
    assert saved.path.read_bytes() == saved.content
    assert editor.state.session is session
    assert session.entry("tree.svg") is not None
    assert "tree.svg" not in repo.git("ls-files").splitlines()
    lock.unlink()
    export.stage()
    assert repo.git_bytes("show", ":tree.svg") == saved.content


@pytest.mark.parametrize("action", ["update_saved", "stage"])
@pytest.mark.parametrize("change", ["edit", "delete", "symlink"])
def test_external_change_stops_replacement_and_staging(
    repo: Repo, action: str, change: str
) -> None:
    editor = make_editor(repo)
    export = operation(editor)
    session = editor.state.session
    if change == "edit":
        export.saved.path.write_text("external", encoding="utf-8")
    elif change == "delete":
        export.saved.path.unlink()
    else:
        export.saved.path.unlink()
        export.saved.path.symlink_to(repo.path / "readme")
    with pytest.raises(MarkerError):
        getattr(export, action)()
    assert editor.state.session is session
    assert "tree.svg" not in repo.git("ls-files").splitlines()
    if change == "edit":
        assert export.saved.path.read_text(encoding="utf-8") == "external"
    elif change == "delete":
        assert not export.saved.path.exists()
    else:
        assert export.saved.path.is_symlink()


@pytest.mark.parametrize(
    "name",
    [
        "[tree].svg",
        pytest.param(
            "[tree]*.svg",
            marks=pytest.mark.skipif(
                os.name == "nt", reason="Windows filenames cannot contain asterisks"
            ),
        ),
    ],
)
def test_stage_preserves_unrelated_index_and_treats_pathspec_characters_literally(
    repo: Repo,
    name: str,
) -> None:
    editor = make_editor(repo)
    export = operation(editor, name)
    repo.write("t.svg", "leave untracked even though it matches the glob")
    repo.write("readme", "new staged text")
    repo.add("readme")
    before = repo.git("ls-files", "--stage")
    export.stage()
    after = repo.git("ls-files", "--stage")
    assert all(line in after.splitlines() for line in before.splitlines())
    assert "t.svg" not in repo.git("ls-files").splitlines()
    assert repo.git_bytes("show", f":{name}") == export.saved.content
    assert name not in editor.preview()


def test_stage_honors_git_clean_filters(repo: Repo) -> None:
    editor = make_editor(repo)
    repo.write(".gitattributes", "*.svg filter=example\n")
    repo.git("config", "filter.example.clean", "sed s/Project/Filtered/g")
    editor.state.session.set_annotation("readme", "Project")
    export = operation(editor)
    export.stage()
    assert repo.git_bytes("show", ":tree.svg") == export.saved.content.replace(
        b"Project", b"Filtered"
    )
    assert export.saved.path.read_bytes() == export.saved.content


def test_external_change_during_blob_preparation_does_not_stage(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = make_editor(repo)
    export = operation(editor)
    git = staging_module._git

    def change(repository: Path, *args: str, input_bytes: bytes | None = None) -> bytes:
        result = git(repository, *args, input_bytes=input_bytes)
        if args[0] == "hash-object":
            export.saved.path.write_text("external", encoding="utf-8")
        return result

    monkeypatch.setattr(staging_module, "_git", change)
    with pytest.raises(MarkerError, match="changed externally"):
        export.stage()
    assert "tree.svg" not in repo.git("ls-files").splitlines()
    assert export.saved.path.read_text(encoding="utf-8") == "external"


def test_stage_rejects_newly_ignored_svg(repo: Repo) -> None:
    editor = make_editor(repo)
    export = operation(editor)
    repo.write(".gitignore", "tree.svg\n")
    with pytest.raises(MarkerError, match="ignored"):
        export.stage()
    assert "tree.svg" not in repo.git("ls-files").splitlines()


@pytest.mark.parametrize(
    ("executable", "filemode", "expected"),
    [
        (False, True, "100644"),
        pytest.param(
            True,
            True,
            "100755",
            marks=pytest.mark.skipif(
                os.name == "nt", reason="Windows chmod cannot set executable bits"
            ),
        ),
        (True, False, "100644"),
    ],
)
def test_stage_preserves_git_executable_mode(
    repo: Repo, executable: bool, filemode: bool, expected: str
) -> None:
    editor = make_editor(repo)
    export = operation(editor)
    export.saved.path.chmod(0o755 if executable else 0o644)
    repo.git("config", "core.filemode", str(filemode).lower())
    export.stage()
    assert repo.git("ls-files", "--stage", "tree.svg").startswith(expected)


def test_update_refreshes_adopted_svg_baseline(repo: Repo) -> None:
    editor = make_editor(repo)
    export = operation(editor)
    editor.accept_svg_save(export.saved)
    export.update_saved()
    assert editor.state.document_snapshot is export.saved
    assert editor.state.baseline is export.saved
    assert not editor.dirty
    editor.state.session.set_annotation("readme", "later")
    editor.write("tree.svg")
    assert "later" in repo.read("tree.svg")


def test_update_keeps_loaded_markdown_source_and_reconciliation(repo: Repo) -> None:
    editor = make_editor(repo)
    old = Document(build_tree([Entry("removed")]), Settings())
    old = replace(
        old,
        tree=replace(
            old.tree, children=(replace(old.tree.children[0], annotation="recover me"),)
        ),
    )
    write_document(old, repo.path / "source.md", create=True)
    editor.adopt(editor.prepare_load("source.md"))
    source, baseline = editor.state.document_path, editor.state.baseline
    review = editor.state.reconciliation
    assert review is not None
    before = review.snapshot()
    export = operation(editor)
    export.update_saved()
    assert editor.state.document_path == source
    assert editor.state.baseline is baseline
    assert editor.state.reconciliation is review
    assert review.snapshot() == before
    assert review.session is editor.state.session
    review.place("tree.svg")
    assert editor.state.session.annotations["tree.svg"] == "recover me"


def test_export_update_uses_selected_theme_without_changing_loaded_svg_source(
    repo: Repo,
) -> None:
    editor = make_editor(repo)
    original = operation(editor, "source.svg")
    editor.accept_svg_save(original.saved)
    source_snapshot = editor.state.document_snapshot
    source_bytes = original.saved.path.read_bytes()
    dark = SvgAppearance(theme="dark")
    saved = publish_write(editor.prepare_svg_export("copy.svg", appearance=dark))
    export = SvgStaging(editor, saved, dark)
    export.update_saved()
    parsed = parse_artifact(export.saved.content, location="copy.svg")
    assert parsed.appearance == dark
    assert editor.state.svg_appearance == SvgAppearance()
    assert editor.state.document_path == original.saved.path
    assert editor.state.document_snapshot is source_snapshot
    assert editor.state.baseline is source_snapshot
    assert original.saved.path.read_bytes() == source_bytes
    assert editor.dirty
