"""Select independent treestamps without changing their siblings or write guards."""

from dataclasses import replace

import pytest

from treestamp.document import (
    Document,
    DocumentSnapshot,
    extract_region,
    parse_document,
    prepare_content,
    prepare_insertion,
    prepare_write,
    publish_write,
    render_region,
    validate_treestamp_id,
)
from treestamp.errors import MarkerError
from treestamp.model import Node, Settings


def named(
    identifier: str | None, *, root: str = ".", style: str = "unicode"
) -> Document:
    return Document(
        Node(
            ".",
            "",
            "dir",
            (Node("leaf", "leaf", "file", annotation="leaf note"),),
            annotation="root note",
        ),
        Settings(root=root, style=style, align_annotations=True),
        id=identifier,
    )


@pytest.mark.parametrize(
    "identifier", [None, "main", "A", "1._-", "_main", ".", "-main", "x" * 1000]
)
def test_single_region_roundtrip_and_optional_selection(identifier: str | None) -> None:
    document = named(identifier)
    region = render_region(document).encode()
    assert validate_treestamp_id(identifier) == identifier
    assert parse_document(region) == document
    assert parse_document(region, treestamp_id=identifier) == document
    assert extract_region(region, treestamp_id=identifier) == region


@pytest.mark.parametrize(
    "identifier",
    ["", "a/b", "a b", "é", "a\n", 0, True, [], {}],
)
def test_invalid_id_rejected_before_render_or_selection(identifier: object) -> None:
    with pytest.raises(MarkerError, match="id"):
        validate_treestamp_id(identifier)
    with pytest.raises(MarkerError, match="id"):
        parse_document(b"plain prose", treestamp_id=identifier)  # type: ignore[arg-type]


def test_selected_region_splice_preserves_siblings_and_mixed_surrounding_bytes() -> (
    None
):
    first, second = (
        named("first", root="src", style="ascii"),
        named("second", style="ascii-plus"),
    )
    a = render_region(first).encode().replace(b"\n", b"\r\n")
    b = (
        render_region(second)
        .encode()
        .replace(b'id = "second"', b'id="second" # retained')
    )
    before = b"intro\xff\n" + a + b"between\x80\r\n" + b + b"end\xfe"
    assert parse_document(before, treestamp_id="first") == first
    assert parse_document(before, treestamp_id="second") == second
    edited = replace(first, tree=replace(first.tree, annotation="edited"))
    after = prepare_content(edited, "src", before, treestamp_id="first")
    assert (
        after
        == b"intro\xff\n"
        + render_region(edited).encode().replace(b"\n", b"\r\n")
        + b"between\x80\r\n"
        + b
        + b"end\xfe"
    )
    assert extract_region(after, treestamp_id="second") == b
    assert parse_document(before) == first
    with pytest.raises(MarkerError, match="not found"):
        parse_document(before, treestamp_id="First")


def test_unqualified_write_cannot_retarget_through_the_output_id() -> None:
    first, sibling = named("first"), named("sibling")
    before = (render_region(first) + render_region(sibling)).encode()
    with pytest.raises(MarkerError, match="already used"):
        prepare_content(replace(first, id=sibling.id), ".", before)
    changed = replace(first, id="renamed")
    after = prepare_content(changed, ".", before)
    assert parse_document(after) == changed
    assert (
        extract_region(after, treestamp_id=sibling.id)
        == render_region(sibling).encode()
    )


@pytest.mark.parametrize("other", [named(None), named("main")])
def test_unqualified_load_uses_first_region_despite_anonymous_or_duplicate_sibling(
    other: Document,
) -> None:
    content = (render_region(named("main")) + render_region(other)).encode()
    assert parse_document(content) == named("main")
    if other.id == "main":
        with pytest.raises(MarkerError, match="not provably unique"):
            parse_document(content, treestamp_id="main")
    else:
        assert parse_document(content, treestamp_id="main") == named("main")


def test_sibling_tree_is_opaque_but_sibling_metadata_must_be_trustworthy() -> None:
    selected = render_region(named("chosen")).encode()
    sibling = render_region(named("opaque")).encode().replace(b"./", b"not a tree")
    assert parse_document(selected + sibling, treestamp_id="chosen") == named("chosen")
    assert (
        prepare_content(named("chosen"), ".", selected + sibling) == selected + sibling
    )
    for bad in (b"id = [", b'id = "invalid value"'):
        malformed = sibling.replace(b'id = "opaque"', bad)
        with pytest.raises(MarkerError, match="metadata|id"):
            parse_document(selected + malformed, treestamp_id="chosen")


