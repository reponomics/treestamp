"""Bytes at the process boundary, on whatever platform the suite runs on.

`run_cli` captures standard output through a `StringIO`, which never translates
newlines, so it cannot see what the real stream does with them. These tests run
the CLI as a subprocess and read raw bytes, because the documented onboarding
path is to redirect or paste this output into a document that `check` later
compares byte for byte. A treestamp that gains carriage returns on the way out
of a pipe is a different document from the one the tool would have written.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import treestamp
from tests.conftest import Repo
from treestamp.document import Document, parse_document, render_region
from treestamp.gitio import capture_snapshot
from treestamp.model import Settings, initial_tree

# The subprocess gets the source tree explicitly, so these run the same whether or
# not the package happens to be installed in the interpreter running the suite.
SOURCE = str(Path(treestamp.__file__).resolve().parents[1])


def cli(
    repo: Repo, *args: str, check: bool = True
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-m", "treestamp", *args],
        cwd=repo.path,
        capture_output=True,
        check=check,
        env={**os.environ, "PYTHONPATH": SOURCE},
    )


def cli_bytes(repo: Repo, *args: str) -> bytes:
    """Standard output of a real `treestamp` process, untouched."""
    return cli(repo, *args).stdout


def stamped(repo: Repo) -> Repo:
    repo.write("src/main.py", "print('hi')\n")
    repo.write("docs/guide.md", "# Guide\n")
    repo.add(".")
    repo.commit()
    return repo


def expected_region(repo: Repo, identifier: str | None = None) -> bytes:
    settings = Settings()
    target = capture_snapshot(repo.path)
    tree = initial_tree(target.tree, settings)
    document = Document(tree, settings, id=identifier)
    return render_region(document, ".").encode("utf-8")


def test_print_writes_the_treestamp_as_line_feeds(repo: Repo) -> None:
    output = cli_bytes(stamped(repo), "--print")
    assert b"\r\n" not in output
    assert output == expected_region(repo, parse_document(output).id)


def test_explicit_new_print_has_identical_bytes(repo: Repo) -> None:
    stamped(repo)
    automatic = cli_bytes(repo, "--print")
    identifier = parse_document(automatic).id
    assert identifier is not None
    assert cli_bytes(repo, "new", "--id", identifier, "--print") == automatic


def test_redirecting_print_produces_a_document_check_calls_current(
    repo: Repo, tmp_path: Path
) -> None:
    """The onboarding path: send `--print` to a file, then maintain that file."""
    stamped(repo)
    destination = repo.path / "README.md"
    destination.write_bytes(cli_bytes(repo, "--print"))
    assert b"\r\n" not in destination.read_bytes()
    repo.add("README.md")
    cli(repo, "update", "README.md")
    result = cli(repo, "check", "README.md", check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert b"Current" in result.stdout


def test_a_crlf_document_keeps_its_carriage_returns_through_update(
    repo: Repo,
) -> None:
    """The counterpart: a document already using CRLF is maintained in CRLF."""
    stamped(repo)
    destination = repo.path / "README.md"
    destination.write_bytes(cli_bytes(repo, "--print").replace(b"\n", b"\r\n"))
    repo.add("README.md")
    cli(repo, "update", "README.md")
    content = destination.read_bytes()
    assert b"\r\n" in content
    assert b"\n" not in content.replace(b"\r\n", b"")


@pytest.mark.parametrize("eol", [b"\n", b"\r\n"], ids=["lf", "crlf"])
def test_print_loaded_document_preserves_line_endings_as_bytes(
    repo: Repo, eol: bytes
) -> None:
    stamped(repo)
    destination = repo.path / "README.md"
    destination.write_bytes(cli_bytes(repo, "--print").replace(b"\n", eol))
    repo.add("README.md")
    cli(repo, "update", "README.md")
    before = destination.read_bytes()
    assert cli_bytes(repo, "load", "README.md", "--print") == before
    assert destination.read_bytes() == before


def test_headless_hash_collision_update_and_check_preserve_authored_notes(
    repo: Repo,
) -> None:
    from treestamp.document import parse_document

    stamped(repo)
    repo.write("notes  # draft.md")
    repo.add("notes  # draft.md")
    output = cli_bytes(repo, "--print")
    assert b'special_paths = [{row = 3, path = "notes  # draft.md"}]' in output
    output = output.replace(
        b"notes  # draft.md\n", b"notes  # draft.md  # Keep # this note\n"
    )
    output = output.replace(
        b"src/ (1 file)\n", b"src/ (1 file)  # Keep ## this # note too\n"
    )
    destination = repo.path / "README.md"
    before = (
        b"# Intro\r\n\r\n" + output.replace(b"\n", b"\r\n") + b"\r\nAfter the tree.\r\n"
    )
    destination.write_bytes(before)
    repo.add("README.md")
    cli(repo, "update", "README.md")
    before = destination.read_bytes()
    assert cli(repo, "check", "README.md").returncode == 0
    assert destination.read_bytes() == before
    repo.write("src/extra.py")
    repo.add("src/extra.py")
    assert cli(repo, "check", "README.md", check=False).returncode == 1
    assert destination.read_bytes() == before
    cli(repo, "update", "README.md")
    after = destination.read_bytes()
    assert after.startswith(b"# Intro\r\n\r\n") and after.endswith(
        b"\r\nAfter the tree.\r\n"
    )
    assert b"\n" not in after.replace(b"\r\n", b"")
    saved = parse_document(after)
    assert (
        next(
            node for node in saved.tree.walk() if node.path == "notes  # draft.md"
        ).annotation
        == "Keep # this note"
    )
    assert cli(repo, "check", "README.md").returncode == 0
    cli(repo, "update", "README.md")
    assert destination.read_bytes() == after

    repo.git("rm", "--cached", "notes  # draft.md")
    assert cli(repo, "check", "README.md", check=False).returncode == 1
    assert destination.read_bytes() == after
    refused = cli(repo, "update", "README.md", check=False)
    assert refused.returncode == 2 and destination.read_bytes() == after
    cli(repo, "update", "README.md", "--skip-notes-transfer")
    normalized = destination.read_bytes()
    assert b"special_paths" not in normalized
    assert b"src/ (2 files)  # Keep ## this # note too\r\n" in normalized
    assert normalized.startswith(b"# Intro\r\n\r\n")
    assert normalized.endswith(b"\r\nAfter the tree.\r\n")
    assert cli(repo, "check", "README.md").returncode == 0
    cli(repo, "update", "README.md")
    assert destination.read_bytes() == normalized


@pytest.mark.parametrize("name", ["vendor [gitlink]", "odd -> name"])
def test_headless_growth_preserves_syntax_colliding_file_names(
    repo: Repo, name: str
) -> None:
    from treestamp.document import parse_document

    if ">" in name and os.name == "nt":
        pytest.skip("Windows file names cannot contain '>'")
    stamped(repo)
    destination = repo.path / "README.md"
    before = cli_bytes(repo, "--print")
    destination.write_bytes(before)
    repo.add("README.md")
    repo.write(name)
    repo.add(name)
    assert cli(repo, "check", "README.md", check=False).returncode == 1
    assert destination.read_bytes() == before
    cli(repo, "update", "README.md")
    saved = parse_document(destination.read_bytes())
    added = next(node for node in saved.tree.walk() if node.path == name)
    assert added.name == name and added.kind == "file"
    assert added.target is None
    assert cli(repo, "check", "README.md").returncode == 0
    assert not list(repo.path.glob(".treestamp-*"))


@pytest.mark.parametrize("document", ["README.md", "🌲.md"])
def test_maintenance_emits_utf8_with_a_legacy_stdout_encoding(
    repo: Repo, monkeypatch: pytest.MonkeyPatch, document: str
) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252:strict")
    monkeypatch.setenv("PYTHONUTF8", "0")
    stamped(repo)
    destination = repo.path / document
    destination.write_bytes(cli_bytes(repo, "--print"))
    repo.add(document)
    updated = cli(repo, "update", document, check=False)
    assert updated.returncode == 0, updated.stderr
    assert updated.stdout.decode("utf-8").startswith("Updated: ")
    before = destination.read_bytes()
    current = cli(repo, "check", document, check=False)
    assert current.returncode == 0, current.stderr
    assert current.stdout.decode("utf-8").startswith("Current: ")
    repo.write("🌱.py")
    repo.add("🌱.py")
    drift = cli(repo, "check", document, check=False)
    assert drift.returncode == 1, drift.stderr
    assert "🌱.py" in drift.stdout.decode("utf-8")
    assert "├──" in drift.stdout.decode("utf-8")
    assert not drift.stderr
    assert destination.read_bytes() == before


@pytest.mark.parametrize(
    "command",
    [
        ("load", "README.md", "--print"),
        ("check", "README.md"),
        ("update", "README.md"),
    ],
)
def test_retired_list_document_fails_without_rewriting(
    repo: Repo, command: tuple[str, ...]
) -> None:
    stamped(repo)
    original = b"# Intro\n<!-- treestamp:start -->\n./\n- src/\n<!-- treestamp:end -->\nUnrelated prose.\n"
    destination = repo.write_bytes("README.md", original)
    result = cli(repo, *command, check=False)
    assert result.returncode == 2
    assert b"list style is no longer supported" in result.stderr
    assert destination.read_bytes() == original
