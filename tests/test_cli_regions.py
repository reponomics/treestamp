"""CLI defaults to the first treestamp and selects other regions by unique ID."""

from __future__ import annotations

from dataclasses import replace

import pytest

from treestamp.document import parse_document, render_region
from treestamp.editor import EditorController

from .conftest import Repo, run_cli
from .tui_support import editor_fixture as editor_fixture


@pytest.fixture
def regions(repo: Repo, editor: EditorController) -> bytes:
    documents = [
        replace(editor.document(), id=identity) for identity in (None, "a", "a")
    ]
    content = "".join(map(render_region, documents)).encode()
    repo.write_bytes("multiple.md", content)
    return content


def test_unqualified_print_uses_first_region_and_explicit_id_requires_unique_match(
    repo: Repo, regions: bytes
) -> None:
    code, output, error = run_cli("load", "multiple.md", "--print")
    assert code == 0, error
    assert parse_document(output.encode()).id is None
    for identifier in ("a", "missing"):
        code, output, error = run_cli(
            "load", "multiple.md", "--id", identifier, "--print"
        )
        assert code == 2 and not output and identifier in error
    assert repo.read_bytes("multiple.md") == regions


def test_interactive_load_opens_first_region_without_selection(
    regions: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = []
    monkeypatch.setattr(
        "treestamp.tui.explore", lambda editor: opened.append(editor) or False
    )
    assert run_cli("load", "multiple.md")[0] == 0
    assert len(opened) == 1 and opened[0].state.region_index == 1
    assert opened[0].document().id is None
    code, output, error = run_cli("load", "multiple.md", "--id", "a")
    assert code == 2 and not output and "a" in error
    assert len(opened) == 1


def test_creation_cannot_be_both_named_and_anonymous(repo: Repo) -> None:
    with pytest.raises(SystemExit) as caught:
        run_cli("--id", "a", "new", "--no-id")
    assert caught.value.code == 2


def test_default_creation_generates_once_but_explicit_name_and_anonymity_win(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    generated = "tree-abcd"
    monkeypatch.setattr(
        "treestamp.cli_inputs.generate_treestamp_id",
        lambda: calls.append(True) or generated,
    )
    code, output, error = run_cli("new", "--print")
    assert code == 0, error
    assert parse_document(output.encode()).id == generated
    assert len(calls) == 1
    for options, identity in ((("--id=_",), "_"), (("--no-id",), None)):
        code, output, error = run_cli("new", "--print", *options)
        assert code == 0, error
        assert parse_document(output.encode()).id == identity
    assert len(calls) == 1
