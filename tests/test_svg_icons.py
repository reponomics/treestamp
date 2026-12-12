"""Optional local SVG symbols preserve data and stay within artifact bounds."""

from dataclasses import replace
from xml.etree import ElementTree as ET

import pytest

from treestamp.document import Document
from treestamp.errors import MarkerError
from treestamp.model import TEXT_STYLES, Node, Settings
from treestamp.svg import SvgAppearance, parse_svg, render_svg, render_svg_variants
from treestamp.svg_icons import ICON_CELL, ICON_SIZE, IconRun, icon_for, render_icons
from treestamp.svg_layout import CELL, INDENT, MAX_WIDTH, PADDING, continuous_layout
from treestamp.svg_metadata import MAX_SVG_BYTES, SVG_NAMESPACE

NS = {"svg": SVG_NAMESPACE}


@pytest.mark.parametrize(
    "name,expected",
    [
        ("README.md", "readme"),
        ("readme.py", "readme"),
        ("LICENSE", "license"),
        ("Licence.txt", "license"),
        ("COPYING", "license"),
        ("CHANGELOG.md", "changelog"),
        ("changes", "changelog"),
        ("HISTORY", "changelog"),
        ("Makefile", "makefile"),
        ("GNUmakefile", "makefile"),
        ("PRIVACY.md", "privacy"),
        ("Dockerfile", "config"),
        ("app.py", "python"),
        ("app.JSX", "javascript"),
        ("app.tsx", "typescript"),
        ("source.rs", "code"),
        ("start.sh", "shell"),
        ("pyproject.toml", "config"),
        (".gitignore", "config"),
        ("data.json", "data"),
        ("image.svg", "image"),
        ("notes.rst", "text"),
        ("unknown.ext", "file"),
        ("extensionless", "file"),
        ("bad\udcff.py", "python"),
    ],
)
def test_filename_classifier_precedence_and_fallback(name: str, expected: str) -> None:
    assert icon_for(Node(name, name, "file")) == expected
    drawing = render_icons((IconRun(0, 0, expected),))
    root = ET.fromstring(f'<svg xmlns="{SVG_NAMESPACE}">{drawing}</svg>')
    assert len(root.findall(".//svg:symbol", NS)) == 1
    assert not root.findall(".//svg:g[@stroke]", NS)


@pytest.mark.parametrize(
    "kind,expected", [("dir", "folder"), ("symlink", "symlink"), ("gitlink", "gitlink")]
)
def test_entry_kind_outranks_filename(kind: str, expected: str) -> None:
    assert icon_for(Node("README.py", "README.py", kind)) == expected


@pytest.mark.parametrize("token", ["py", "js", "ts", "json", "toml", "svg", "sh", "md"])
def test_extension_tokens_require_an_actual_dot_separator(token: str) -> None:
    assert icon_for(Node(token, token, "file")) == "file"
    filename = f"entry.{token}"
    assert icon_for(Node(filename, filename, "file")) != "file"


def example(style: str, aligned: bool) -> Document:
    return Document(
        Node(
            ".",
            "",
            "dir",
            (
                Node(
                    "src",
                    "src",
                    "dir",
                    (Node("main.py", "src/main.py", "file", annotation="source note"),),
                ),
                Node("README.md", "README.md", "file", annotation="readme note"),
                Node("alias", "alias", "symlink", target="src"),
                Node("module", "module", "gitlink"),
            ),
            annotation="root note",
        ),
        Settings(style=style, align_annotations=aligned, attribution=True),
    )


@pytest.mark.parametrize("style", TEXT_STYLES)
@pytest.mark.parametrize("aligned", [False, True])
def test_enabled_variants_are_standalone_and_preserve_document(
    style: str, aligned: bool
) -> None:
    document = example(style, aligned)
    for theme, source in render_svg_variants(document, icons=True).items():
        appearance = SvgAppearance(theme=theme, icons=True)
        assert source == render_svg(document, appearance)
        artifact = parse_svg(source.encode())
        assert artifact.document == document
        assert artifact.appearance == appearance
        root = ET.fromstring(source)
        definitions = {node.attrib["id"] for node in root.findall(".//svg:symbol", NS)}
        uses = root.findall(".//svg:use", NS)
        assert len(uses) == len(document.tree.walk()) + 1
        assert all(use.attrib["href"][1:] in definitions for use in uses)
        assert all(use.attrib["href"].startswith("#ts-icon-") for use in uses)
        assert len(source.encode()) <= MAX_SVG_BYTES
        for group in root.findall(".//svg:g", NS):
            if "stroke" in group.attrib:
                assert group.findall("svg:line", NS)  # Adaptive selector owns branches.


@pytest.mark.parametrize("aligned", [False, True])
def test_icon_cell_shifts_tree_text_and_notes_but_not_footer_or_branches(
    aligned: bool,
) -> None:
    document = example("unicode", aligned)
    plain = continuous_layout(document)
    decorated = continuous_layout(document, icons=True)
    assert plain.icons == ()
    assert plain.branches == decorated.branches
    assert plain.height == decorated.height
    assert len(decorated.icons) == len(document.tree.walk()) + 1
    assert decorated.labels[-1] == plain.labels[-1]  # Attribution owns its layout.
    for original, shifted in zip(plain.labels[:-1], decorated.labels[:-1], strict=True):
        assert shifted == replace(original, x=original.x + ICON_CELL)
    heads = [label for label in decorated.labels if label.role != "note"]
    for head, icon in zip(heads, decorated.icons, strict=True):
        assert icon.x + ICON_SIZE < head.x
        assert icon.y < head.y < icon.y + ICON_SIZE
    if aligned:
        assert (
            len({label.x for label in decorated.labels[:-1] if label.role == "note"})
            == 1
        )


def test_many_rows_share_definitions_and_roundtrip_through_bounded_reader() -> None:
    row_count = 1000
    children = tuple(
        Node(f"file{i}.py", f"file{i}.py", "file") for i in range(row_count)
    )
    document = Document(Node(".", "", "dir", children))
    source = render_svg(document, SvgAppearance(icons=True))
    root = ET.fromstring(source)
    assert len(root.findall(".//svg:symbol", NS)) == 2  # Folder and Python.
    assert len(root.findall(".//svg:use", NS)) == row_count + 1
    assert len(source.encode()) < MAX_SVG_BYTES
    assert parse_svg(source.encode()).document == document


def test_icon_cell_participates_in_dimension_limit() -> None:
    name = "x" * ((MAX_WIDTH - 2 * PADDING - INDENT) // CELL)
    document = Document(Node(".", "", "dir", (Node(name, name, "file"),)))
    assert continuous_layout(document).width <= MAX_WIDTH
    with pytest.raises(MarkerError, match="dimensions"):
        continuous_layout(document, icons=True)


def test_malicious_filename_cannot_supply_icon_markup_or_resource_urls() -> None:
    name = '"><image onload="payload" href="https:evil">.py'
    document = Document(Node(".", "", "dir", (Node(name, name, "file"),)))
    source = render_svg(document, SvgAppearance(icons=True))
    root = ET.fromstring(source)
    assert not root.findall(".//svg:image", NS)
    assert not root.findall(".//svg:script", NS)
    assert all(
        not key.lower().startswith("on") for node in root.iter() for key in node.attrib
    )
    assert parse_svg(source.encode()).document == document
    with pytest.raises(MarkerError, match="category"):
        render_icons((IconRun(0, 0, 'evil" onload="payload'),))
