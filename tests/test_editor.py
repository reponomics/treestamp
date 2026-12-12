"""Fixed-snapshot editor journeys and transactional document writes."""

import tomllib
from dataclasses import replace

import pytest

from treestamp.document import (
    ATTRIBUTION,
    Document,
    extract_region,
    load_document,
    parse_document,
    write_document,
)
from treestamp.editor import OPEN_UPDATED_NOTICE, EditorController
from treestamp.errors import MarkerError
from treestamp.gitio import capture_snapshot
from treestamp.model import TEXT_STYLES, Entry, Settings, build_tree

from .conftest import Repo, run_cli


def make_editor(repo: Repo) -> EditorController:
    for path in ("src/pkg/leaf", "src/a", "src/b", "readme"):
        repo.write(path, path)
    repo.add(".")
    editor = EditorController(capture_snapshot(repo.path), Settings())
    editor.state.session.expand("src")
    editor.state.session.expand("src/pkg")
    return editor


@pytest.mark.parametrize("style", TEXT_STYLES)
def test_preview_includes_attribution_without_changing_draft(
    repo: Repo, style: str
) -> None:
    editor = make_editor(repo)
    session = editor.state.session
    session.settings = replace(session.settings, style=style)
    without_trailer = editor.preview()
    assert ATTRIBUTION not in without_trailer
    session.settings = replace(session.settings, attribution=True)
    before = session.draft_signature()
    assert editor.preview() == without_trailer + f"\n{ATTRIBUTION}\n"
    assert session.draft_signature() == before
    session.settings = replace(session.settings, attribution=False)
    assert editor.preview() == without_trailer


def test_write_collapse_expand_keeps_session_only_curation(repo: Repo) -> None:
    editor = make_editor(repo)
    session = editor.state.session
    session.set_annotation("src/pkg/leaf", "remembered")
    session.hide("src/b")
    original = session.draft_signature()
    session.collapse("src")
    destination = repo.path / "tree.md"
    write_document(editor.document(), destination, create=True)
    document, _ = load_document(destination)
    assert document is not None and not document.hidden
    assert "remembered" not in destination.read_text(encoding="utf-8")
    session.expand("src")
    assert session.draft_signature() == original
    editor.write(str(destination.relative_to(repo.path)))
    assert "remembered" in destination.read_text(encoding="utf-8")


def test_open_updates_draft_and_notifies_without_writing(repo: Repo) -> None:
    editor = make_editor(repo)
    destination = repo.path / "stale.md"
    stale = build_tree([Entry("src/a"), Entry("obsolete")])
    write_document(Document(stale), destination, create=True)
    before = destination.read_bytes()
    candidate = editor.prepare_load(str(destination.relative_to(repo.path)))
    paths = {node.path for node in candidate.session.printed_tree().walk()}
    assert paths == {"src", "src/a", "src/b", "src/pkg", "readme"}
    assert not candidate.session.saved_hidden()
    assert candidate.status == OPEN_UPDATED_NOTICE
    assert candidate.dirty
    assert editor.state.document_path is None
    assert destination.read_bytes() == before
    editor.adopt(candidate)
    editor.write(str(destination.relative_to(repo.path)))
    assert not editor.dirty
    reopened = editor.prepare_load(str(destination.relative_to(repo.path)))
    assert reopened.status == "Treestamp is up to date"
    assert not reopened.dirty


def test_open_captures_new_index_then_edits_use_fixed_snapshot(repo: Repo) -> None:
    editor = make_editor(repo)
    destination = repo.path / "tree.md"
    write_document(editor.document(), destination, create=True)
    repo.write("src/new")
    repo.add("src/new")
    candidate = editor.prepare_load(str(destination.relative_to(repo.path)))
    assert "src/new" not in {node.path for node in editor.state.snapshot.tree.walk()}
    assert "src/new" in {node.path for node in candidate.snapshot.tree.walk()}
    editor.adopt(candidate)
    assert "src/new" in {node.path for node in candidate.session.printed_tree().walk()}
    before = editor.region_text()
    repo.git("rm", "-f", "src/a")
    repo.write("src/later")
    repo.add("src/later")
    candidate.session.collapse("src")
    candidate.session.expand("src")
    assert editor.region_text() == before
    editor.write(str(destination.relative_to(repo.path)))
    assert "later" not in destination.read_text(encoding="utf-8")
    assert "├── a" in destination.read_text(encoding="utf-8")


