"""SVG export navigation and document insertion preserve completed work."""

from __future__ import annotations

import asyncio

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Button, DirectoryTree, Input, RadioButton, Static, TextArea

from treestamp.artifacts import parse_artifact
from treestamp.editor import EditorController
from treestamp.tui import TreestampApp
from treestamp.tui_export import SvgExportScreen
from treestamp.tui_export_steps import AddImageScreen, StageSvgScreen, SvgDirectoryTree
from treestamp.tui_insert import InsertDocumentScreen, InsertLineScreen
from treestamp.tui_svg_link import SvgLinkScreen

from .conftest import Repo
from .test_editor import make_editor
from .tui_support import open_export, press, rendered_text, select_document


@pytest.fixture
def editor(repo: Repo) -> EditorController:
    return make_editor(repo)


@pytest.mark.parametrize("size", [(80, 24), (60, 16)])
def test_tui_save_then_picture_insert_and_continue_editing(
    repo: Repo, editor: EditorController, size: tuple[int, int]
) -> None:
    repo.write("docs/overview.md", "# Overview\n\nBody\n")
    (repo.path / "assets").mkdir()
    snapshot = editor.state.snapshot
    index = (repo.path / ".git/index").read_bytes()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=size) as pilot:
            await open_export(pilot)
            tree = app.screen.query_one(SvgDirectoryTree)
            await pilot.pause()
            folder = next(
                n for n in tree.root.children if n.data and n.data.path.name == "assets"
            )
            tree.select_node(folder)
            tree.focus()
            await press(pilot, "enter")
            app.screen.query_one(Input).value = "assets/tree.svg"
            await pilot.pause()
            assert str(repo.path / "assets/tree.svg") in rendered_text(
                app.screen.query_one("#svg-export-destination", Static)
            )
            for button in app.screen.query("#svg-export-actions Button"):
                assert button.region.intersection(app.screen.region) == button.region
            assert await pilot.click("#svg-export-save")
            await pilot.pause()
            assert isinstance(app.screen, StageSvgScreen)
            await press(pilot, "n")
            assert isinstance(app.screen, AddImageScreen)
            assert (repo.path / "assets/tree.svg").exists()
            assert not editor.dirty
            assert await pilot.click("#svg-add-yes")
            await pilot.pause()
            assert isinstance(app.screen, InsertDocumentScreen)
            assert app.screen.query_one("#insert-document-path", Input).value == ""
            await select_document(pilot, "docs/overview.md")
            assert isinstance(app.screen, SvgLinkScreen)
            assert app.screen.query_one("#syntax-picture", RadioButton).value
            app.screen.query_one(Input).value = 'A "tree"'
            await pilot.pause()
            assert "&quot;tree&quot;" in rendered_text(
                app.screen.query_one("#svg-link-preview", Static)
            )
            assert "../assets/tree.svg" in rendered_text(
                app.screen.query_one("#svg-link-preview", Static)
            )
            assert await pilot.click("#svg-link-next")
            await pilot.pause()
            assert isinstance(app.screen, InsertLineScreen)
            assert app.screen.query_one(TextArea).content_size.height >= 4
            await press(pilot, "down", "down", "enter")
            assert len(app.screen_stack) == 1
            assert app.tree_view.has_focus
            assert "assets/tree.svg" in rendered_text(app.document_controls)
            assert editor.state.snapshot is snapshot
            assert (repo.path / ".git/index").read_bytes() == index
            assert (
                repo.read("docs/overview.md")
                == '# Overview\n\n<picture><img src="../assets/tree.svg" alt="A &quot;tree&quot;" /></picture>\nBody\n'
            )
            markdown = repo.read_bytes("docs/overview.md")
            await press(pilot, "t", "w")
            assert not editor.dirty
            assert parse_artifact(
                repo.read_bytes("assets/tree.svg")
            ).document.settings.attribution
            assert repo.read_bytes("docs/overview.md") == markdown

    asyncio.run(journey())


