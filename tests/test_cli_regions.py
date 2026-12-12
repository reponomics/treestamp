"""CLI choices retain captured targets, while headless selectors stay explicit."""

from __future__ import annotations

from dataclasses import replace

import pytest

from treestamp.cli_inputs import SourceSelectionError, read_source
from treestamp.document import parse_document, render_region
from treestamp.editor import EditorController
from treestamp.errors import MarkerError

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


def test_headless_region_selection_reaches_anonymous_and_duplicate_occurrences(
    repo: Repo, regions: bytes
) -> None:
    for index, identity in enumerate((None, "a", "a"), 1):
        code, output, error = run_cli(
            "load", "multiple.md", "--region", str(index), "--print"
        )
        assert code == 0, error
        assert parse_document(output.encode()).id == identity
    for arguments in (("--print",), ("--id", "a", "--print")):
        code, output, error = run_cli("load", "multiple.md", *arguments)
        assert code == 2 and not output and "region" in error
    assert repo.read_bytes("multiple.md") == regions


def test_interactive_choice_is_explicit_and_cancel_does_not_create_a_draft(
    regions: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = []
    monkeypatch.setattr(
        "treestamp.tui_source.choose_source", lambda path, choices: choices[-1].index
    )
    monkeypatch.setattr(
        "treestamp.tui.explore", lambda editor: opened.append(editor) or False
    )
    assert run_cli("load", "multiple.md")[0] == 0
    assert len(opened) == 1 and opened[0].state.region_index == 3
    monkeypatch.setattr("treestamp.tui_source.choose_source", lambda *args: None)
    assert run_cli("load", "multiple.md") == (0, "", "")
    assert len(opened) == 1


def test_file_change_after_catalog_requires_reopening(
    repo: Repo, regions: bytes
) -> None:
    with pytest.raises(SourceSelectionError) as caught:
        read_source("multiple.md")
    repo.write_bytes("multiple.md", b"new prose\n" + regions)
    with pytest.raises(MarkerError, match="changed"):
        caught.value.choose(1)


@pytest.mark.parametrize(
    "arguments",
    [
        ("--id", "a", "load", "multiple.md", "--region", "1"),
        ("--region", "1", "load", "multiple.md", "--id", "a"),
        ("load", "multiple.md", "--region", "0"),
        ("new", "--region", "1"),
        ("--id", "a", "new", "--no-id"),
    ],
)
def test_conflicting_or_invalid_creation_and_selection_flags_fail(
    regions: bytes, arguments: tuple[str, ...]
) -> None:
    with pytest.raises(SystemExit) as caught:
        run_cli(*arguments)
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