def test_fenced_examples_are_ignored_and_marker_nesting_is_rejected() -> None:
    example = b"````markdown\n" + render_region(named("example")).encode() + b"````\n"
    real = render_region(named("real")).encode()
    assert parse_document(example + real) == named("real")
    assert extract_region(example + real) == real
    with pytest.raises(MarkerError, match="not found"):
        parse_document(example + real, treestamp_id="example")
    with pytest.raises(MarkerError, match="nested"):
        parse_document(real.replace(b"./", render_region(named("nested")).encode()))


def test_unqualified_single_repair_remains_opaque_but_explicit_selection_does_not() -> (
    None
):
    old = b"<!-- treestamp:start -->\n<!-- treestamp:config\nid = [\n-->\nold\n<!-- treestamp:end -->\n"
    fixed = prepare_content(named("fixed"), ".", old)
    assert parse_document(fixed) == named("fixed")
    with pytest.raises(MarkerError, match="not provably unique"):
        prepare_content(named("fixed"), ".", old, treestamp_id="fixed")
    with pytest.raises(MarkerError, match="not found"):
        parse_document(b"no regions", allow_absent=True, treestamp_id="fixed")


def test_selected_write_detects_changes_to_a_sibling(tmp_path) -> None:
    content = (render_region(named("a")) + render_region(named("b"))).encode()
    path = tmp_path / "document.md"
    path.write_bytes(content)
    prepared = prepare_write(
        named("a"), path, expected=DocumentSnapshot(path, content), treestamp_id="a"
    )
    changed = content + b"external sibling edit\n"
    path.write_bytes(changed)
    with pytest.raises(MarkerError, match="changed"):
        publish_write(prepared)
    assert path.read_bytes() == changed


@pytest.mark.parametrize(
    "prefix,suffix",
    [
        (b"```markdown\n", b"```\n"),
        (b"<!-- treestamp:start -->\n", b"<!-- treestamp:end -->\n"),
    ],
)
def test_insertion_inside_fence_or_region_is_rejected(
    tmp_path, prefix: bytes, suffix: bytes
) -> None:
    path = tmp_path / "document.md"
    before = prefix + b"content\n" + suffix
    path.write_bytes(before)
    with pytest.raises(MarkerError):
        prepare_insertion(
            named("inserted"), DocumentSnapshot(path, before), 1, repository=tmp_path
        )
    assert path.read_bytes() == before


@pytest.mark.parametrize("identifier", [None, "old", "new"])
def test_insertion_checks_collection_ids_before_publication(
    repo, identifier: str | None
) -> None:
    path = repo.path / "document.md"
    before = render_region(named("old")).encode()
    path.write_bytes(before)
    previous = DocumentSnapshot(path, before)
    if identifier == "old":
        with pytest.raises(MarkerError, match="already used"):
            prepare_insertion(
                named(identifier),
                previous,
                len(before.splitlines()),
                repository=repo.path,
            )
        assert path.read_bytes() == before
    else:
        prepared = prepare_insertion(
            named(identifier), previous, len(before.splitlines()), repository=repo.path
        )
        publish_write(prepared)
        assert extract_region(path.read_bytes(), treestamp_id="old") == before
        assert parse_document(path.read_bytes(), region_index=2) == named(identifier)


@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"])
@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85"])
@pytest.mark.parametrize("line", [1, 2])
def test_insertion_position_uses_decoded_unicode_lines(
    tmp_path, bom: bytes, separator: str, line: int
) -> None:
    path = tmp_path / "document.md"
    head = f"First{separator}".encode()
    middle, tail = b"Second\n", b"Third\n"
    original = bom + head + middle + tail
    path.write_bytes(original)
    document = named("inserted")
    prepared = prepare_insertion(
        document, DocumentSnapshot(path, original), line, repository=tmp_path
    )
    region = render_region(document).encode()
    expected = (
        bom
        + head
        + (b"\n" + region + middle + tail if line == 1 else middle + region + tail)
    )
    assert prepared.content == expected
    assert parse_document(prepared.content, treestamp_id=document.id) == document
