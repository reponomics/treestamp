"""Named identities survive local maintenance, editor operations and SVG exchange."""

from dataclasses import replace

import pytest

from treestamp.artifacts import parse_artifact
from treestamp.cli_inputs import new_editor, read_source
from treestamp.document import Document, extract_region, parse_document, render_region
from treestamp.errors import MarkerError
from treestamp.model import Entry, Settings, build_tree
from treestamp.svg import parse_svg

from .conftest import Repo, run_cli


def source_file(repo):
    repo.write("src/main.py")
    repo.write("docs/guide.md")
    first_tree = build_tree([Entry("main.py")])
    first_tree = replace(
        first_tree,
        children=(replace(first_tree.children[0], annotation="source note"),),
    )
    first = Document(
        first_tree,
        Settings(root="src", style="ascii-plus", align_annotations=True),
        id="source",
    )
    second = Document(
        build_tree([Entry("guide.md")]),
        Settings(root="docs", style="ascii"),
        id="guide",
    )
    a = render_region(first).encode().replace(b"\n", b"\r\n")
    b = render_region(second).encode()
    path = repo.write("README.md")
    path.write_bytes(b"Before\n" + a + b"Between\n" + b + b"After\n")
    repo.add(".")
    return path, first, a, b


def test_cli_selection_print_update_and_svg_export_preserve_identity_and_siblings(
    repo,
) -> None:
    path, first, original, sibling = source_file(repo)
    before = path.read_bytes()
    code, printed, error = run_cli("load", "README.md", "--id", first.id, "--print")
    assert code == 0 and not error
    assert printed.encode() == original
    assert run_cli("check", "README.md", "--id", first.id)[0] == 0
    repo.write("src/new.py")
    repo.add("src")
    assert run_cli("update", "README.md", "--id", first.id)[0] == 0
    after = path.read_bytes()
    assert after != before
    assert extract_region(after, treestamp_id="guide") == sibling
    maintained = parse_document(after, treestamp_id=first.id)
    assert maintained.id == first.id
    assert maintained.settings == first.settings
    assert "new.py" in {node.name for node in maintained.tree.walk()}
    assert run_cli("check", "README.md", "--id", first.id)[0] == 0
    code, svg, error = run_cli(
        "export",
        "--load",
        "README.md",
        "--id",
        first.id,
        "--format",
        "svg",
        "--stdout",
        "--icons",
    )
    assert code == 0 and not error
    artifact = parse_svg(svg.encode())
    assert artifact.document == maintained and artifact.appearance.icons
    repo.write("tree.svg", svg)
    assert parse_artifact(svg.encode(), treestamp_id=first.id).document == maintained
    assert run_cli("load", "tree.svg", "--id", first.id, "--print")[0] == 0
    with pytest.raises(MarkerError, match="not found"):
        parse_artifact(svg.encode(), treestamp_id="guide")


def test_explicit_missing_id_never_creates_a_fallback(
    repo,
) -> None:
    path, first, original, _ = source_file(repo)
    before = path.read_bytes()
    code, output, error = run_cli("--print")
    assert code == 0 and not error and output.encode() == original
    assert parse_document(output.encode()).id == first.id
    for args in [
        ("--id", "missing", "--print"),
        ("load", "README.md", "--id", "missing", "--print"),
        ("update", "README.md", "--id", "missing"),
    ]:
        code, output, error = run_cli(*args)
        assert code == 2 and not output and error
        assert path.read_bytes() == before
    code, output, error = run_cli("new", "--id", "fresh", "--print")
    assert code == 0 and not error
    assert parse_document(output.encode()).id == "fresh"
    with pytest.raises(MarkerError, match="not found"):
        read_source("README.md", allow_absent=True, treestamp_id="missing")


def test_editor_loaded_identity_stays_fixed_through_curation_write_and_reconciliation(
    repo,
) -> None:
    path, first, original, sibling = source_file(repo)
    editor = read_source("README.md", treestamp_id=first.id).editor()
    assert editor.state.treestamp_id == first.id
    assert not editor.dirty and editor.region_text().encode() == original
    with pytest.raises(MarkerError, match="already used"):
        editor.set_identifier("guide")
    with editor.edit():
        editor.state.session.set_annotation("", "edited")
    assert editor.dirty
    editor.write("README.md")
    assert not editor.dirty and editor.document().id == first.id
    assert extract_region(path.read_bytes(), treestamp_id="guide") == sibling
    (repo.path / "src/main.py").unlink()
    repo.add("src")
    candidate = editor.prepare_load("README.md", treestamp_id=first.id)
    assert candidate.treestamp_id == first.id
    assert candidate.reconciliation is not None and candidate.reconciliation.remaining
    editor.adopt(candidate)
    assert editor.document().id == first.id
    assert parse_svg(editor.svg_text().encode()).document.id == first.id


def test_fresh_identity_assignment_and_failed_edit_roll_back_without_changing_session(
    repo,
) -> None:
    repo.write("leaf")
    repo.add(".")
    editor = new_editor(None, treestamp_id="fresh")
    assert editor.document().id == "fresh" and not editor.dirty
    with pytest.raises(RuntimeError), editor.edit():
        editor.set_identifier("temporary")
        raise RuntimeError("rejected candidate")
    assert editor.document().id == "fresh" and not editor.dirty
    with editor.edit():
        editor.set_identifier("renamed")
    assert editor.dirty and editor.document().id == "renamed"
    assert editor.prepare_new(".", treestamp_id="next").treestamp_id == "next"


def test_editor_factory_rejects_conflicting_identity_before_capturing_repository(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock
    from uuid import uuid4

    capture = Mock()
    monkeypatch.setattr("treestamp.cli_inputs.capture_snapshot", capture)
    with pytest.raises(MarkerError, match="mutually exclusive"):
        new_editor(str(repo.path), treestamp_id=uuid4().hex, no_id=True)
    capture.assert_not_called()