@pytest.mark.parametrize("step", ["question", "document", "syntax", "line"])
def test_cancel_after_save_keeps_svg_and_reports_success(
    repo: Repo, editor: EditorController, step: str
) -> None:
    repo.write("README.md", "Original\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            app.screen.query_one(Input).value = "treestamp2.svg"
            await press(pilot, "enter")
            assert isinstance(app.screen, StageSvgScreen)
            await press(pilot, "n")
            assert isinstance(app.screen, AddImageScreen)
            if step != "question":
                await press(pilot, "y")
            if step in ("syntax", "line"):
                await select_document(pilot, "README.md")
            if step == "line":
                await press(pilot, "enter")
                await press(pilot, "escape")
            if step in ("syntax", "line"):
                await press(pilot, "escape")
            await press(pilot, "escape")
            assert len(app.screen_stack) == 1
            assert "Saved SVG" in rendered_text(app.status_widget)
            assert "cancelled" not in rendered_text(app.status_widget)
            assert repo.read("README.md") == "Original\n"
            assert (repo.path / "treestamp2.svg").exists()
            assert editor.state.document_path == repo.path / "treestamp2.svg"

    asyncio.run(journey())


def test_directory_picker_hides_ignored_but_keeps_empty_and_tracked_directories(
    repo: Repo,
) -> None:
    repo.write(".gitignore", "ignored/\ntracked/\n")
    (repo.path / "empty").mkdir()
    (repo.path / "ignored").mkdir()
    repo.write("tracked/keep.md")
    repo.git("add", "-f", "tracked/keep.md")
    (repo.path / "link").symlink_to(repo.path / "empty")

    class DirectoryApp(App[None]):
        def compose(self) -> ComposeResult:
            yield SvgDirectoryTree(repo.path)

    async def journey() -> None:
        app = DirectoryApp()
        async with app.run_test():
            tree = app.query_one(SvgDirectoryTree)
            assert tree.allowed_directory(repo.path / "empty")
            assert tree.allowed_directory(repo.path / "tracked")
            assert not tree.allowed_directory(repo.path / "ignored")
            assert not tree.allowed_directory(repo.path / ".git")
            assert not tree.allowed_directory(repo.path / "link")

    asyncio.run(journey())


@pytest.mark.parametrize(
    ("theme", "action"), [("adaptive", "save"), ("light", "copy"), ("dark", "save")]
)
def test_theme_selection_controls_output_without_mutating_loaded_source(
    repo: Repo, theme: str, action: str
) -> None:
    from .test_editor_svg import load_svg

    editor = load_svg(repo)
    baseline = editor.state.baseline
    appearance = editor.state.svg_appearance
    sent: list[str] = []

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            screen = SvgExportScreen(
                editor,
                lambda text, kind: sent.append(text) or "Copied SVG",
                on_saved=app._notify_repository_state,
            )
            app.push_screen(screen)
            await pilot.pause()
            assert await pilot.click(f"#theme-{theme}")
            await pilot.pause()
            assert await pilot.click("#svg-theme-next")
            await pilot.pause()
            if action == "save":
                assert await pilot.click("#svg-action-save")
                await pilot.pause()
                screen.query_one(Input).value = "copy.svg"
            assert await pilot.click(f"#svg-export-{action}")
            await pilot.pause()
            if action == "save":
                assert isinstance(app.screen, StageSvgScreen)
                await press(pilot, "n")
                assert isinstance(app.screen, AddImageScreen)
                await press(pilot, "n")
                output = repo.read_bytes("copy.svg")
            else:
                output = sent[0].encode()
                assert not (repo.path / "copy.svg").exists()
            assert parse_artifact(output).appearance.theme == theme
            assert editor.state.baseline is baseline
            assert editor.state.svg_appearance == appearance
            assert editor.state.document_path == repo.path / "tree.svg"

    asyncio.run(journey())


def test_keyboard_syntax_selection_and_back_preserve_alt_text(
    repo: Repo, editor: EditorController
) -> None:
    repo.write("README.md", "# Project\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            await press(pilot, "enter", "n", "y")
            await select_document(pilot, "README.md")
            app.screen.query_one(Input).value = "Overview"
            await press(pilot, "tab", "down", "space")
            assert app.screen.query_one("#syntax-markdown", RadioButton).value
            assert await pilot.click("#svg-link-next")
            await pilot.pause()
            assert isinstance(app.screen, InsertLineScreen)
            assert (
                rendered_text(app.screen.query_one("#insert-preview", Static))
                == "![Overview](treestamp.svg)"
            )
            await press(pilot, "escape")
            assert app.screen.query_one(Input).value == "Overview"
            await press(pilot, "escape")
            await select_document(pilot, "README.md")
            assert app.screen.query_one(Input).value == "Overview"
            assert app.screen.query_one("#syntax-markdown", RadioButton).value
            await press(pilot, "enter", "enter")
            assert repo.read("README.md").startswith("![Overview](treestamp.svg)\n")

    asyncio.run(journey())


def test_repository_picker_is_independent_of_cwd_and_selected_tree_root(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp.gitio import capture_snapshot
    from treestamp.model import Settings

    repo.write("docs/guide.md", "# Guide\n")
    repo.add(".")
    editor = EditorController(
        capture_snapshot(repo.path / "docs"), Settings(root="docs")
    )
    monkeypatch.chdir(repo.path.parent)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            tree = app.screen.query_one(DirectoryTree)
            assert tree.root.data is not None and tree.root.data.path == repo.path
            await press(pilot, "enter", "n", "y")
            tree = app.screen.query_one(DirectoryTree)
            assert tree.root.data is not None and tree.root.data.path == repo.path
            await select_document(pilot, "docs/guide.md")
            assert "../treestamp.svg" in rendered_text(
                app.screen.query_one("#svg-link-preview", Static)
            )

    asyncio.run(journey())


def test_save_failure_keeps_filename_and_does_not_offer_insertion(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import tui_export

    def fail(*args: object) -> None:
        raise OSError("disk unavailable")

    monkeypatch.setattr(tui_export, "publish_write", fail)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            app.screen.query_one(Input).value = "new.svg"
            await press(pilot, "enter")
            assert isinstance(app.screen, SvgExportScreen)
            assert app.screen.query_one(Input).value == "new.svg"
            assert "disk unavailable" in rendered_text(
                app.screen.query_one("#svg-export-error", Static)
            )
            assert not (repo.path / "new.svg").exists()
            assert editor.state.document_path is None
            await press(pilot, "escape", "escape", "escape")
            assert "cancelled" in rendered_text(app.status_widget)

    asyncio.run(journey())


def test_git_visibility_failure_disables_save_but_allows_copy(
    editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import tui_export_steps
    from treestamp.errors import GitEnvironmentError

    def fail(*args: object) -> None:
        raise GitEnvironmentError("visibility unavailable")

    monkeypatch.setattr(tui_export_steps, "repository_status", fail)

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            screen = app.screen
            assert isinstance(screen, SvgExportScreen)
            assert screen.query_one("#svg-export-save", Button).disabled
            assert "visibility unavailable" in rendered_text(
                screen.query_one("#svg-export-error", Static)
            )
            tree = screen.query_one(SvgDirectoryTree)
            assert not tree.root.children
            screen.save()
            assert not (editor.state.snapshot.repo / "treestamp.svg").exists()
            screen.copy_svg = lambda text, kind: "Copied SVG"
            await press(pilot, "escape")
            await pilot.click("#svg-export-copy")
            await pilot.pause()
            assert len(app.screen_stack) == 1
            assert editor.state.document_path is None

    asyncio.run(journey())


def test_fresh_save_adopts_chosen_theme_and_back_preserves_filename(
    repo: Repo, editor: EditorController
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            app.screen.query_one(Input).value = "dark.svg"
            assert await pilot.click("#svg-export-back")
            await pilot.pause()
            assert await pilot.click("#svg-action-back")
            await pilot.pause()
            assert await pilot.click("#theme-dark")
            assert await pilot.click("#svg-theme-next")
            await pilot.pause()
            assert await pilot.click("#svg-action-save")
            await pilot.pause()
            assert app.screen.query_one(Input).value == "dark.svg"
            await press(pilot, "enter")
            assert editor.state.svg_appearance.theme == "dark"
            assert not editor.dirty
            await press(pilot, "n")
            assert await pilot.click("#svg-add-no")
            await pilot.pause()
            await press(pilot, "t", "w")
            assert (
                parse_artifact(repo.read_bytes("dark.svg")).appearance.theme == "dark"
            )
            assert not editor.dirty

    asyncio.run(journey())


def test_highlighted_directory_is_save_destination_without_enter(
    repo: Repo, editor: EditorController
) -> None:
    (repo.path / "assets").mkdir()

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            screen = app.screen
            assert isinstance(screen, SvgExportScreen)
            tree = screen.query_one(SvgDirectoryTree)
            tree.focus()
            await press(pilot, "down")
            assert screen.directory == repo.path / "assets"
            assert str(repo.path / "assets/treestamp.svg") in rendered_text(
                screen.query_one("#svg-export-destination", Static)
            )
            await press(pilot, "tab")
            assert screen.query_one(Input).has_focus
            await press(pilot, "enter", "n", "n")
            assert (repo.path / "assets/treestamp.svg").is_file()
            assert not (repo.path / "treestamp.svg").exists()

    asyncio.run(journey())


def test_escape_matches_back_and_preserves_export_choices(
    repo: Repo, editor: EditorController
) -> None:
    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test() as pilot:
            await open_export(pilot)
            screen = app.screen
            assert isinstance(screen, SvgExportScreen)
            screen.query_one(Input).value = "chosen.svg"
            await press(pilot, "escape")
            assert app.screen is screen
            assert screen.query_one("#svg-action-step").display
            await pilot.click("#svg-action-save")
            await pilot.pause()
            assert screen.query_one(Input).value == "chosen.svg"
            await press(pilot, "escape", "escape", "escape")
            assert len(app.screen_stack) == 1
            assert not (repo.path / "chosen.svg").exists()

    asyncio.run(journey())


@pytest.mark.parametrize("size", [(60, 16), (80, 24)])
def test_long_insertion_conflict_keeps_recovery_and_back_visible(
    repo: Repo, editor: EditorController, size: tuple[int, int]
) -> None:
    path = repo.write("docs/overview.md", "Old document\n")

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=size) as pilot:
            await open_export(pilot)
            await press(pilot, "enter", "n", "y")
            await select_document(pilot, "docs/overview.md")
            await press(pilot, "enter")
            assert isinstance(app.screen, InsertLineScreen)
            path.write_text("External content\n", encoding="utf-8")
            await press(pilot, "enter")
            panel = app.screen.query_one("#insert-line-panel")
            for selector in ("#insert-reopen", "#insert-back", "#insert-write"):
                button = app.screen.query_one(selector, Button)
                assert button.region.intersection(panel.content_region) == button.region
            assert await pilot.click("#insert-reopen")
            await pilot.pause()
            assert app.screen.query_one(TextArea).text == "External content\n"
            assert not app.screen.query_one("#insert-line-error").display
            assert await pilot.click("#insert-back")
            await pilot.pause()
            assert isinstance(app.screen, SvgLinkScreen)
            assert path.read_text(encoding="utf-8") == "External content\n"

    asyncio.run(journey())