def test_hidden_absent_path_survives_update_and_retracking(repo: Repo) -> None:
    editor = make_editor(repo)
    editor.state.session.hide("src/b")
    destination = repo.path / "tree.md"
    write_document(editor.document(), destination, create=True)
    repo.git("rm", "--cached", "src/b")
    assert run_cli("update", str(destination.relative_to(repo.path)))[0] == 0
    editor.adopt(editor.prepare_load(str(destination.relative_to(repo.path))))
    assert editor.state.session.saved_hidden() == frozenset({"src/b"})
    before = destination.read_bytes()
    editor.write(str(destination.relative_to(repo.path)))
    assert destination.read_bytes() == before
    repo.add("src/b")
    assert run_cli("update", str(destination.relative_to(repo.path)))[0] == 0
    document, _ = load_document(destination)
    assert document is not None and document.hidden == frozenset({"src/b"})
    assert "src/b" not in {node.path for node in document.tree.walk()}


def test_failed_load_and_conflicting_write_preserve_draft(repo: Repo) -> None:
    editor = make_editor(repo)
    destination = repo.path / "tree.md"
    write_document(editor.document(), destination, create=True)
    editor.adopt(editor.prepare_load("tree.md"))
    editor.state.session.set_annotation("src", "unwritten")
    state = editor.state
    signature = state.session.draft_signature()
    destination.write_text("concurrent edit\n", encoding="utf-8")
    with pytest.raises(MarkerError):
        editor.write(str(destination.relative_to(repo.path)))
    with pytest.raises(MarkerError):
        editor.prepare_load(str(destination.relative_to(repo.path)))
    assert editor.state is state
    assert state.session.draft_signature() == signature
    assert destination.read_text(encoding="utf-8") == "concurrent edit\n"


def test_document_location_does_not_rebase_root_or_hidden(repo: Repo) -> None:
    editor = make_editor(repo)
    editor.adopt(editor.prepare_new("src"))
    editor.state.session.hide("b")
    destination = repo.write(
        "docs/map.md",
        "Before\n<!-- treestamp:start -->\nold junk\n<!-- treestamp:end -->\nAfter\n",
    )
    editor.write(str(destination.relative_to(repo.path)))
    document, _ = load_document(destination)
    assert document is not None and document.settings.root == "src"
    assert document.hidden == frozenset({"src/b"})
    assert destination.read_text(encoding="utf-8").startswith("Before\n")
    assert destination.read_text(encoding="utf-8").endswith("After\n")
    assert editor.region_text().encode() == extract_region(destination.read_bytes())
    reopened = editor.prepare_load(str(destination.relative_to(repo.path)))
    assert reopened.root == repo.path / "src"
    with pytest.raises(MarkerError):
        editor.prepare_new("../outside")


@pytest.mark.parametrize(
    ("entered", "canonical"),
    [
        ("./src", "src"),
        ("./src/", "src"),
        ("././src", "src"),
        ("src/./pkg/", "src/pkg"),
        ("src//pkg", "src/pkg"),
        ("./", "."),
    ],
)
def test_new_root_normalizes_dialog_spelling(
    repo: Repo, entered: str, canonical: str
) -> None:
    editor = make_editor(repo)
    candidate = editor.prepare_new(entered)
    assert candidate.session.settings.root == canonical
    assert candidate.root == repo.path / canonical
    editor.adopt(candidate)
    document = parse_document(editor.region_text().encode())
    assert document.settings.root == canonical


