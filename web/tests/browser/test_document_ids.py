"""Source IDs survive browser selection, curation, export, and return visits."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import replace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Page, expect  # noqa: E402

from treestamp.document import Document, render_region  # noqa: E402
from treestamp.gitio import capture_snapshot  # noqa: E402
from treestamp.model import Settings  # noqa: E402
from treestamp.session import TreeSession  # noqa: E402
from treestamp.svg import SvgAppearance, parse_svg, render_svg  # noqa: E402

from .conftest import _build_fixture, _git  # noqa: E402
from .conftest import service as start_service

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def named_service(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    fixture = _build_fixture(tmp_path_factory.mktemp("named-browser") / "repo")
    (fixture.path / "multiple.md").write_text("", encoding="utf-8")
    (fixture.path / "named.svg").write_text("", encoding="utf-8")
    _git(fixture.path, "add", ".")
    documents = []
    for identity, root in (("overview", "."), ("details", "docs")):
        settings = Settings(root=root, style="ascii-plus", align_annotations=True)
        session = TreeSession(capture_snapshot(fixture.path / root).tree, settings)
        session.set_annotation("", f"Notes for {identity}")
        documents.append(Document(session.printed_tree(), settings, id=identity))
    (fixture.path / "multiple.md").write_text(
        "# Overview\n"
        + render_region(documents[0])
        + "\n# Details\n"
        + render_region(documents[1]),
        encoding="utf-8",
    )
    (fixture.path / "named.svg").write_text(
        render_svg(documents[0], SvgAppearance(icons=True)), encoding="utf-8"
    )
    (fixture.path / "mixed.md").write_text(
        render_region(documents[0]) + render_region(replace(documents[1], id=None)),
        encoding="utf-8",
    )
    (fixture.path / "damaged.md").write_text(
        render_region(documents[0])
        + render_region(documents[1]).replace("./", "invalid root", 1),
        encoding="utf-8",
    )
    _git(fixture.path, "add", ".")
    _git(fixture.path, "commit", "-qm", "named treestamps")
    yield from start_service.__wrapped__(fixture)


def captured(page: Page) -> dict:
    page.wait_for_function("() => location.hash.startsWith('#s=')")
    encoded = urlsplit(page.url).fragment.removeprefix("s=")
    return json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))


@pytest.mark.parametrize("source", ["multiple.md", "named.svg"])
def test_named_source_retains_id_during_reset_export_and_reload(
    page: Page, named_service: str, source: str
) -> None:
    identity = "overview"
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{named_service}/fixture/repo?document={source}&id={identity}")
    expect(page.locator("#rows .row").first).to_be_visible()
    expect(page.locator("#tree-document")).to_contain_text(identity)
    assert captured(page)["source"]["id"] == identity
    page.locator(".settings-open").click()
    with page.expect_response("**/api/op") as edited:
        page.locator("#align_annotations").uncheck()
    assert edited.value.request.post_data_json["id"] == identity
    assert edited.value.json()["state"]["source"]["id"] == identity
    page.locator("#reset-tree").click()
    page.locator("#reset-confirm").click()
    expect(page.locator("#reset-dialog")).to_be_hidden()
    page.locator("#tab-stamp").click()
    page.locator("#output-format").select_option("svg")
    expect(page.locator("#svg-download")).to_be_enabled()
    with page.expect_download() as download:
        page.locator("#svg-download").click()
    assert parse_svg(download.value.path().read_bytes()).document.id == identity
    address = page.url
    page.reload()
    expect(page.locator("#rows .row").first).to_be_visible()
    assert captured(page)["source"]["id"] == identity
    assert page.url == address


def test_failed_ambiguous_load_keeps_named_session_then_picker_selects_id(
    page: Page, named_service: str
) -> None:
    page.goto(f"{named_service}/fixture/repo?document=multiple.md&id=overview")
    expect(page.locator("#rows .row").first).to_be_visible()
    address = page.url
    draft = page.evaluate("localStorage.getItem('treestamp.current-draft')")
    page.locator(".wordmark").click()
    page.locator("#entry-url").fill("fixture/repo")
    page.locator("#entry-browse").click()
    page.locator('#source-browser [data-path="multiple.md"]').click()
    page.locator("#source-load").click()
    expect(page.locator("#region-picker")).to_be_visible()
    expect(page.locator("#region-open")).to_be_disabled()
    assert page.evaluate("localStorage.getItem('treestamp.current-draft')") == draft
    page.locator("#region-picker-back").click()
    page.locator("#entry-change-repo").click()
    page.locator("#entry-return-welcome").click()
    expect(page.locator("#rows .row").first).to_be_visible()
    assert page.url == address
    assert captured(page)["source"]["id"] == "overview"

    page.locator(".wordmark").click()
    page.locator("#entry-url").fill("fixture/repo")
    page.locator("#entry-browse").click()
    page.locator('#source-browser [data-path="multiple.md"]').click()
    page.locator("#source-id-options > summary").click()
    page.locator("#source-id").fill("details")
    page.locator("#source-load").click()
    expect(page.locator("#rows .row").first).to_be_visible()
    assert captured(page)["source"]["id"] == "details"
    assert captured(page)["source"]["root"] == "docs"
    expect(page.locator("#tree-document")).to_contain_text("details")


def test_picker_creates_named_draft_and_rejects_invalid_id(
    page: Page, named_service: str
) -> None:
    page.goto(named_service + "/")
    page.locator("#entry-url").fill("fixture/repo")
    page.locator("#entry-browse").click()
    page.locator("#source-id-options > summary").click()
    page.locator("#source-id").fill("invalid ID")
    page.locator("#source-create").click()
    expect(page.locator("#reload-error")).to_be_visible()
    expect(page.locator("#source-id")).to_be_focused()
    page.locator("#source-id").fill("Fresh-tree_2")
    page.locator("#source-create").click()
    expect(page.locator("#rows .row").first).to_be_visible()
    state = captured(page)
    assert state["source"]["id"] == "Fresh-tree_2"
    assert state["source"]["document"] == "" and state["baseline"] is None
    expect(page.locator("#tree-document")).to_contain_text("Fresh-tree_2")


@pytest.mark.parametrize("width", [390, 1280])
def test_ambiguous_startup_requires_stored_preview_then_explicit_open(
    page: Page, named_service: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{named_service}/fixture/repo?document=mixed.md")
    expect(page.locator("#region-picker")).to_be_visible()
    expect(page.locator('#region-candidates [aria-pressed="true"]')).to_have_count(0)
    expect(page.locator("#region-open")).to_be_disabled()
    page.locator('#region-candidates [data-region="2"]').click()
    expect(page.locator("#region-preview")).to_contain_text("Notes for details")
    assert page.evaluate("localStorage.getItem('treestamp.current-draft')") is None
    if width < 768:
        expect(page.locator("#region-preview")).to_be_hidden()
        page.locator("#region-preview-action").click()
        expect(page.locator("#region-preview")).to_be_visible()
        page.locator("#region-picker-back").click()
        expect(page.locator('#region-candidates [data-region="2"]')).to_have_attribute(
            "aria-pressed", "true"
        )
        page.locator("#region-preview-action").click()
    with page.expect_request("**/api/preview") as request:
        page.locator("#region-open").click()
    body = request.value.post_data_json
    assert body["region"] == 2 and len(body["ref"]) == 40
    assert "id" not in body
    expect(page.locator("#workspace")).to_be_visible()
    state = captured(page)
    assert state["source"]["region"] == 2 and state["source"]["root"] == "docs"
    assert state.get("draft_id", state["source"].get("id")) is None
    page.reload()
    expect(page.locator("#workspace")).to_be_visible()
    assert captured(page)["source"]["region"] == 2


def test_damaged_candidate_remains_visible_without_partial_import(
    page: Page, named_service: str
) -> None:
    page.goto(f"{named_service}/fixture/repo?document=damaged.md")
    page.locator('#region-candidates [data-region="2"]').click()
    expect(page.locator(".region-candidate-error")).to_be_visible()
    expect(page.locator("#region-open")).to_be_disabled()
    expect(page.locator("#workspace")).to_be_hidden()
    page.locator('#region-candidates [data-region="1"]').click()
    page.locator("#region-open").click()
    expect(page.locator("#workspace")).to_be_visible()


def open_metadata(page: Page) -> None:
    if page.locator(".settings-open").is_visible():
        page.locator(".settings-open").click()
    if not page.locator("#editor-id-options[open]").count():
        page.locator("#editor-id-options > summary").click()


def test_loaded_identity_can_be_renamed_cleared_discarded_and_exported(
    page: Page, named_service: str
) -> None:
    page.goto(f"{named_service}/fixture/repo?document=multiple.md&id=overview")
    expect(page.locator("#workspace")).to_be_visible()
    source = captured(page)["source"]
    open_metadata(page)
    page.locator("#draft-id").fill("details")
    page.locator("#draft-id-apply").click()
    expect(page.locator("#draft-id")).to_have_value("overview")
    assert captured(page)["source"] == source
    page.locator("#draft-id").fill("renamed_" + "x" * 80)
    page.locator("#draft-id-apply").click()
    expect(page.locator("#tree-document")).to_contain_text("renamed_")
    assert captured(page)["source"] == source
    assert captured(page)["draft_id"].startswith("renamed_")
    assert "renamed_" not in urlsplit(page.url).query
    page.reload()
    expect(page.locator("#tree-document")).to_contain_text("renamed_")
    open_metadata(page)
    page.locator("#draft-id").fill("")
    page.locator("#draft-id-apply").click()
    expect(page.locator("#draft-id-assign")).to_be_visible()
    assert captured(page)["draft_id"] is None
    page.locator("#tab-stamp").click()
    page.locator("#output-format").select_option("svg")
    expect(page.locator("#svg-download")).to_be_enabled()
    with page.expect_download() as download:
        page.locator("#svg-download").click()
    assert parse_svg(download.value.path().read_bytes()).document.id is None
    page.locator("#tab-editor").click()
    open_metadata(page)
    page.locator("#reset-tree").click()
    page.locator("#reset-confirm").click()
    expect(page.locator("#reset-dialog")).to_be_hidden()
    expect(page.locator("#draft-id")).to_have_value("overview")
    assert captured(page)["source"] == source


def test_creation_retry_reuses_generated_id_and_anonymous_assignment_is_explicit(
    page: Page, named_service: str
) -> None:
    page.goto(named_service + "/")
    page.locator("#entry-url").fill("fixture/repo")
    calls = []

    def fail_once(route):
        calls.append(route.request.post_data_json)
        if len(calls) == 1:
            route.fulfill(status=503, json={"error": {"code": "unavailable"}})
        else:
            route.continue_()

    page.route("**/api/preview", fail_once)
    page.locator("#entry-create").click()
    expect(page.locator("#entry-error")).to_be_visible()
    page.locator("#entry-create").click()
    expect(page.locator("#workspace")).to_be_visible()
    assert calls[0]["id"] == calls[1]["id"]
    assert len(calls[0]["id"]) == len("tree-") + 4 and calls[0]["id"].startswith(
        "tree-"
    )
    page.unroute("**/api/preview", fail_once)
    page.locator(".wordmark").click()
    page.locator("#entry-url").fill("fixture/repo")
    page.locator("#entry-browse").click()
    page.locator("#source-id-options > summary").click()
    page.locator("#source-no-id").check()
    page.locator("#source-create").click()
    expect(page.locator("#workspace")).to_be_visible()
    assert captured(page).get("draft_id", captured(page)["source"].get("id")) is None
    open_metadata(page)
    page.locator("#draft-id-assign").click()
    expect(page.locator("#draft-id")).to_have_value(re.compile(r"tree-[a-z2-7]{4}"))


@pytest.mark.parametrize("width", [390, 1280])
def test_picker_long_duplicate_ids_keep_context_and_preview_limit_visible(
    page: Page, named_service: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    identifier = "x" * 2000

    def catalog(route):
        response = route.fetch()
        body = response.json()
        for candidate in body["error"]["candidates"]:
            candidate["id"] = identifier
            candidate["identity_known"] = True
            candidate["preview"] = ""
            candidate["preview_truncated"] = True
        route.fulfill(response=response, json=body)

    page.route("**/api/preview*", catalog)
    page.goto(f"{named_service}/fixture/repo?document=mixed.md")
    button = page.locator('#region-candidates [data-region="1"]')
    expect(button.locator("strong")).to_have_attribute("title", identifier)
    expect(button).to_contain_text("Duplicate ID")
    assert (
        button.locator("strong").bounding_box()["height"]
        < button.bounding_box()["height"]
    )
    button.click()
    if width < 768:
        page.locator("#region-preview-action").click()
    expect(page.locator("#region-preview")).to_contain_text("preview limit")
    expect(page.locator("#region-open")).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
