"""The plus-branch style shares tree semantics and has consistent continuation rows."""

from itertools import permutations

import pytest

from treestamp.codec import detect_style, parse_tree, render_tree
from treestamp.errors import MarkerError
from treestamp.model import TEXT_BRANCHES, TEXT_STYLES, Node, Settings


def test_plus_branches_keep_continuations_under_nonfinal_parents_only() -> None:
    tree = Node(
        ".",
        "",
        "dir",
        (
            Node(
                "first",
                "first",
                "dir",
                (
                    Node(
                        "nested",
                        "first/nested",
                        "dir",
                        (Node("leaf", "first/nested/leaf", "file"),),
                    ),
                    Node("sibling", "first/sibling", "file"),
                ),
            ),
            Node("last", "last", "dir", (Node("leaf", "last/leaf", "file"),)),
        ),
    )
    text = render_tree(tree, Settings(style="ascii-plus"))
    assert text.splitlines() == [
        "./",
        "+-- first/",
        "|   +-- nested/",
        "|   |   +-- leaf",
        "|   +-- sibling",
        "+-- last/",
        "    +-- leaf",
    ]
    assert detect_style(text) == "ascii-plus"
    assert parse_tree(text) == tree


@pytest.mark.parametrize("first,second", permutations(TEXT_STYLES, 2))
def test_mixed_branch_styles_are_rejected(first: str, second: str) -> None:
    first_connector = TEXT_BRANCHES[first][0]
    second_connector = TEXT_BRANCHES[second][1]
    text = f"./\n{first_connector}first\n{second_connector}second\n"
    with pytest.raises(MarkerError, match=f"invalid {first}"):
        parse_tree(text)


@pytest.mark.parametrize(
    "name", ["+-- literal", "|-- literal", "`-- literal", "|   +-- literal"]
)
def test_connector_like_names_remain_literal_after_plus_connector(name: str) -> None:
    tree = Node(".", "", "dir", (Node(name, name, "file"),))
    text = render_tree(tree, Settings(style="ascii-plus"))
    assert parse_tree(text) == tree


def test_ascii_connectors_remain_distinct_from_plus_style() -> None:
    tree = Node(
        ".",
        "",
        "dir",
        (
            Node("first", "first", "file"),
            Node("last", "last", "file"),
        ),
    )
    assert render_tree(tree, Settings(style="ascii")) == "./\n|-- first\n`-- last\n"