@pytest.mark.parametrize("root", ["", "/src", "../src", "./../src", "src/../src"])
def test_new_root_normalization_still_rejects_invalid_paths(
    repo: Repo, root: str
) -> None:
    editor = make_editor(repo)
    state = editor.state
    with pytest.raises(MarkerError):
        editor.prepare_new(root)
    assert editor.state is state


@pytest.mark.parametrize("operation", ["open", "new"])
def test_root_selection_cannot_enter_initialized_submodule(
    repo: Repo, operation: str
) -> None:
    editor = make_editor(repo)
    repo.commit()
    repo.git(
        "-c",
        "protocol.file.allow=always",
        "submodule",
        "add",
        "-q",
        str(repo.path),
        "module",
    )
    destination = repo.path / "tree.md"
    write_document(
        Document(build_tree([Entry("src/a")]), Settings(root="module")),
        destination,
        create=True,
    )
    state = editor.state
    with pytest.raises(MarkerError, match="selected root is a tracked leaf"):
        if operation == "open":
            editor.prepare_load(str(destination.relative_to(repo.path)))
        else:
            editor.prepare_new("module")
    assert editor.state is state


def test_noncanonical_open_is_dirty_even_when_semantics_unchanged(repo: Repo) -> None:
    editor = make_editor(repo)
    destination = repo.path / "tree.md"
    write_document(editor.document(), destination, create=True)
    destination.write_bytes(
        destination.read_bytes().replace(
            b"<!-- treestamp:start -->\n", b"<!-- treestamp:start -->\n\n"
        )
    )
    before = destination.read_bytes()
    candidate = editor.prepare_load(str(destination.relative_to(repo.path)))
    assert candidate.status == OPEN_UPDATED_NOTICE
    assert candidate.dirty
    assert destination.read_bytes() == before


def region_metadata(region: str) -> dict[str, object]:
    _, separator, remainder = region.partition("<!-- treestamp:config\n")
    return tomllib.loads(remainder.partition("-->\n")[0]) if separator else {}


def test_special_rows_follow_expansion_hiding_and_selected_root(repo: Repo) -> None:
    for path in (
        "src/docs  # drafts/a.txt",
        "src/docs  # drafts/notes  # draft.md",
        "src/z  # last.txt",
    ):
        repo.write(path)
    repo.add(".")
    editor = EditorController(
        capture_snapshot(repo.path / "src", repository=repo.path),
        Settings(root="src"),
    )
    session = editor.state.session
    collapsed_rows = [
        {"row": 1, "path": "src/docs  # drafts"},
        {"row": 2, "path": "src/z  # last.txt"},
    ]
    assert region_metadata(editor.region_text())["special_paths"] == collapsed_rows
    with editor.edit():
        session.expand("docs  # drafts")
        session.set_annotation("docs  # drafts/notes  # draft.md", "Keep  # literal")
    expanded = editor.region_text()
    assert region_metadata(expanded)["special_paths"] == [
        {"row": 1, "path": "src/docs  # drafts"},
        {"row": 3, "path": "src/docs  # drafts/notes  # draft.md"},
        {"row": 4, "path": "src/z  # last.txt"},
    ]
    with editor.edit():
        session.collapse("docs  # drafts")
    assert region_metadata(editor.region_text())["special_paths"] == collapsed_rows
    with editor.edit():
        session.expand("docs  # drafts")
    assert editor.region_text() == expanded
    with editor.edit():
        session.hide("docs  # drafts/notes  # draft.md")
    hidden = region_metadata(editor.region_text())
    assert hidden["hidden"] == ["src/docs  # drafts/notes  # draft.md"]
    assert hidden["special_paths"] == [
        {"row": 1, "path": "src/docs  # drafts"},
        {"row": 3, "path": "src/z  # last.txt"},
    ]
    session.show_hidden = True
    assert region_metadata(editor.region_text()) == hidden
    with editor.edit():
        session.unhide("docs  # drafts/notes  # draft.md")
    assert editor.region_text() == expanded
    with editor.edit():
        session.hide("docs  # drafts")
    hidden_parent = region_metadata(editor.region_text())
    assert hidden_parent["hidden"] == ["src/docs  # drafts"]
    assert hidden_parent["special_paths"] == [{"row": 1, "path": "src/z  # last.txt"}]
    with editor.edit():
        session.unhide("docs  # drafts")
    assert editor.region_text() == expanded


