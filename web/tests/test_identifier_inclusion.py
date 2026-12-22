"""ID inclusion is independent of the retained editable identifier."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from treestamp import document_regions
from treestamp.document import parse_document
from treestamp.svg import parse_svg
from treestamp_web.export import export_svg
from treestamp_web.preview import Envelope, PreviewError

from .conftest import Repo
from .test_preview import op, preview, service_for
from .test_region_selection import mixed_source


@pytest.mark.parametrize("fresh", [False, True])
def test_toggle_retains_identifier_through_edits_restore_and_reset(
    repo: Repo, fresh: bool
) -> None:
    service, _ = service_for(mixed_source(repo, ["opening", "sibling"]))
    opened = preview(service, document="") if fresh else preview(service)
    identifier = parse_document(opened.region.encode()).id
    assert identifier is not None
    disabled = op(service, opened, "toggle_identifier")
    decoded = Envelope.from_dict(disabled.state)
    assert decoded.draft_id == identifier and not decoded.include_id
    assert parse_document(disabled.region.encode()).id is None
    assert disabled.state["source"] == opened.state["source"]
    assert disabled.state["baseline"] == opened.state["baseline"]
    assert disabled.permalink(None) == opened.permalink(None)
    edited = op(service, disabled, "annotate", text="Retained while anonymous")
    restored = op(service, edited, "restore")
    assert restored.state == edited.state
    assert Envelope.from_dict(restored.state).draft_id == identifier
    assert parse_document(restored.region.encode()).id is None
    enabled = op(service, restored, "toggle_identifier")
    assert parse_document(enabled.region.encode()).id == identifier
    reset = op(service, disabled, "reset")
    assert reset.region == opened.region
    assert Envelope.from_dict(reset.state).include_id
    variants = export_svg(
        {
            "region": disabled.region,
            "text_style": disabled.settings.style,
            "show_counts": disabled.settings.show_counts,
            "style": "continuous",
        }
    )
    assert all(parse_svg(svg.encode()).document.id is None for svg in variants.values())


def test_anonymous_draft_generates_only_on_first_enable(
    repo: Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _ = service_for(mixed_source(repo, [None, "sibling"]))
    opened = preview(service)
    calls = []

    def random_bits(count: int) -> int:
        calls.append(count)
        return 1

    monkeypatch.setattr(document_regions.secrets, "randbits", random_bits)
    enabled = op(service, opened, "toggle_identifier")
    identifier = parse_document(enabled.region.encode()).id
    assert identifier is not None and len(calls) == 1
    disabled = op(service, enabled, "toggle_identifier")
    restored = op(service, disabled, "restore")
    enabled_again = op(service, restored, "toggle_identifier")
    assert parse_document(enabled_again.region.encode()).id == identifier
    assert len(calls) == 1
    reset = op(service, enabled_again, "reset")
    assert parse_document(reset.region.encode()).id is None
    assert Envelope.from_dict(reset.state).draft_id is None


def test_enable_validates_retained_renamed_id_without_mutating_disabled_draft(
    repo: Repo,
) -> None:
    service, _ = service_for(mixed_source(repo, ["opening", "sibling"]))
    opened = preview(service)
    disabled = op(service, opened, "toggle_identifier")
    retained = replace(
        disabled, state={**disabled.state, "draft_id": "sibling", "include_id": False}
    )
    restored = op(service, retained, "restore")
    original = deepcopy(restored.state)
    with pytest.raises(PreviewError):
        op(service, restored, "toggle_identifier")
    assert restored.state == original
    assert parse_document(restored.region.encode()).id is None
    renamed = op(service, restored, "identifier", text="available")
    assert parse_document(renamed.region.encode()).id == "available"


def test_unchanged_duplicate_opening_id_can_be_toggled_without_renaming(
    repo: Repo,
) -> None:
    service, _ = service_for(mixed_source(repo, ["copied", "copied"]))
    opened = preview(service)
    enabled = op(service, op(service, opened, "toggle_identifier"), "toggle_identifier")
    assert enabled.region == opened.region
    assert not enabled.dirty


@pytest.mark.parametrize("value", [None, 0, 1, "false", {}])
def test_inclusion_state_requires_a_boolean(repo: Repo, value: object) -> None:
    service, _ = service_for(mixed_source(repo, ["opening"]))
    opened = preview(service)
    with pytest.raises(PreviewError):
        Envelope.from_dict({**opened.state, "include_id": value})


def test_enabled_inclusion_requires_an_identifier(repo: Repo) -> None:
    service, _ = service_for(mixed_source(repo, [None]))
    opened = preview(service)
    with pytest.raises(PreviewError):
        Envelope.from_dict({**opened.state, "include_id": True})
