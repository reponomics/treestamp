"""Region identity is mutable data; captured ordinal selection owns targeting."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from treestamp.artifacts import parse_artifact
from treestamp.document import (
    Document,
    DocumentSnapshot,
    SelectionRequired,
    catalog_treestamps,
    extract_region,
    generate_treestamp_id,
    parse_document,
    prepare_content,
    prepare_write,
    publish_write,
    render_region,
    validate_id_change,
)
from treestamp.document_catalog import MAX_CATALOG_PREVIEW_CHARS, MAX_PREVIEW_CHARS
from treestamp.editor import EditorController
from treestamp.errors import MarkerError
from treestamp.gitio import capture_snapshot
from treestamp.model import Node, Settings
from treestamp.svg import render_svg


def stamp(identifier: str | None, note: str = "note") -> Document:
    return Document(
        Node(".", "", "dir", annotation=note), Settings(root="sub"), id=identifier
    )


def packed(*documents: Document) -> bytes:
    return b"Prose\n" + b"\n".join(
        render_region(document).encode() for document in documents
    )


def test_catalog_preserves_stored_preview_and_distinguishes_unknown_identity() -> None:
    healthy = render_region(stamp(None)).encode()
    invalid_tree = (
        render_region(stamp("duplicate")).encode().replace(b"./", b"not a tree")
    )
    invalid_metadata = (
        render_region(stamp("duplicate"))
        .encode()
        .replace(b'id = "duplicate"', b"id = [")
    )
    content = b"Prose\n" + healthy + invalid_tree + invalid_metadata
    choices = catalog_treestamps(content)
    assert [choice.index for choice in choices] == [1, 2, 3]
    assert choices[0].root == "sub" and "# note" in choices[0].preview
    assert choices[0].error is None and choices[0].identity_known
    assert (
        choices[1].id == "duplicate" and choices[1].identity_known and choices[1].error
    )
    assert not choices[2].identity_known and choices[2].error
    assert choices[0].start_line == 2
    assert choices[0].end_line < choices[1].start_line
    with pytest.raises(SelectionRequired) as required:
        parse_document(content)
    assert required.value.content is content
    assert required.value.choices == choices
    assert parse_document(content, region_index=1) == stamp(None)
    with pytest.raises(SelectionRequired):
        parse_document(content, treestamp_id="duplicate")
    with pytest.raises(MarkerError):
        parse_document(content, region_index=3)


def test_catalog_previews_have_per_entry_and_shared_budgets() -> None:
    content = packed(*(stamp(None, "x" * (MAX_PREVIEW_CHARS * 2)) for _ in range(50)))
    choices = catalog_treestamps(content)
    assert all(len(choice.preview) <= MAX_PREVIEW_CHARS for choice in choices)
    assert sum(len(choice.preview) for choice in choices) <= MAX_CATALOG_PREVIEW_CHARS
    assert all(choice.preview_truncated for choice in choices)
    assert any("truncated" in choice.preview for choice in choices)
    assert any(not choice.preview and choice.preview_truncated for choice in choices)


def test_identity_diagnostics_warn_without_parsing_sibling_trees() -> None:
    content = packed(stamp("one"), stamp("dup"), stamp("dup"), stamp(None))
    assert "duplicate" in parse_artifact(content, treestamp_id="one").warnings[0]
    assert (
        parse_artifact(packed(stamp(None), stamp(None)), region_index=1).warnings == ()
    )
    broken = (
        render_region(stamp("unknown")).encode().replace(b'id = "unknown"', b"id = [")
    )
    artifact = parse_artifact(content + broken, region_index=1)
    assert artifact.document.id == "one"
    assert any("unreadable" in warning for warning in artifact.warnings)


@pytest.mark.parametrize("index", [0, -1, 3, True, "1"])
def test_region_selector_requires_an_existing_positive_integer(index: object) -> None:
    with pytest.raises(MarkerError, match="region"):
        parse_document(packed(stamp(None), stamp(None)), region_index=index)  # type: ignore[arg-type]


def test_public_selectors_are_mutually_exclusive_for_markdown_and_svg() -> None:
    for content in (packed(stamp("a")), render_svg(stamp("a")).encode()):
        with pytest.raises(MarkerError, match="not both"):
            parse_artifact(content, treestamp_id="a", region_index=1)
        assert parse_artifact(content, region_index=1).region_index == 1


def test_identifier_changes_check_only_new_nonempty_values() -> None:
    content = packed(stamp("same"), stamp("same"), stamp("taken"))
    validate_id_change(content, "same", region_index=1)
    validate_id_change(content, None, region_index=1)
    validate_id_change(content, "new", region_index=1)
    with pytest.raises(MarkerError, match="already used"):
        validate_id_change(content, "taken", region_index=1)
    unknown = content + render_region(stamp("unknown")).encode().replace(
        b'id = "unknown"', b"id = ["
    )
    validate_id_change(unknown, "same", region_index=1)
    validate_id_change(unknown, None, region_index=1)
    with pytest.raises(MarkerError, match="cannot prove"):
        validate_id_change(unknown, "new", region_index=1)
    changed = replace(
        stamp("same"), tree=Node(".", "", "dir", annotation="content changed")
    )
    result = prepare_content(changed, "sub", unknown, region_index=1)
    assert parse_document(result, region_index=1) == changed


def test_generated_ids_use_four_lowercase_base32_digits_and_retry_collisions(
    monkeypatch,
) -> None:
    from treestamp import document_regions

    random = Mock(side_effect=[0, 1])
    monkeypatch.setattr(document_regions.secrets, "randbits", random)
    assert generate_treestamp_id({"tree-aaaa"}) == "tree-aaab"
    assert random.call_args_list[0].args == (20,)
    assert random.call_count == 2


def test_generated_id_collision_retries_are_bounded(monkeypatch) -> None:
    from treestamp import document_regions

    monkeypatch.setattr(document_regions.secrets, "randbits", lambda bits: 0)
    with pytest.raises(MarkerError):
        generate_treestamp_id({"tree-aaaa"})


def test_editor_rename_and_clear_keep_target_ordinal_and_whole_file_guard(repo) -> None:
    repo.write("sub/leaf")
    complete = replace(
        stamp("duplicate"),
        tree=Node(".", "", "dir", (Node("leaf", "leaf", "file"),), annotation="note"),
    )
    content = packed(complete, complete, stamp(None))
    path = repo.write("README.md")
    path.write_bytes(content)
    repo.add(".")
    document = parse_document(content, region_index=2)
    editor = EditorController(
        capture_snapshot(repo.path / "sub"),
        document.settings,
        loaded_document=document,
        document_path=path,
        document_snapshot=DocumentSnapshot(path, content),
        region_index=2,
    )
    assert editor.state.region_index == 2 and not editor.dirty
    with editor.edit():
        editor.set_identifier("renamed")
    assert (
        editor.dirty and parse_document(editor.region_text().encode()).id == "renamed"
    )
    editor.write("README.md")
    saved = path.read_bytes()
    assert extract_region(saved, region_index=1) == extract_region(
        content, region_index=1
    )
    assert parse_document(saved, region_index=2).id == "renamed"
    assert editor.state.region_index == 2
    editor.set_identifier(None)
    prepared = prepare_write(
        editor.document(), path, expected=editor.state.document_snapshot, region_index=2
    )
    path.write_bytes(saved + b"External\n")
    with pytest.raises(MarkerError, match="changed"):
        publish_write(prepared)
    assert path.read_bytes() == saved + b"External\n"


def test_writing_another_document_adopts_its_region_before_repeat_save(repo) -> None:
    repo.write("sub/leaf")
    tree = Node(".", "", "dir", (Node("leaf", "leaf", "file"),))
    selected = replace(stamp("selected"), tree=tree)
    sibling = replace(selected, id="sibling")
    original = packed(sibling, selected)
    source = repo.write_bytes("source.md", original)
    destination = repo.write_bytes("destination.md", packed(selected, sibling))
    untouched = extract_region(destination.read_bytes(), region_index=2)
    repo.add(".")
    editor = EditorController(
        capture_snapshot(repo.path / "sub"),
        selected.settings,
        loaded_document=selected,
        document_path=source,
        document_snapshot=DocumentSnapshot(source, original),
        region_index=2,
    )

    editor.write(destination.name)
    assert editor.state.region_index == 1 and not editor.dirty
    with editor.edit():
        editor.state.session.set_annotation("", "changed")
    editor.write(destination.name)
    assert not editor.dirty
    with editor.edit():
        editor.set_identifier(None)
    editor.write(destination.name)
    saved = destination.read_bytes()
    assert parse_document(saved, region_index=1) == editor.document()
    assert editor.document().id is None and not editor.dirty
    assert extract_region(saved, region_index=2) == untouched
    assert source.read_bytes() == original


def test_identifier_candidate_retries_known_ids_without_mutating_captured_draft(
    repo, monkeypatch
) -> None:
    from treestamp import document_regions

    repo.write("sub/leaf")
    repo.add(".")
    document = replace(
        stamp("selected"), tree=Node(".", "", "dir", (Node("leaf", "leaf", "file"),))
    )
    unreadable = (
        render_region(stamp("unknown")).encode().replace(b'id = "unknown"', b"id = [")
    )
    content = packed(document, stamp("tree-aaaa"), stamp(None)) + unreadable
    path = repo.write_bytes("README.md", content)
    editor = EditorController(
        capture_snapshot(repo.path / "sub"),
        document.settings,
        loaded_document=document,
        document_path=path,
        document_snapshot=DocumentSnapshot(path, content),
        region_index=1,
    )
    random = Mock(side_effect=[0, 1])
    monkeypatch.setattr(document_regions.secrets, "randbits", random)

    assert editor.identifier_candidate() == "tree-aaab"
    assert random.call_count == 2
    assert editor.document() == document and not editor.dirty
    assert path.read_bytes() == content
    with pytest.raises(MarkerError, match="cannot prove"):
        editor.set_identifier("tree-aaab")