def test_new_editor_preflights_and_expands_more_than_100_special_entries(
    repo: Repo,
) -> None:
    names = [f"docs/file{i:03d}  # draft" for i in range(101)]
    for name in names:
        repo.write(name)
    repo.add(".")
    editor = EditorController(capture_snapshot(repo.path), Settings())
    assert "special_paths" not in region_metadata(editor.region_text())
    with editor.edit():
        editor.state.session.expand("docs")
    assert region_metadata(editor.region_text())["special_paths"] == [
        {"row": row, "path": path} for row, path in enumerate(names, 2)
    ]
    write_document(editor.document(), repo.path / "tree.md", create=True)
    loaded, _ = load_document(repo.path / "tree.md")
    assert loaded == editor.document()


def test_load_reindexes_special_rows_after_new_source_entries(repo: Repo) -> None:
    repo.write("z  # draft.md")
    repo.add(".")
    editor = EditorController(capture_snapshot(repo.path), Settings())
    with editor.edit():
        editor.state.session.set_annotation("z  # draft.md", "retain  # this")
    write_document(editor.document(), repo.path / "tree.md", create=True)
    original = repo.read("tree.md")
    assert region_metadata(original)["special_paths"] == [
        {"row": 1, "path": "z  # draft.md"}
    ]
    repo.write("a  # new.md")
    repo.add("a  # new.md")
    editor.adopt(editor.prepare_load("tree.md"))
    assert repo.read("tree.md") == original
    assert region_metadata(editor.region_text())["special_paths"] == [
        {"row": 1, "path": "a  # new.md"},
        {"row": 2, "path": "z  # draft.md"},
    ]
    parsed = parse_document(editor.region_text().encode())
    assert {node.path: node.annotation for node in parsed.tree.walk()} == {
        "a  # new.md": "",
        "z  # draft.md": "retain  # this",
    }
    assert editor.dirty
    editor.write("tree.md")
    assert not editor.prepare_load("tree.md").dirty


@pytest.mark.parametrize("changed", ["count", "target"])
def test_counts_and_symlink_changes_are_noticed(repo: Repo, changed: str) -> None:
    from treestamp.gitio import Snapshot

    tree = build_tree(
        [Entry("src/a"), Entry("src/b"), Entry("shortcut", "symlink", "new")]
    )
    snapshot = Snapshot(repo.path, repo.path, tree)
    original = EditorController(snapshot, Settings()).document()
    src, shortcut = original.tree.children
    if changed == "count":
        src = replace(src, files=1)
    else:
        shortcut = replace(shortcut, target="old")
    original = replace(original, tree=replace(original.tree, children=(src, shortcut)))
    editor = EditorController(snapshot, Settings(), loaded_document=original)
    assert editor.state.status == OPEN_UPDATED_NOTICE


def test_dirty_uses_output_for_count_and_root_only_style_choices(repo: Repo) -> None:
    repo.write("leaf")
    repo.add(".")
    editor = EditorController(capture_snapshot(repo.path), Settings())
    assert not editor.dirty
    editor.state.session.show_counts = False
    assert not editor.dirty, "counts have no printed effect when no folder is collapsed"
    destination = repo.path / "tree.md"
    write_document(editor.document(), destination, create=True)
    editor.adopt(editor.prepare_load("tree.md"))
    editor.state.session.show_counts = True
    assert not editor.dirty
    assert editor.state.baseline is editor.state.document_snapshot

    empty = EditorController(
        replace(editor.state.snapshot, tree=build_tree([])), Settings()
    )
    empty.state.session.settings = replace(empty.state.session.settings, style="ascii")
    assert not empty.dirty, "root-only ASCII and Unicode print the same bytes"
    empty.state.session.settings = replace(
        empty.state.session.settings, style="unicode"
    )
    assert not empty.dirty


