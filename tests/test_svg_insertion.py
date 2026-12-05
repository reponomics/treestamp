"""SVG image insertion preserves the captured tree and leaves Git staging alone."""

from __future__ import annotations

import asyncio

import pytest
from textual.widgets import Button, Input, Static, TextArea

from treestamp.artifacts import parse_artifact
from treestamp.document import DocumentSnapshot, PreparedWrite
from treestamp.editor import EditorController
from treestamp.errors import MarkerError
from treestamp.svg_insertion import SvgInsertion
from treestamp.tui import TreestampApp
from treestamp.tui_export import SvgExportScreen
from treestamp.tui_insert import InsertDocumentScreen, InsertLineScreen

from .conftest import Repo
from .test_editor import make_editor
from .test_editor_svg import load_svg
from .tui_support import press, rendered_text


@pytest.fixture
def editor(repo: Repo) -> EditorController:
    return make_editor(repo)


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
    previous = editor.insertion_destination(document)
    operation = SvgInsertion(editor, svg)
    assert operation.image_link(previous) == f"![Project structure]({link})"
    assert not (repo.path / svg).exists()
    operation.insert(previous, 2)
    assert repo.read(document) == f"# Intro\n\n![Project structure]({link})\nBody\n"
    assert parse_artifact(repo.read_bytes(svg)).document == editor.document()


def test_save_adopts_svg_without_refreshing_tree_or_staging(
    repo: Repo, editor: EditorController
) -> None:
    repo.write("README.md", "# Project\n")
    repo.add("README.md")
    before_index = (repo.path / ".git/index").read_bytes()
    snapshot = editor.state.snapshot
    editor.state.session.set_annotation("readme", "My note")
    draft = editor.state.session.state()
    operation = SvgInsertion(editor, "tree.svg")
    operation.insert(editor.insertion_destination("README.md"), 1)
    assert editor.state.snapshot is snapshot
    assert editor.state.session.state() == draft
    assert (repo.path / ".git/index").read_bytes() == before_index
    assert "tree.svg" not in {node.path for node in snapshot.tree.walk()}
    assert editor.state.source_format == "svg"
    assert editor.state.document_path == repo.path / "tree.svg"
    assert not editor.dirty
    markdown = repo.read_bytes("README.md")
    editor.state.session.set_annotation("readme", "Updated note")
    editor.write("tree.svg")
    assert repo.read_bytes("README.md") == markdown
    assert b"Updated note" in repo.read_bytes("tree.svg")
    assert not editor.dirty
    assert (repo.path / ".git/index").read_bytes() == before_index


def test_loaded_svg_appearance_is_retained(repo: Repo) -> None:
    editor = load_svg(repo)
    source = repo.read_bytes("tree.svg")
    repo.write("README.md", "# Project\n")
    SvgInsertion(editor, "copy.svg").insert(
        editor.insertion_destination("README.md"), 1
    )
    assert repo.read_bytes("tree.svg") == source
    assert (
        parse_artifact(repo.read_bytes("copy.svg")).appearance
        == editor.state.svg_appearance
    )
    assert editor.state.document_path == repo.path / "copy.svg"
    assert not editor.dirty


def test_link_insertion_preserves_bom_crlf_and_mode(
    repo: Repo, editor: EditorController
) -> None:
    repo.write_bytes("README.md", b"\xef\xbb\xbf# Project\r\nEnd")
    path = repo.path / "README.md"
    path.chmod(0o640)
    SvgInsertion(editor, "tree.svg").insert(
        editor.insertion_destination("README.md"), 1
    )
    assert (
        path.read_bytes()
        == b"\xef\xbb\xbf# Project\r\n![Project structure](tree.svg)\r\nEnd"
    )
    assert path.stat().st_mode & 0o777 == 0o640


def test_new_path_required(repo: Repo, editor: EditorController) -> None:
    repo.write("tree.svg", "existing")
    with pytest.raises(MarkerError, match="already exists"):
        SvgInsertion(editor, "tree.svg")
    assert repo.read("tree.svg") == "existing"
    assert editor.state.document_path is None


