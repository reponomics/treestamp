"""Aligned annotation padding preserves authored tree identities and notes."""

from dataclasses import replace

import pytest

from treestamp.codec import (
    parse_tree,
    render_tree_with_paths,
    special_paths,
    text_width,
)
from treestamp.document import Document, parse_document, prepare_content, render_region
from treestamp.errors import MarkerError
from treestamp.model import ANNOTATION_DELIMITER, Node, Settings
from treestamp.session import SessionState, TreeSession
from treestamp.svg import parse_svg, render_svg


@pytest.mark.parametrize("style", ["unicode", "ascii"])
def test_alignment_uses_widest_visible_head_and_preserves_every_note(
    style: str,
) -> None:
    notes = ("root note  ", " # inner delimiter  # text", "   ", "symlink note")
    tree = Node(
        ".",
        "",
        "dir",
        children=(
            Node("界", "界", "file", annotation=notes[1]),
            Node("e\u0301", "e\u0301", "dir", files=12, annotation=notes[2]),
            Node("link", "link", "symlink", target="target\t ", annotation=notes[3]),
            Node("long unannotated name" * 3, "long unannotated name" * 3, "file"),
        ),
        annotation=notes[0],
    )
    settings = Settings(style=style, align_annotations=True)
    printed, registered = render_tree_with_paths(tree, settings)
    rows = printed.splitlines()
    heads = [row.partition(ANNOTATION_DELIMITER)[0] for row in rows[:-1]]
    assert {text_width(head) for head in heads} == {text_width(rows[-1])}
    assert [row.partition(ANNOTATION_DELIMITER)[2] for row in rows[:-1]] == list(notes)
    assert not rows[-1].endswith(" ")
    assert (
        parse_tree(printed, style, special_paths=registered, align_annotations=True)
        == tree
    )
    document = Document(tree, settings)
    assert parse_document(render_region(document).encode()) == document


@pytest.mark.parametrize("kind", ["file", "dir", "symlink", "gitlink"])
@pytest.mark.parametrize("name", ["a  # b", "a -> b", "a [gitlink]", "a  # b "])
def test_registered_names_are_consumed_before_alignment_padding(
    kind: str, name: str
) -> None:
    child = Node(
        name,
        name,
        kind,
        target="target " if kind == "symlink" else None,
        annotation="note  # nested delimiter ",
        files=2 if kind == "dir" else None,
    )
    wide = "w" * 80
    document = Document(
        Node(".", "", "dir", (child, Node(wide, wide, "file"))),
        Settings(align_annotations=True),
    )
    assert parse_document(render_region(document).encode()) == document


def test_padding_is_not_inferred_for_legacy_documents_or_removed_without_delimiter() -> (
    None
):
    tree = parse_tree("./\n└── filename   \n", align_annotations=True)
    assert tree.children[0].name == "filename   "
    legacy = parse_tree("./\n└── filename    # note\n")
    assert legacy.children[0].name == "filename  "
    aligned = parse_tree("./\n└── filename    # note\n", align_annotations=True)
    assert aligned.children[0].name == "filename"
    with pytest.raises(MarkerError, match="root"):
        parse_tree("./    # root note\n")


@pytest.mark.parametrize("notes", [False, True])
def test_alignment_persists_for_root_only_documents_and_svg(notes: bool) -> None:
    document = Document(
        Node(".", "", "dir", annotation="note " if notes else ""),
        Settings(align_annotations=True),
    )
    assert parse_document(render_region(document).encode()) == document
    assert parse_svg(render_svg(document).encode()).document == document


@pytest.mark.parametrize("eol", [b"\n", b"\r\n"])
def test_equivalent_alignment_config_preserves_comments_and_surrounding_bytes(
    eol: bytes,
) -> None:
    document = Document(Node(".", "", "dir"), Settings(align_annotations=True))
    region = (
        render_region(document)
        .encode()
        .replace(
            b"align_annotations = true", b"align_annotations=true # authored setting"
        )
        .replace(b"\n", eol)
    )
    original = b"before\x80" + eol + region + b"after\x81" + eol
    assert prepare_content(document, ".", original) == original


@pytest.mark.parametrize("invalid", [1, 0, "true", None, []])
def test_alignment_setting_requires_a_boolean(invalid: object) -> None:
    with pytest.raises(MarkerError, match="align_annotations"):
        Settings(align_annotations=invalid)  # type: ignore[arg-type]


def test_old_session_states_default_to_inline_and_new_state_preserves_alignment() -> (
    None
):
    session = TreeSession(Node(".", "", "dir"), Settings(align_annotations=True))
    state = session.state().to_dict()
    assert SessionState.from_dict(state) == session.state()
    state["settings"].pop("align_annotations")  # type: ignore[union-attr]
    assert SessionState.from_dict(state).settings == replace(
        session.settings, align_annotations=False
    )


@pytest.mark.parametrize(
    "text,expected", [("e\u0301", 1), ("界", 2), ("Ａ", 2), ("·", 1), ("x\ufe0f", 1)]
)
def test_text_columns_follow_documented_unicode_width_policy(
    text: str, expected: int
) -> None:
    assert text_width(text) == expected


@pytest.mark.parametrize("style", ["unicode", "ascii"])
@pytest.mark.parametrize("aligned", [False, True])
@pytest.mark.parametrize("annotation", ["", "note ", "   "])
@pytest.mark.parametrize("wider_sibling", [False, True])
@pytest.mark.parametrize(
    "name,kind,target",
    [
        ("literal ->", "file", None),
        ("link", "symlink", ""),
        ("name ->", "symlink", ""),
        ("name  # syntax", "symlink", ""),
        ("link", "symlink", "target ->"),
        ("link", "symlink", " ->"),
        ("link", "symlink", "target "),
    ],
)
def test_arrow_endings_preserve_names_empty_targets_and_target_whitespace(
    style: str,
    aligned: bool,
    annotation: str,
    wider_sibling: bool,
    name: str,
    kind: str,
    target: str | None,
) -> None:
    child = Node(name, name, kind, target=target, annotation=annotation)
    children = (child,)
    if wider_sibling:
        wide = "w" * 60
        children += (Node(wide, wide, "file"),)
    tree = Node(".", "", "dir", children)
    settings = Settings(style=style, align_annotations=aligned)
    if not aligned and kind == "symlink" and name.endswith(" ->"):
        # Legacy rows already confuse this name with their first arrow; keep
        # disabled-mode behavior while testing the aligned registration fix.
        with pytest.raises(MarkerError, match="cannot represent"):
            render_tree_with_paths(tree, settings)
        return
    text, registered = render_tree_with_paths(tree, settings)
    assert registered == special_paths(tree, align_annotations=aligned)
    if name.endswith(" ->"):
        assert bool(registered) is aligned
    assert (
        parse_tree(text, style, special_paths=registered, align_annotations=aligned)
        == tree
    )
    document = Document(tree, settings)
    assert parse_document(render_region(document).encode()) == document


def test_arrow_ending_registrations_require_alignment_setting() -> None:
    with pytest.raises(MarkerError, match="reserved"):
        parse_tree("./\n└── literal ->\n", special_paths={1: "literal ->"})
    tree = parse_tree(
        "./\n└── literal ->\n", special_paths={1: "literal ->"}, align_annotations=True
    )
    assert tree.children[0].name == "literal ->"
