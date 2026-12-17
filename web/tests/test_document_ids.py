"""Named hosted sources retain their identity through every derived draft."""

from __future__ import annotations

import base64
from copy import deepcopy
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from treestamp.document import Document, parse_document, render_region
from treestamp.gitio import capture_snapshot
from treestamp.model import Settings
from treestamp.session import TreeSession
from treestamp.svg import SvgAppearance, parse_svg, render_svg
from treestamp_web.export import export_svg
from treestamp_web.localgit import FakeGitHub, LocalRepository
from treestamp_web.preview import (
    Envelope,
    PreviewError,
    parse_op_request,
    parse_preview_body,
)

from .conftest import Repo
from .test_placement import placed, stale
from .test_preview import op, preview, service_for


def named_source(
    repo: Repo, *, multiple: bool = True
) -> tuple[FakeGitHub, dict[str, Document]]:
    repo.write("src/main.py")
    repo.write("docs/guide.md")
    repo.write("README.md")
    repo.git("add", "-A")
    documents = {}
    for root, style in (("src", "ascii-plus"), ("docs", "unicode")):
        settings = Settings(root=root, style=style, align_annotations=True)
        session = TreeSession(capture_snapshot(repo.path / root).tree, settings)
        session.set_annotation("", f"Notes for {root}")
        documents[root] = Document(session.printed_tree(), settings, id=root)
    content = render_region(documents["src"]).encode()
    if multiple:
        content += b"\nOther prose\xff\r\n" + render_region(
            documents["docs"]
        ).encode().replace(b"\n", b"\r\n")
    (repo.path / "README.md").write_bytes(content)
    repo.commit()
    return FakeGitHub(LocalRepository(repo.path)), documents


def operation_body(opened, **changes):
    body = {
        "owner": opened.repository.owner,
        "repo": opened.repository.name,
        "ref": opened.commit,
        "root": opened.root,
        "document": opened.document,
        "id": opened.state["source"]["id"],
        **(
            {"region": opened.state["source"]["region"]}
            if "region" in opened.state["source"]
            else {}
        ),
        "state": deepcopy(opened.state),
        "op": {"type": "restore"},
    }
    body.update(changes)
    return body


@pytest.mark.parametrize("identity", ["src", "docs"])
def test_selected_region_is_the_only_baseline_and_survives_edit_reset_export(
    repo: Repo, identity: str
) -> None:
    fake, documents = named_source(repo)
    service, client = service_for(fake)
    opened = preview(service, id=identity)
    assert opened.root == identity and not opened.dirty
    assert parse_document(opened.region.encode()) == documents[identity]
    baseline = base64.b64decode(opened.state["baseline"])
    assert parse_document(baseline).id == identity
    assert baseline.count(b"treestamp:start") == 1
    assert parse_qs(urlsplit(opened.permalink(None)).query)["id"] == [identity]
    calls = client.calls
    edited = op(service, opened, "annotate", "", "Changed note")
    assert parse_document(edited.region.encode()).id == identity
    assert edited.state["source"] == opened.state["source"]
    reset = op(service, edited, "reset")
    assert reset.region == opened.region and not reset.dirty
    assert op(service, reset, "restore").state == reset.state
    variants = export_svg(
        {
            "region": reset.region,
            "text_style": reset.settings.style,
            "show_counts": reset.settings.show_counts,
            "style": "continuous",
            "icons": True,
        }
    )
    assert all(
        parse_svg(svg.encode()).document.id == identity for svg in variants.values()
    )
    assert client.calls == calls


def test_sole_named_region_uses_actual_id_without_selector(repo: Repo) -> None:
    fake, _ = named_source(repo, multiple=False)
    service, _ = service_for(fake)
    opened = preview(service)
    assert opened.state["source"]["id"] == "src"
    assert op(service, opened, "restore").state == opened.state


def test_unselected_sibling_tree_does_not_need_to_parse(repo: Repo) -> None:
    _, documents = named_source(repo)
    sibling = render_region(documents["docs"]).replace("./", "invalid root", 1)
    repo.write("README.md", render_region(documents["src"]) + sibling)
    repo.commit()
    service, _ = service_for(FakeGitHub(LocalRepository(repo.path)))
    opened = preview(service, id="src")
    assert parse_document(opened.region.encode()) == documents["src"]
    with pytest.raises(PreviewError):
        preview(service, id="docs")