def test_svg_created_during_selection_is_not_overwritten(
    repo: Repo, editor: EditorController
) -> None:
    repo.write("README.md", "Original\n")
    previous = editor.insertion_destination("README.md")
    operation = SvgInsertion(editor, "tree.svg")
    repo.write("tree.svg", "external")
    with pytest.raises(MarkerError, match="already exists"):
        operation.insert(previous, 0)
    assert repo.read("tree.svg") == "external"
    assert repo.read_bytes("README.md") == previous.content
    assert editor.state.document_path is None


def test_document_conflict_does_not_create_svg(
    repo: Repo, editor: EditorController
) -> None:
    repo.write("README.md", "Original\n")
    operation = SvgInsertion(editor, "tree.svg")
    previous = editor.insertion_destination("README.md")
    repo.write("README.md", "External change\n")
    with pytest.raises(MarkerError, match="changed"):
        operation.insert(previous, 0)
    assert not (repo.path / "tree.svg").exists()
    assert editor.state.document_path is None
    assert repo.read("README.md") == "External change\n"


def test_partial_save_can_retry_link_without_rewriting_svg(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import svg_insertion

    repo.write("README.md", "Original\n")
    operation = SvgInsertion(editor, "tree.svg")
    previous = editor.insertion_destination("README.md")
    publish = svg_insertion.publish_write

    def fail_link(prepared: PreparedWrite) -> DocumentSnapshot:
        if prepared.path.name == "README.md":
            raise OSError("document is read-only")
        return publish(prepared)

    monkeypatch.setattr(svg_insertion, "publish_write", fail_link)
    with pytest.raises(MarkerError, match="SVG was saved.*image link not inserted"):
        operation.insert(previous, 1)
    assert operation.saved is not None
    assert editor.state.document_path == repo.path / "tree.svg"
    assert not editor.dirty
    assert repo.read_bytes("README.md") == previous.content
    svg_stat = (repo.path / "tree.svg").stat()
    monkeypatch.setattr(svg_insertion, "publish_write", publish)
    operation.insert(previous, 1)
    assert (repo.path / "tree.svg").stat().st_mtime_ns == svg_stat.st_mtime_ns
    assert repo.read("README.md").count("![Project structure]") == 1


def test_document_change_between_writes_is_reported_as_partial_success(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import svg_insertion

    repo.write("README.md", "Original\n")
    operation = SvgInsertion(editor, "tree.svg")
    previous = editor.insertion_destination("README.md")
    publish = svg_insertion.publish_write

    def change_document(prepared: PreparedWrite) -> DocumentSnapshot:
        result = publish(prepared)
        if prepared.path.name == "tree.svg":
            repo.write("README.md", "External change\n")
        return result

    monkeypatch.setattr(svg_insertion, "publish_write", change_document)
    with pytest.raises(MarkerError, match="SVG was saved.*changed"):
        operation.insert(previous, 0)
    assert repo.read("README.md") == "External change\n"
    assert operation.saved is not None
    assert operation.cancelled_message() is not None
    # A retry must not silently overwrite or link an SVG modified externally.
    repo.write("tree.svg", "changed SVG")
    with pytest.raises(MarkerError, match="changed"):
        operation.insert(editor.insertion_destination("README.md"), 0)
    assert repo.read("tree.svg") == "changed SVG"
    assert repo.read("README.md") == "External change\n"


@pytest.mark.parametrize("size", [(80, 24), (60, 16)])
def test_tui_save_and_insert_then_continue_editing(
    repo: Repo, editor: EditorController, size: tuple[int, int]
) -> None:
    repo.write("docs/overview.md", "# Overview\n\nBody\n")
    (repo.path / "assets").mkdir()
    snapshot = editor.state.snapshot
    index = (repo.path / ".git/index").read_bytes()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=size) as pilot:
            await press(pilot, "e")
            app.screen.query_one(Input).value = "assets/tree.svg"
            for button in app.screen.query(Button):
                assert button.region.intersection(app.screen.region) == button.region
            assert await pilot.click("#svg-export-insert")
            await pilot.pause()
            assert isinstance(app.screen, InsertDocumentScreen)
            field = app.screen.query_one(Input)
            field.value = "docs/overview.md"
            field.focus()
            await press(pilot, "enter", "down", "down")
            assert isinstance(app.screen, InsertLineScreen)
            assert app.screen.query_one(TextArea).content_size.height >= 4
            assert "../assets/tree.svg" in rendered_text(
                app.screen.query_one("#insert-preview", Static)
            )
            assert not (repo.path / "assets/tree.svg").exists()
            await press(pilot, "enter")
            assert len(app.screen_stack) == 1
            assert app.tree_view.has_focus
            assert "SVG" in rendered_text(app.document_controls)
            assert "assets/tree.svg" in rendered_text(app.document_controls)
            assert "Nothing staged" in rendered_text(app.status_widget)
            assert not editor.dirty
            assert editor.state.snapshot is snapshot
            assert (repo.path / ".git/index").read_bytes() == index
            assert (
                repo.read("docs/overview.md")
                == "# Overview\n\n![Project structure](../assets/tree.svg)\nBody\n"
            )
            markdown = repo.read_bytes("docs/overview.md")
            await press(pilot, "t", "w")
            assert not editor.dirty
            assert parse_artifact(
                repo.read_bytes("assets/tree.svg")
            ).document.settings.attribution
            assert repo.read_bytes("docs/overview.md") == markdown
            assert len(app.screen_stack) == 1

    asyncio.run(journey())


def test_tui_cancellation_and_existing_path_leave_files_alone(
    repo: Repo, editor: EditorController
) -> None:
    repo.write("tree.svg", "Existing\n")
    repo.write("README.md", "Original\n")
    before = editor.state.session.state()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "e")
            app.screen.query_one(Input).value = "tree.svg"
            await pilot.click("#svg-export-insert")
            await pilot.pause()
            assert isinstance(app.screen, SvgExportScreen)
            assert "already exists" in rendered_text(
                app.screen.query_one("#svg-export-error", Static)
            )
            app.screen.query_one(Input).value = "new.svg"
            await pilot.pause(0.25)
            assert await pilot.click("#svg-export-insert")
            await pilot.pause()
            assert isinstance(app.screen, InsertDocumentScreen)
            field = app.screen.query_one(Input)
            field.value = "README.md"
            field.focus()
            await press(pilot, "enter", "escape", "escape")
            assert isinstance(app.screen, SvgExportScreen)
            await press(pilot, "escape")
            assert editor.state.document_path is None
            assert editor.state.session.state() == before
            assert not (repo.path / "new.svg").exists()
            assert repo.read("README.md") == "Original\n"
            assert repo.read("tree.svg") == "Existing\n"

    asyncio.run(journey())