def test_dirty_tracks_restoring_original_bytes_after_a_changed_open(repo: Repo) -> None:
    repo.write("src/leaf")
    repo.add(".")
    snapshot = capture_snapshot(repo.path)
    original_editor = EditorController(snapshot, Settings(show_counts=False))
    destination = repo.path / "tree.md"
    write_document(original_editor.document(), destination, create=True)
    # Keep the original CRLF bytes and unrelated document content as the baseline.
    destination.write_bytes(
        b"Before\r\n" + destination.read_bytes().replace(b"\n", b"\r\n") + b"After\r\n"
    )
    original, saved = load_document(destination)
    assert original is not None and saved is not None
    editor = EditorController(
        snapshot,
        Settings(),
        loaded_document=original,
        document_snapshot=saved,
        document_path=destination,
    )
    assert editor.dirty and editor.state.status == OPEN_UPDATED_NOTICE
    editor.state.session.show_counts = False
    assert not editor.dirty, "restoring the original output clears unwritten state"
    editor.state.session.show_counts = True
    assert editor.dirty
    assert destination.read_bytes() == saved.content


@pytest.mark.parametrize("name", ["a [gitlink]", "nested/a [gitlink]"])
def test_initial_syntax_colliding_source_retains_file_identity(
    repo: Repo, name: str
) -> None:
    repo.write(name)
    repo.add(".")
    editor = EditorController(capture_snapshot(repo.path), Settings())
    for parent in name.split("/")[:-1]:
        editor.state.session.expand(parent)
    loaded = parse_document(editor.region_text().encode())
    child = next(node for node in loaded.tree.walk() if node.path == name)
    assert child.kind == "file" and child.name == name.rsplit("/", 1)[-1]


def test_failed_source_preflight_preserves_loaded_draft(repo: Repo) -> None:
    editor = make_editor(repo)
    write_document(editor.document(), repo.path / "tree.md", create=True)
    editor.adopt(editor.prepare_load("tree.md"))
    before = editor.region_text()
    state = editor.state
    repo.add(".")
    target = repo.blob(b"null")
    repo.git("update-index", "--add", "--cacheinfo", f"120000,{target},src/pkg/link")
    with pytest.raises(MarkerError, match="cannot load safely"):
        editor.prepare_load("tree.md")
    assert editor.state is state and editor.region_text() == before
    assert repo.read("tree.md") == before


def test_annotation_can_duplicate_a_special_filename_without_changing_identity(
    repo: Repo,
) -> None:
    repo.write("x")
    repo.write("x  # y")
    repo.add(".")
    editor = EditorController(capture_snapshot(repo.path), Settings())
    session = editor.state.session
    with editor.edit():
        session.set_annotation("x", "y")
    parsed = parse_document(editor.region_text().encode())
    assert {node.path: node.annotation for node in parsed.tree.walk()} == {
        "x": "y",
        "x  # y": "",
    }
    assert region_metadata(editor.region_text())["special_paths"] == [
        {"row": 2, "path": "x  # y"}
    ]
    before = editor.region_text()
    with pytest.raises(MarkerError, match="single line"), editor.edit():
        session.hide("x")
        session.set_annotation("x  # y", "invalid\nannotation")
    assert editor.region_text() == before


def test_preflight_only_checks_selected_subtree(repo: Repo) -> None:
    repo.write("good/leaf")
    repo.write("other/a [gitlink]")
    repo.add(".")
    snapshot = capture_snapshot(repo.path / "good", repository=repo.path)
    editor = EditorController(snapshot, Settings(root="good"))
    write_document(editor.document(), repo.path / "tree.md", create=True)
    assert "leaf" in repo.read("tree.md")


