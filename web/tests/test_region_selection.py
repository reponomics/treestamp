"""Region selection is captured independently of editable document identifiers."""

from __future__ import annotations

import asyncio
import os
from copy import deepcopy
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from treestamp.document import parse_document, render_region
from treestamp_web.app import create_app
from treestamp_web.localgit import FakeGitHub, LocalRepository
from treestamp_web.preview import (
    Envelope,
    PreviewError,
    parse_op_request,
    parse_preview_body,
)

from .conftest import Repo, make_config, transport_for
from .test_document_ids import named_source
from .test_preview import op, preview, service_for


def mixed_source(
    repo: Repo, identities: list[str | None], *, unknown: int | None = None
) -> FakeGitHub:
    _, documents = named_source(repo)
    regions = []
    for index, identity in enumerate(identities, 1):
        document = replace(documents["src" if index % 2 else "docs"], id=identity)
        text = render_region(document)
        if index == unknown:
            text = text.replace(
                "<!-- treestamp:config\n", "<!-- treestamp:config\nbroken = [\n", 1
            )
        regions.append(text)
    repo.write("README.md", "\nSurrounding prose\n".join(regions))
    repo.commit()
    return FakeGitHub(LocalRepository(repo.path))


def request_body(opened):
    source = opened.state["source"]
    return {
        "owner": opened.repository.owner,
        "repo": opened.repository.name,
        "ref": opened.commit,
        "root": opened.root,
        "document": opened.document,
        **({key: source[key] for key in ("id", "region") if key in source}),
        "state": deepcopy(opened.state),
        "op": {"type": "restore"},
    }


def test_picker_payload_has_stored_previews_and_reuses_the_pinned_snapshot(
    repo: Repo,
) -> None:
    fake = mixed_source(repo, [None, "target", "broken"], unknown=3)
    service, client = service_for(fake)
    with pytest.raises(PreviewError) as result:
        preview(service)
    failure = result.value
    assert failure.status == 409 and failure.code == "selection_required"
    choices = failure.extra["candidates"]
    assert [choice["index"] for choice in choices] == [1, 2, 3]
    assert choices[0]["id"] is None and choices[0]["error"] is None
    assert "Notes for" in choices[0]["preview"]
    assert choices[2]["error"] and not choices[2]["identity_known"]
    source = failure.extra["source"]
    calls = client.calls
    repo.write("new-after-picker.txt")
    repo.commit()
    opened = asyncio.run(service.preview(parse_preview_body({**source, "region": 1})))
    assert opened.commit == source["ref"] and client.calls == calls
    assert opened.state["source"]["region"] == 1
    assert "id" not in opened.state["source"]
    assert parse_document(opened.region.encode()).id is None


def test_unique_id_ignores_anonymous_and_unrelated_duplicate_ids(repo: Repo) -> None:
    service, _ = service_for(mixed_source(repo, [None, "target", "other", "other"]))
    opened = preview(service, id="target")
    assert opened.state["source"]["region"] == 2
    assert parse_document(opened.region.encode()).id == "target"
    assert opened.warnings
    with pytest.raises(PreviewError) as failure:
        preview(service, id="other")
    assert failure.value.code == "selection_required"
    selected = preview(service, region="3")
    assert parse_document(selected.region.encode()).id == "other"
    assert (
        op(service, selected, "annotate", "", "content edit").state["source"]
        == selected.state["source"]
    )


def test_region_open_acquires_missing_symlink_facts_from_the_same_pinned_tree(
    repo: Repo,
) -> None:
    mixed_source(repo, [None, "docs"])
    os.symlink("main.py", repo.path / "src" / "link")
    repo.commit()
    service, client = service_for(FakeGitHub(LocalRepository(repo.path)))
    with pytest.raises(PreviewError) as failure:
        preview(service)
    source = failure.value.extra["source"]
    opened = asyncio.run(service.preview(parse_preview_body({**source, "region": 1})))
    assert opened.commit == source["ref"]
    assert (
        next(row for row in opened.rows if row["kind"] == "symlink")["target"]
        == "main.py"
    )
    calls = client.calls
    assert op(service, opened, "restore").region == opened.region
    assert client.calls == calls


