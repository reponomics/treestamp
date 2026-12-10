"""CLI startup hands the selected controller to the editor without running a UI."""

from __future__ import annotations

import pytest

from treestamp.document import write_document
from treestamp.editor import EditorController
from treestamp.tui import TreestampApp

from .conftest import Repo, run_cli
from .tui_support import editor_fixture as editor_fixture


@pytest.mark.parametrize("arguments", [(), ("new",), ("new", "src")])
def test_cli_constructs_selected_new_session(
    repo: Repo,
    editor: EditorController,
    monkeypatch: pytest.MonkeyPatch,
    arguments: tuple[str, ...],
) -> None:
    repo.write("README.md", "# Project\n")
    repo.write(".gitignore", "ignored/\n")
    repo.write("ignored/cache")
    controllers = []

    def run(app: TreestampApp) -> bool:
        controllers.append(app.editor)
        return False

    monkeypatch.setattr(TreestampApp, "run", run)
    assert run_cli(*arguments) == (0, "", "")
    assert len(controllers) == 1
    state = controllers[0].state
    assert state.document_path is None
    assert state.session.settings.root == ("src" if len(arguments) == 2 else ".")
    assert all(
        not node.path.startswith("ignored") for node in state.snapshot.tree.walk()
    )
    assert repo.read("README.md") == "# Project\n"


def test_cli_passes_loaded_document_to_editor(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor.adopt(editor.prepare_new("src"))
    (repo.path / "docs").mkdir()
    destination = repo.path / "docs/tree.md"
    write_document(editor.document(), destination, create=True)
    before = destination.read_bytes()
    monkeypatch.chdir(destination.parent)

    def run(app: TreestampApp) -> bool:
        assert app.editor.state.document_path == destination
        assert app.editor.state.snapshot.repo == repo.path
        assert app.session.settings.root == "src"
        assert not app.editor.dirty
        return False

    monkeypatch.setattr(TreestampApp, "run", run)
    assert run_cli("load", "tree.md") == (0, "", "")
    assert destination.read_bytes() == before