@pytest.mark.parametrize("after_start", [False, True])
@pytest.mark.parametrize("after_config", [False, True])
@pytest.mark.parametrize("before_end", [False, True])
@pytest.mark.parametrize("eol", [b"\n", b"\r\n"])
def test_loaded_editor_preserves_optional_spacing_in_copy_and_write(
    repo: Repo, after_start: bool, after_config: bool, before_end: bool, eol: bytes
) -> None:
    editor = make_editor(repo)
    editor.state.session.hide("src/b")
    editor.state.session.settings = replace(
        editor.state.session.settings, attribution=True
    )
    write_document(editor.document(), repo.path / "tree.md", create=True)
    destination = repo.path / "tree.md"
    region = destination.read_bytes()
    for marker, keep in (
        (b"<!-- treestamp:start -->\n", after_start),
        (b"\n-->\n", after_config),
    ):
        if not keep:
            region = region.replace(marker + b"\n", marker)
    if not before_end:
        region = region.replace(
            b"\n\n<!-- treestamp:end -->", b"\n<!-- treestamp:end -->"
        )
    region = region.replace(b"\n", eol)
    original = b"# Intro" + eol + region + b"Other prose." + eol
    destination.write_bytes(original)
    editor.adopt(editor.prepare_load("tree.md"))
    assert not editor.dirty
    assert editor.state.status == "Treestamp is up to date"
    assert editor.region_text().encode() == region
    assert destination.read_bytes() == original

    editor.state.session.set_annotation("src/a", "note")
    expected = region.replace(b" a" + eol, b" a  # note" + eol)
    assert expected != region
    assert editor.dirty
    assert editor.region_text().encode() == expected
    editor.write("tree.md")
    assert (
        destination.read_bytes() == b"# Intro" + eol + expected + b"Other prose." + eol
    )
    assert not editor.dirty


def test_copy_omits_file_bom_but_write_preserves_it(repo: Repo) -> None:
    editor = make_editor(repo)
    write_document(editor.document(), repo.path / "tree.md", create=True)
    destination = repo.path / "tree.md"
    region = destination.read_bytes()
    original = b"\xef\xbb\xbf" + region
    destination.write_bytes(original)
    editor.adopt(editor.prepare_load("tree.md"))
    assert not editor.dirty
    assert editor.region_text().encode() == region
    editor.write("tree.md")
    assert destination.read_bytes() == original


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_editor_preserves_authored_toml_until_hidden_paths_change(
    repo: Repo, eol: str
) -> None:
    hidden = (
        "release-checklist-for-project-maintainers.md",
        "supporting-documentation-for-release-process.md",
        "development-environment-setup-instructions.md",
    )
    for path in hidden:
        repo.write(path)
    editor = make_editor(repo)
    for path in hidden:
        editor.state.session.hide(path)
    write_document(editor.document(), repo.path / "tree.md", create=True)
    destination = repo.path / "tree.md"
    region = destination.read_bytes().decode("utf-8")
    start = region.index("<!-- treestamp:config")
    end = region.index("-->", start) + 3
    authored = (
        "<!-- treestamp:config\n"
        "# Keep the maintainer's explanation and preferred ordering.\n"
        "root = '.'\n"
        "hidden = [\n"
        + "".join(f"    '{path}',  # Maintainer-only notes\n" for path in hidden)
        + "]\n-->"
    )
    original = (region[:start] + authored + region[end:]).replace("\n", eol)
    destination.write_bytes(original.encode())
    editor.adopt(editor.prepare_load("tree.md"))
    assert not editor.dirty
    assert editor.region_text() == original

    editor.state.session.set_annotation("src/a", "note")
    edited = original.replace(" a" + eol, " a  # note" + eol)
    assert edited != original
    assert editor.region_text() == edited
    editor.write("tree.md")
    assert destination.read_bytes() == edited.encode()
    assert not editor.dirty

    editor.state.session.hide("src/b")
    changed = editor.region_text()
    payload = changed.split("<!-- treestamp:config" + eol, 1)[1].split(eol + "-->", 1)[
        0
    ]
    assert "Maintainer-only notes" not in payload
    assert all(len(line) <= 80 for line in payload.splitlines())
    assert len(payload.splitlines()) > 2
    parsed = parse_document(changed.encode())
    assert parsed.hidden == frozenset((*hidden, "src/b"))
    assert region_metadata(changed.replace(eol, "\n"))["hidden"] == sorted(
        parsed.hidden
    )
    editor.write("tree.md")
    assert destination.read_bytes() == changed.encode()
    editor.adopt(editor.prepare_load("tree.md"))
    assert not editor.dirty