def test_failed_region_open_does_not_publish_new_source_facts(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    mixed_source(repo, [None, "docs"])
    os.symlink("main.py", repo.path / "src" / "link")
    repo.commit()
    service, _ = service_for(FakeGitHub(LocalRepository(repo.path)))
    with pytest.raises(PreviewError) as failure:
        preview(service)
    source = failure.value.extra["source"]
    request = parse_preview_body({**source, "region": 1})
    retained = service._snapshots.get(request.repository)
    assert retained is not None
    blobs = dict(retained.blobs)
    regions = set(retained.region_documents)

    def reject(*args):
        raise PreviewError(422, "curation", "The selected tree cannot be rendered")

    monkeypatch.setattr(service, "_preflight", reject)
    with pytest.raises(PreviewError):
        asyncio.run(service.preview(request))
    after = service._snapshots.get(request.repository)
    assert (
        after is not None and after.blobs == blobs and after.region_documents == regions
    )


def test_unknown_sibling_requires_explicit_region_but_does_not_prevent_content_edit(
    repo: Repo,
) -> None:
    service, _ = service_for(mixed_source(repo, ["target", "broken"], unknown=2))
    with pytest.raises(PreviewError) as failure:
        preview(service, id="target")
    assert failure.value.code == "selection_required"
    opened = preview(service, region="1")
    assert op(service, opened, "annotate", "", "kept").dirty
    with pytest.raises(PreviewError):
        op(service, opened, "identifier", text="new-name")
    cleared = op(service, opened, "identifier")
    assert parse_document(cleared.region.encode()).id is None


def test_rename_clear_restore_and_reset_do_not_change_source_or_baseline(
    repo: Repo,
) -> None:
    service, _ = service_for(mixed_source(repo, ["opening", "sibling"]))
    opened = preview(service, id="opening")
    renamed = op(service, opened, "identifier", text="renamed")
    assert (
        renamed.state["draft_id"] == "renamed"
        and renamed.state["initial_id"] == "opening"
    )
    assert parse_document(renamed.region.encode()).id == "renamed"
    assert renamed.state["source"] == opened.state["source"]
    assert renamed.state["baseline"] == opened.state["baseline"]
    assert op(service, renamed, "restore").state == renamed.state
    cleared = op(service, renamed, "identifier")
    assert "draft_id" in cleared.state and cleared.state["draft_id"] is None
    assert parse_document(op(service, cleared, "restore").region.encode()).id is None
    reset = op(service, cleared, "reset")
    assert reset.region == opened.region and not reset.dirty
    with pytest.raises(PreviewError):
        op(service, opened, "identifier", text="sibling")


@pytest.mark.parametrize("identity", ["-", "_", ".prefix", "a" * 80])
def test_explicit_author_ids_follow_the_shared_schema(
    repo: Repo, identity: str
) -> None:
    service, _ = service_for(mixed_source(repo, [None]))
    created = preview(service, document="", id=identity)
    assert parse_document(created.region.encode()).id == identity


def test_generated_defaults_deliberate_anonymity_and_old_states(repo: Repo) -> None:
    service, _ = service_for(mixed_source(repo, [None]))
    created = preview(service, document="")
    identity = parse_document(created.region.encode()).id
    assert (
        identity is not None
        and identity.startswith("tree-")
        and len(identity) == len("tree-") + 4
    )
    assert parse_document(op(service, created, "reset").region.encode()).id == identity
    anonymous = asyncio.run(
        service.preview(
            parse_preview_body({"url": "o/r", "document": "", "no_id": True})
        )
    )
    assert parse_document(anonymous.region.encode()).id is None
    assert "id" not in anonymous.state["source"]
    assert parse_document(op(service, anonymous, "restore").region.encode()).id is None
    for params in (
        {"id": "x", "no_id": True},
        {"region": 1, "id": "x"},
        {"document": "", "region": 1},
        {"region": 0},
        {"region": True},
    ):
        with pytest.raises(PreviewError):
            parse_preview_body({"url": "o/r", **params})


def test_explicit_assignment_retries_known_collisions_before_changing_draft(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import document_regions

    service, _ = service_for(mixed_source(repo, [None, "tree-aaaa"]))
    opened = preview(service, region="1")
    values = iter([0, 1])
    calls = []

    def random_bits(count):
        calls.append(count)
        return next(values)

    monkeypatch.setattr(document_regions.secrets, "randbits", random_bits)
    assigned = op(service, opened, "assign_identifier")
    assert parse_document(assigned.region.encode()).id == "tree-aaab"
    assert len(calls) == 2
    assert assigned.state["source"] == opened.state["source"]
    assert assigned.state["baseline"] == opened.state["baseline"]


def test_locator_mismatch_and_missing_snapshot_never_reacquire_head(repo: Repo) -> None:
    service, client = service_for(mixed_source(repo, ["one", "two"]))
    opened = preview(service, region="1")
    body = request_body(opened)
    body["region"] = body["state"]["source"]["region"] = 2
    with pytest.raises(PreviewError):
        asyncio.run(service.apply(parse_op_request(body)))
    snapshot = service._snapshots.get(opened.repository.at(opened.commit))
    assert snapshot is not None
    snapshot.blobs.clear()
    calls = client.calls
    with pytest.raises(PreviewError) as failure:
        op(service, opened, "restore")
    assert failure.value.status == 410 and client.calls == calls


def test_region_locator_cannot_be_removed_to_enter_legacy_restoration(
    repo: Repo,
) -> None:
    service, client = service_for(mixed_source(repo, ["one", "two"]))
    opened = preview(service, region="1")
    body = request_body(opened)
    body.pop("region")
    body["state"]["source"].pop("region")
    snapshot = service._snapshots.get(opened.repository.at(opened.commit))
    assert snapshot is not None
    snapshot.blobs.clear()
    calls = client.calls
    with pytest.raises(PreviewError) as failure:
        asyncio.run(service.apply(parse_op_request(body)))
    assert failure.value.code == "invalid_state" and client.calls == calls


@pytest.mark.parametrize("identity", [None, "sole"])
def test_explicit_sole_region_open_preserves_existing_stateless_session(
    repo: Repo, identity: str | None
) -> None:
    service, client = service_for(mixed_source(repo, [identity]))
    original = preview(service)
    assert "region" not in original.state["source"]
    selected = preview(service, region="1")
    assert selected.state["source"]["region"] == 1
    assert op(service, original, "restore").state == original.state
    snapshot = service._snapshots.get(original.repository.at(original.commit))
    assert snapshot is not None and original.document not in snapshot.region_documents
    snapshot.blobs.clear()
    calls = client.calls
    assert op(service, original, "restore").state == original.state
    assert client.calls == calls


def test_unique_id_open_never_parses_sibling_tree(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import document

    service, _ = service_for(mixed_source(repo, ["selected", "sibling"]))
    parse = document._parse_interior

    def selected_only(interior):
        assert b'id = "sibling"' not in interior
        return parse(interior)

    monkeypatch.setattr(document, "_parse_interior", selected_only)
    opened = preview(service, id="selected")
    assert opened.state["source"]["region"] == 1


def test_older_named_and_anonymous_envelopes_derive_draft_identity(repo: Repo) -> None:
    service, _ = service_for(mixed_source(repo, ["original"]))
    opened = preview(service)
    state = deepcopy(opened.state)
    state.pop("draft_id", None)
    state.pop("initial_id", None)
    decoded = Envelope.from_dict(state)
    assert decoded.draft_id == decoded.initial_id == "original"
    state["draft_id"] = None
    assert Envelope.from_dict(state).draft_id is None
    state["initial_id"] = "forged"
    with pytest.raises(PreviewError):
        Envelope.from_dict(state)


def test_http_selection_failure_uses_structured_candidates(repo: Repo) -> None:
    fake = mixed_source(repo, [None, None])
    with TestClient(create_app(make_config(), transport=transport_for(fake))) as client:
        response = client.get("/api/preview", params={"url": "o/r"})
        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "selection_required" and len(error["candidates"]) == 2
        opened = client.post("/api/preview", json={**error["source"], "region": 2})
        assert opened.status_code == 200, opened.text


def test_picker_serializes_visible_byte_filename_escapes(repo: Repo) -> None:
    mixed_source(repo, [None, None])
    content = (repo.path / "README.md").read_bytes().replace(b"main.py", b"bad\xff", 1)
    (repo.path / "README.md").write_bytes(content)
    repo.commit()
    fake = FakeGitHub(LocalRepository(repo.path))
    with TestClient(create_app(make_config(), transport=transport_for(fake))) as client:
        response = client.get("/api/preview", params={"url": "o/r"})
        assert response.status_code == 409, response.text
        candidate = response.json()["error"]["candidates"][0]
        assert candidate["error"] is None
        assert "bad\\xff" in candidate["preview"]


def test_prepared_picker_binds_affinity_before_opening_a_candidate(repo: Repo) -> None:
    from treestamp_web.routing import COOKIE

    from .test_routing import A, B, machine, owner_header

    fake = mixed_source(repo, [None, None])
    with machine(fake, A) as owner, machine(fake, B) as other:
        response = owner.get("/api/preview", params={"url": "o/r"})
        assert response.status_code == 409
        assert owner.cookies.get(COOKIE) == A
        assert response.headers["cache-control"] == "private, no-store"
        body = {**response.json()["error"]["source"], "region": 2}
        replay = other.post("/api/preview", json=body, headers=owner_header(A))
        assert replay.status_code == 307
        selected = owner.post("/api/preview", json=body)
        assert selected.status_code == 200, selected.text
