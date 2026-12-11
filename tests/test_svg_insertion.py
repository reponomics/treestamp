"""Saved SVG image references preserve documents, files, and editor state."""

from __future__ import annotations

import pytest

from treestamp.document import publish_write
from treestamp.editor import EditorController
from treestamp.errors import MarkerError
from treestamp.svg_insertion import SvgInsertion

from .conftest import Repo
from .test_editor import make_editor


@pytest.fixture
def editor(repo: Repo) -> EditorController:
    return make_editor(repo)


def save_operation(editor: EditorController, path: str = "tree.svg") -> SvgInsertion:
    return SvgInsertion(editor, publish_write(editor.prepare_svg_export(path)))


@pytest.mark.parametrize(
    ("svg", "document", "link"),
    [
        ("tree.svg", "README.md", "tree.svg"),
        ("assets/tree.svg", "docs/overview.md", "../assets/tree.svg"),
        ("docs/tree.svg", "docs/overview.md", "tree.svg"),
        ("assets/tree (new)#%.svg", "README.md", "assets/tree%20%28new%29%23%25.svg"),
        ("assets/café.svg", "docs/overview.md", "../assets/caf%C3%A9.svg"),
    ],
)
def test_image_link_is_document_relative_and_url_encoded(
    repo: Repo, editor: EditorController, svg: str, document: str, link: str
) -> None:
    (repo.path / svg).parent.mkdir(parents=True, exist_ok=True)
    repo.write(document, "# Intro\n\nBody\n")
    operation = save_operation(editor, svg)
    previous = editor.insertion_destination(document)
    reference = f'<picture><img src="{link}" alt="Project structure" /></picture>'
    assert operation.image_link(previous) == reference
    before = (repo.path / svg).stat().st_mtime_ns
    operation.insert(previous, 2)
    assert repo.read(document) == f"# Intro\n\n{reference}\nBody\n"
    assert (repo.path / svg).stat().st_mtime_ns == before


def test_alt_text_escaping_and_each_syntax(
    repo: Repo, editor: EditorController
) -> None:
    repo.write("README.md", "# Project\n")
    document = editor.insertion_destination("README.md")
    operation = save_operation(editor)
    operation.alt_text = 'A [tree] & "quote" <tag> \\ end\nline'
    assert (
        operation.image_link(document, "markdown")
        == r'![A \[tree\] \& "quote" \<tag\> \\ end line](tree.svg)'
    )
    image = '<img src="tree.svg" alt="A [tree] &amp; &quot;quote&quot; &lt;tag&gt; \\ end line" />'
    assert operation.image_link(document, "html") == image
    assert operation.image_link(document) == f"<picture>{image}</picture>"
    operation.alt_text = ""
    assert operation.image_link(document, "markdown") == "![](tree.svg)"


def test_insertion_preserves_bom_crlf_mode_index_and_snapshot(
    repo: Repo, editor: EditorController
) -> None:
    repo.write_bytes("README.md", b"\xef\xbb\xbf# Project\r\nEnd")
    repo.add("README.md")
    path = repo.path / "README.md"
    path.chmod(0o640)
    original_mode = path.stat().st_mode & 0o777
    index = (repo.path / ".git/index").read_bytes()
    snapshot = editor.state.snapshot
    operation = save_operation(editor)
    operation.syntax = "markdown"
    operation.insert(editor.insertion_destination("README.md"), 1)
    assert (
        path.read_bytes()
        == b"\xef\xbb\xbf# Project\r\n![Project structure](tree.svg)\r\nEnd"
    )
    assert path.stat().st_mode & 0o777 == original_mode
    assert (repo.path / ".git/index").read_bytes() == index
    assert editor.state.snapshot is snapshot


@pytest.mark.parametrize("target", ["README.md", "tree.svg"])
@pytest.mark.parametrize("change", ["delete", "edit"])
def test_changed_or_missing_files_do_not_get_recreated_or_overwritten(
    repo: Repo, editor: EditorController, target: str, change: str
) -> None:
    repo.write("README.md", "Original\n")
    operation = save_operation(editor)
    previous = editor.insertion_destination("README.md")
    path = repo.path / target
    if change == "delete":
        path.unlink()
    else:
        path.write_text("External change\n", encoding="utf-8")
    with pytest.raises((MarkerError, OSError)):
        operation.insert(previous, 0)
    if change == "delete":
        assert not path.exists()
    else:
        assert path.read_text(encoding="utf-8") == "External change\n"


def test_failed_insertion_can_retry_without_rewriting_svg(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import svg_insertion

    repo.write("README.md", "Original\n")
    operation = save_operation(editor)
    previous = editor.insertion_destination("README.md")
    before = (repo.path / "tree.svg").stat().st_mtime_ns
    publish = svg_insertion.publish_write

    def fail(*args: object) -> None:
        raise OSError("document is read-only")

    monkeypatch.setattr(svg_insertion, "publish_write", fail)
    with pytest.raises(OSError, match="read-only"):
        operation.insert(previous, 1)
    assert repo.read_bytes("README.md") == previous.content
    assert "Saved SVG" in operation.cancelled_message()
    monkeypatch.setattr(svg_insertion, "publish_write", publish)
    operation.insert(previous, 1)
    assert (repo.path / "tree.svg").stat().st_mtime_ns == before
    assert repo.read("README.md").count("<picture>") == 1