def test_dirty_guard_detects_unrepresentable_direct_session_mutation(
    repo: Repo,
) -> None:
    editor = make_editor(repo)
    editor.state.session.annotations["src/a"] = "bad\nannotation"
    assert editor.dirty
    with pytest.raises(MarkerError, match="single line"):
        editor.region_text()


def test_load_retains_removed_annotations_for_manual_review(repo: Repo) -> None:
    editor = make_editor(repo)
    editor.state.session.set_annotation("src/a", "first")
    write_document(editor.document(), repo.path / "tree.md", create=True)
    repo.git("mv", "src/a", "src/renamed")
    editor.adopt(editor.prepare_load("tree.md"))
    review = editor.state.reconciliation
    assert review is not None and review.current is not None
    assert review.current.path == "src/a"
    assert "1 annotation to review" in editor.state.status
    assert "src/renamed" not in editor.state.session.annotations
    with editor.edit():
        review.place("src/renamed")
    editor.write("tree.md")
    assert "renamed  # first" in repo.read("tree.md")
    assert review.can_undo
    assert not editor.dirty


def test_rejected_placement_restores_queue_and_draft(repo: Repo) -> None:
    editor = make_editor(repo)
    editor.state.session.set_annotation("src/a", "first")
    write_document(editor.document(), repo.path / "tree.md", create=True)
    repo.git("mv", "src/a", "src/renamed")
    editor.adopt(editor.prepare_load("tree.md"))
    review = editor.state.reconciliation
    assert review is not None
    before = review.snapshot(), editor.state.session.state()
    with pytest.raises(MarkerError, match="rejected"), editor.edit():
        review.place("src/renamed")
        raise MarkerError("rejected")
    assert (review.snapshot(), editor.state.session.state()) == before


def test_new_document_does_not_inherit_review_decisions(repo: Repo) -> None:
    editor = make_editor(repo)
    editor.state.session.set_annotation("src/a", "first")
    write_document(editor.document(), repo.path / "tree.md", create=True)
    repo.git("mv", "src/a", "src/renamed")
    editor.adopt(editor.prepare_load("tree.md"))
    assert editor.state.reconciliation is not None
    editor.state.reconciliation.skip_current()
    editor.adopt(editor.prepare_new("."))
    assert editor.state.reconciliation is None


def test_rejected_directory_placement_restores_entire_recursive_batch(
    repo: Repo,
) -> None:
    editor = make_editor(repo)
    session = editor.state.session
    session.set_annotation("src/a", "first")
    session.set_annotation("src/pkg/leaf", "nested")
    write_document(editor.document(), repo.path / "tree.md", create=True)
    repo.git("mv", "src", "lib")
    editor.adopt(editor.prepare_load("tree.md"))
    review = editor.state.reconciliation
    assert review is not None and review.current is not None
    assert review.current.path == "src"
    before = review.snapshot(), editor.state.session.state()
    with pytest.raises(MarkerError, match="rejected"), editor.edit():
        review.place("lib")
        assert review.placed_count == 2
        raise MarkerError("rejected")
    assert (review.snapshot(), editor.state.session.state()) == before
