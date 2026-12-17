"""Region selection is captured independently of editable document identifiers."""

from __future__ import annotations

import asyncio
import base64
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest

from treestamp.document import parse_document, render_region
from treestamp_web.localgit import FakeGitHub, LocalRepository
from treestamp_web.preview import (
    Envelope,
    PreviewError,
    parse_op_request,
    parse_preview_body,
)

from .conftest import Repo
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


def test_unique_id_ignores_anonymous_and_unrelated_duplicate_ids(repo: Repo) -> None:
    service, _ = service_for(mixed_source(repo, [None, "target", "other", "other"]))
    opened = preview(service, id="target")
    assert opened.state["source"]["region"] == 2
    assert parse_document(opened.region.encode()).id == "target"
    assert opened.warnings
    with pytest.raises(PreviewError) as failure:
        preview(service, id="other")
    assert failure.value.code == "curation"
    assert failure.value.status == 422


def test_unknown_sibling_prevents_id_selection_but_allows_first_region_edit(
    repo: Repo,
) -> None:
    service, _ = service_for(mixed_source(repo, ["target", "broken"], unknown=2))
    with pytest.raises(PreviewError) as failure:
        preview(service, id="target")
    assert failure.value.code == "curation"
    opened = preview(service)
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
    with pytest.raises(PreviewError):
        parse_preview_body({"url": "o/r", "id": "x", "no_id": True})