def test_explicit_id_never_creates_a_fallback_draft(repo: Repo) -> None:
    fake, _ = named_source(repo)
    service, _ = service_for(fake)
    with pytest.raises(PreviewError):
        preview(service, id="missing")
    repo.write("README.md", "Plain prose")
    repo.commit()
    with pytest.raises(PreviewError):
        preview(service, id="src")
    (repo.path / "README.md").unlink()
    repo.git("add", "-A")
    repo.commit()
    with pytest.raises(PreviewError):
        preview(service, id="src")


def test_named_fresh_tree_has_no_loaded_baseline_and_keeps_id(repo: Repo) -> None:
    fake, _ = named_source(repo)
    service, _ = service_for(fake)
    opened = preview(service, document="", root="src", id="fresh-tree")
    assert not opened.loaded and opened.state["baseline"] is None
    assert parse_document(opened.region.encode()).id == "fresh-tree"
    reset = op(service, op(service, opened, "annotate", "", "temporary"), "reset")
    assert reset.state["source"]["id"] == "fresh-tree"
    assert reset.region == opened.region


@pytest.mark.parametrize("identity", ["", "../escape", "has space", "é", 1, None])
def test_preview_rejects_explicit_invalid_id(identity: object) -> None:
    with pytest.raises(PreviewError):
        parse_preview_body({"url": "o/r", "document": "", "id": identity})


@pytest.mark.parametrize(
    "tamper",
    [
        "request",
        "source",
        "missing_request",
        "missing_source",
        "null_source",
        "baseline",
    ],
)
def test_id_tampering_cannot_restore_or_replace_the_accepted_draft(
    repo: Repo, tamper: str
) -> None:
    fake, documents = named_source(repo)
    service, _ = service_for(fake)
    opened = preview(service, id="src")
    body = operation_body(opened)
    if tamper == "request":
        body["id"] = "docs"
    elif tamper == "source":
        body["state"]["source"]["id"] = "docs"
    elif tamper == "missing_request":
        body.pop("id")
    elif tamper == "missing_source":
        body["state"]["source"].pop("id")
    elif tamper == "null_source":
        body["state"]["source"]["id"] = None
    else:
        body["state"]["baseline"] = base64.b64encode(
            render_region(documents["docs"]).encode()
        ).decode()
    with pytest.raises(PreviewError):
        parse_op_request(body)
    assert not op(service, opened, "restore").dirty


def test_named_svg_source_retains_id_through_metadata_and_restoration(
    repo: Repo,
) -> None:
    _, documents = named_source(repo)
    repo.write("tree.svg", render_svg(documents["src"], SvgAppearance(icons=True)))
    repo.commit()
    service, _ = service_for(FakeGitHub(LocalRepository(repo.path)))
    opened = preview(service, document="tree.svg", id="src")
    assert opened.source_format == "svg"
    assert opened.state["source"]["id"] == "src"
    assert Envelope.from_dict(opened.state).source["id"] == "src"
    assert op(service, opened, "reset").state["source"]["id"] == "src"
    replacement = uuid4().hex
    renamed = op(service, opened, "identifier", text=replacement)
    assert parse_document(renamed.region.encode()).id == replacement
    assert renamed.state["source"] == opened.state["source"]
    assert renamed.state["baseline"] == opened.state["baseline"]
    assert op(service, renamed, "restore").region == renamed.region
    assert op(service, renamed, "reset").region == opened.region
    with pytest.raises(PreviewError):
        preview(service, document="tree.svg", id="docs")


def test_named_stale_notes_keep_identity_after_placement(repo: Repo) -> None:
    stale(repo)
    document = parse_document((repo.path / "README.md").read_bytes())
    repo.write("README.md", render_region(replace(document, id="historical")))
    repo.commit()
    service, _ = service_for(FakeGitHub(LocalRepository(repo.path)))
    opened = preview(service, id="historical")
    transferred = placed(service, opened, [{"type": "place", "path": "new"}])
    assert transferred.state["source"]["id"] == "historical"
    assert parse_document(transferred.region.encode()).id == "historical"
    assert op(service, transferred, "reset").state["source"]["id"] == "historical"