def test_tui_partial_save_cancel_keeps_svg_as_write_target(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import svg_insertion

    repo.write("README.md", "Original\n")
    publish = svg_insertion.publish_write

    def fail_link(prepared: PreparedWrite) -> DocumentSnapshot:
        if prepared.path.name == "README.md":
            raise OSError("document write failed")
        return publish(prepared)

    monkeypatch.setattr(svg_insertion, "publish_write", fail_link)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await press(pilot, "e")
            app.screen.query_one(Input).value = "tree.svg"
            await pilot.click("#svg-export-insert")
            await pilot.pause()
            field = app.screen.query_one(Input)
            field.value = "README.md"
            field.focus()
            await press(pilot, "enter", "enter")
            assert isinstance(app.screen, InsertLineScreen)
            assert "SVG was saved" in rendered_text(
                app.screen.query_one("#insert-line-error", Static)
            )
            await press(pilot, "escape", "escape")
            assert len(app.screen_stack) == 1
            assert "Image link not inserted" in rendered_text(app.status_widget)
            assert "SVG" in rendered_text(app.document_controls)
            assert editor.state.document_path == repo.path / "tree.svg"
            assert not editor.dirty
            assert repo.read("README.md") == "Original\n"
            assert app.tree_view.has_focus

    asyncio.run(journey())