def test_first_inclusion_retries_known_collisions_before_changing_draft(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import document_regions

    service, _ = service_for(mixed_source(repo, [None, "tree-aaaa"]))
    opened = preview(service)
    values = iter([0, 1])
    calls = []

    def random_bits(count):
        calls.append(count)
        return next(values)

    monkeypatch.setattr(document_regions.secrets, "randbits", random_bits)
    assigned = op(service, opened, "toggle_identifier")
    assert parse_document(assigned.region.encode()).id == "tree-aaab"
    assert len(calls) == 2
    assert assigned.state["source"] == opened.state["source"]
    assert assigned.state["baseline"] == opened.state["baseline"]


def test_locator_mismatch_and_missing_snapshot_never_reacquire_head(repo: Repo) -> None:
    service, client = service_for(mixed_source(repo, ["one", "two"]))
    opened = preview(service)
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


def test_captured_region_locator_cannot_be_removed(
    repo: Repo,
) -> None:
    service, client = service_for(mixed_source(repo, ["one", "two"]))
    opened = preview(service)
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


def test_default_open_selects_first_region_and_preserves_captured_location(
    repo: Repo,
) -> None:
    service, client = service_for(mixed_source(repo, [None, "second"]))
    opened = preview(service)
    assert opened.state["source"]["region"] == 1
    assert "id" not in opened.state["source"]
    assert parse_document(opened.region.encode()).id is None
    assert opened.root == "src"
    calls = client.calls
    renamed = op(service, opened, "identifier", text="first")
    restored = op(service, renamed, "restore")
    assert restored.state["source"] == opened.state["source"]
    assert restored.state["baseline"] == opened.state["baseline"]
    assert parse_document(restored.region.encode()).id == "first"
    assert client.calls == calls


@pytest.mark.parametrize("locator", [0, -1, "1", True])
def test_captured_locator_requires_a_positive_integer(
    repo: Repo, locator: object
) -> None:
    service, _ = service_for(mixed_source(repo, ["one", "two"]))
    body = request_body(preview(service))
    body["region"] = locator
    with pytest.raises(PreviewError) as failure:
        parse_op_request(body)
    assert failure.value.code == "invalid_state"


@pytest.mark.parametrize("identities", [[None, "other"], ["same", "same"]])
def test_fallback_notice_is_opening_only(
    repo: Repo, identities: list[str | None]
) -> None:
    service, _ = service_for(mixed_source(repo, identities))
    opened = preview(service)
    assert opened.opening_notice
    assert opened.to_dict(None)["opening_notice"] == opened.opening_notice
    assert "opening_notice" not in opened.state
    assert op(service, opened, "restore").opening_notice is None
    assert op(service, opened, "annotate", "", "updated").opening_notice is None


def test_explicit_selection_has_no_fallback_notice(repo: Repo) -> None:
    service, _ = service_for(mixed_source(repo, ["one", "two"]))
    assert preview(service, id="two").opening_notice is None


def test_explicit_selection_reports_identity_warnings_without_fallback(
    repo: Repo,
) -> None:
    service, _ = service_for(mixed_source(repo, ["target", "other", "other"]))
    opened = preview(service, id="target")
    assert opened.opening_notice == " ".join(opened.warnings)
    assert op(service, opened, "restore").opening_notice is None


def test_valid_but_replaced_baseline_cannot_rebind_captured_region(repo: Repo) -> None:
    service, client = service_for(mixed_source(repo, [uuid4().hex, uuid4().hex]))
    opened = preview(service)
    body = request_body(opened)
    document = parse_document(base64.b64decode(body["state"]["baseline"]))
    changed = replace(document, tree=replace(document.tree, annotation=uuid4().hex))
    body["state"]["baseline"] = base64.b64encode(
        render_region(changed).encode()
    ).decode()
    calls = client.calls
    with pytest.raises(PreviewError) as failure:
        asyncio.run(service.apply(parse_op_request(body)))
    assert failure.value.code == "invalid_state"
    assert failure.value.status == 400
    assert client.calls == calls
    assert op(service, opened, "restore").region == opened.region


def test_assignment_with_unreadable_sibling_preserves_anonymous_draft(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import document_regions

    service, client = service_for(mixed_source(repo, [None, uuid4().hex], unknown=2))
    opened = preview(service)
    generated = []

    def random_bits(count: int) -> int:
        generated.append(count)
        return 0

    monkeypatch.setattr(document_regions.secrets, "randbits", random_bits)
    calls = client.calls
    with pytest.raises(PreviewError) as failure:
        op(service, opened, "toggle_identifier")
    assert failure.value.code == "invalid_op"
    assert generated  # A candidate alone cannot establish destination uniqueness.
    assert client.calls == calls
    restored = op(service, opened, "restore")
    assert restored.state == opened.state
    assert parse_document(restored.region.encode()).id is None


@pytest.mark.parametrize("anonymous", [False, True])
def test_single_region_can_be_named_without_a_captured_locator(
    repo: Repo, anonymous: bool
) -> None:
    identity = None if anonymous else uuid4().hex
    service, client = service_for(mixed_source(repo, [identity]))
    opened = preview(service)
    assert "region" not in opened.state["source"]
    replacement = uuid4().hex
    calls = client.calls
    renamed = op(service, opened, "identifier", text=replacement)
    assert parse_document(renamed.region.encode()).id == replacement
    assert renamed.state["source"] == opened.state["source"]
    assert renamed.state["baseline"] == opened.state["baseline"]
    assert op(service, renamed, "restore").region == renamed.region
    assert op(service, renamed, "reset").region == opened.region
    assert client.calls == calls


def test_fresh_anonymous_creation_assigns_identity_without_source_document(
    repo: Repo,
) -> None:
    service, client = service_for(mixed_source(repo, [uuid4().hex]))
    opened = asyncio.run(
        service.preview(
            parse_preview_body({"url": "o/r", "document": "", "no_id": True})
        )
    )
    assert opened.state["baseline"] is None
    calls = client.calls
    assigned = op(service, opened, "toggle_identifier")
    assert parse_document(assigned.region.encode()).id is not None
    assert assigned.state["source"] == opened.state["source"]
    assert op(service, assigned, "restore").region == assigned.region
    assert parse_document(op(service, assigned, "reset").region.encode()).id is None
    assert client.calls == calls


@pytest.mark.parametrize("multiple", [False, True])
def test_provenance_requires_locators_only_for_multi_region_documents(
    repo: Repo, multiple: bool
) -> None:
    from treestamp.artifacts import parse_artifact
    from treestamp_web.source_selection import record_region_provenance

    identities = [uuid4().hex for _ in range(2 if multiple else 1)]
    service, _ = service_for(mixed_source(repo, identities))
    opened = preview(service)
    retained = service._snapshots.get(opened.repository.at(opened.commit))
    assert retained is not None
    other_document = uuid4().hex
    snapshot = replace(retained, region_documents={other_document})
    artifact = parse_artifact((repo.path / opened.document).read_bytes())
    record_region_provenance(snapshot, opened.document, artifact)
    expected = {other_document, opened.document} if multiple else {other_document}
    assert snapshot.region_documents == expected
