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
from treestamp.model import Node, Settings  # noqa: E402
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
        render_region(replace(documents[0], id=None)) + render_region(documents[1]),
        encoding="utf-8",
    )
    (fixture.path / "duplicate.md").write_text(
        render_region(documents[0])
        + render_region(replace(documents[1], id="overview")),
        encoding="utf-8",
    )
    (fixture.path / "damaged.md").write_text(
        render_region(documents[0])
        + render_region(documents[1]).replace("./", "invalid root", 1),
        encoding="utf-8",
    )
    stale = replace(
        documents[0],
        tree=replace(
            documents[0].tree,
            children=(
                *documents[0].tree.children,
                Node("gone.py", "gone.py", "file", annotation="Keep this note"),
            ),
        ),
    )
    (fixture.path / "transfer.md").write_text(
        render_region(stale) + render_region(documents[1]), encoding="utf-8"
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
    open_metadata(page)
    expect(page.locator("#tree-id")).to_have_text(identity)
    assert captured(page)["source"]["id"] == identity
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


def test_source_browser_loads_first_or_requested_id_and_preserves_draft_on_error(
    page: Page, named_service: str
) -> None:
    page.goto(named_service + "/")
    page.locator("#entry-url").fill("fixture/repo")
    page.locator("#entry-browse").click()
    page.locator('#source-browser [data-path="multiple.md"]').click()
    page.locator("#source-load").click()
    page.locator("#opening-dialog button").click()
    expect(page.locator("#rows .row").first).to_be_visible()
    assert captured(page)["source"]["id"] == "overview"
    draft = page.evaluate("localStorage.getItem('treestamp.current-draft')")

    page.locator(".wordmark").click()
    page.locator("#entry-url").fill("fixture/repo")
    page.locator("#entry-browse").click()
    page.locator('#source-browser [data-path="duplicate.md"]').click()
    page.locator("#source-id-options > summary").click()
    page.locator("#source-id").fill("overview")
    page.locator("#source-load").click()
    expect(page.locator("#reload-error")).to_be_visible()
    assert page.evaluate("localStorage.getItem('treestamp.current-draft')") == draft

    page.locator('#source-browser [data-path="multiple.md"]').click()
    page.locator("#source-id").fill("details")
    page.locator("#source-load").click()
    expect(page.locator("#rows .row").first).to_be_visible()
    assert captured(page)["source"]["id"] == "details"
    assert captured(page)["source"]["root"] == "docs"
    expect(page.locator("#tree-id")).to_have_text("details")


def test_source_browser_creates_named_draft_and_rejects_invalid_id(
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
    expect(page.locator("#tree-id")).to_have_text("Fresh-tree_2")


def test_anonymous_first_region_retains_location_through_assignment_and_reload(
    page: Page, named_service: str
) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{named_service}/fixture/repo?document=mixed.md")
    page.locator("#opening-dialog button").click()
    expect(page.locator("#workspace")).to_be_visible()
    state = captured(page)
    assert state["source"]["region"] == 1
    assert state.get("draft_id", state["source"].get("id")) is None
    open_metadata(page)
    expect(page.locator("#change-id")).to_be_disabled()
    toggle_inclusion(page, included=True)
    expect(page.locator("#tree-id")).to_have_text(re.compile(r"tree-[a-z2-7]{4}"))
    assigned = captured(page)["draft_id"]
    toggle_inclusion(page, included=False)
    expect(page.locator("#tree-id")).to_have_text(assigned)
    page.reload()
    open_metadata(page)
    expect(page.locator("#change-id")).to_be_disabled()
    expect(page.locator("#tree-id")).to_have_text(assigned)
    toggle_inclusion(page, included=True)
    expect(page.locator("#tree-id")).to_have_text(assigned)
    assert captured(page)["source"] == state["source"]
    assert "id=" not in urlsplit(page.url).query
    page.reload()
    expect(page.locator("#workspace")).to_be_visible()
    assert captured(page)["source"] == state["source"]
    assert captured(page)["draft_id"] == assigned


def test_first_region_load_ignores_damaged_sibling(
    page: Page, named_service: str
) -> None:
    page.goto(f"{named_service}/fixture/repo?document=damaged.md")
    page.locator("#opening-dialog button").click()
    expect(page.locator("#workspace")).to_be_visible()
    assert captured(page)["source"]["id"] == "overview"


def open_metadata(page: Page) -> None:
    page.wait_for_function("() => location.hash.startsWith('#s=')")
    expect(page.locator("#rows .row").first).to_be_visible()
    if (
        page.locator(".settings-open").is_visible()
        and not page.locator("#settings").is_visible()
    ):
        page.locator(".settings-open").click()


def toggle_inclusion(page: Page, *, included: bool) -> None:
    with page.expect_response("**/api/op") as response:
        page.locator("#include-id").set_checked(included)
    assert response.value.ok
    expect(page.locator("#include-id")).to_be_enabled()
    if included:
        expect(page.locator("#include-id")).to_be_checked()
    else:
        expect(page.locator("#include-id")).not_to_be_checked()


def open_id_dialog(page: Page) -> None:
    open_metadata(page)
    page.locator("#change-id").click()
    expect(page.locator("#draft-id")).to_be_focused()


def test_loaded_identity_can_be_renamed_excluded_discarded_and_exported(
    page: Page, named_service: str
) -> None:
    page.goto(f"{named_service}/fixture/repo?document=multiple.md&id=overview")
    expect(page.locator("#workspace")).to_be_visible()
    source = captured(page)["source"]
    open_id_dialog(page)
    page.locator("#draft-id").fill("details")
    page.locator("#draft-id-apply").click()
    expect(page.locator("#draft-id-error")).to_be_focused()
    expect(page.locator("#tree-id")).to_have_text("overview")
    assert captured(page)["source"] == source
    page.locator("#draft-id").fill("renamed_" + "x" * 80)
    page.locator("#draft-id-apply").click()
    expect(page.locator("#tree-id")).to_contain_text("renamed_")
    assert captured(page)["source"] == source
    renamed = captured(page)["draft_id"]
    assert renamed.startswith("renamed_")
    assert "renamed_" not in urlsplit(page.url).query
    page.reload()
    open_metadata(page)
    expect(page.locator("#tree-id")).to_contain_text("renamed_")
    open_metadata(page)
    toggle_inclusion(page, included=False)
    expect(page.locator("#change-id")).to_be_disabled()
    expect(page.locator("#tree-id")).to_have_text(renamed)
    assert captured(page)["draft_id"] == renamed
    assert captured(page)["include_id"] is False
    page.reload()
    open_metadata(page)
    expect(page.locator("#include-id")).not_to_be_checked()
    expect(page.locator("#tree-id")).to_have_text(renamed)
    page.locator("#tab-stamp").click()
    page.locator("#output-format").select_option("svg")
    expect(page.locator("#svg-download")).to_be_enabled()
    with page.expect_download() as download:
        page.locator("#svg-download").click()
    assert parse_svg(download.value.path().read_bytes()).document.id is None
    page.locator("#tab-editor").click()
    open_metadata(page)
    toggle_inclusion(page, included=True)
    expect(page.locator("#tree-id")).to_have_text(renamed)
    page.locator("#tab-stamp").click()
    page.locator("#output-format").select_option("svg")
    expect(page.locator("#svg-download")).to_be_enabled()
    with page.expect_download() as download:
        page.locator("#svg-download").click()
    assert parse_svg(download.value.path().read_bytes()).document.id == renamed
    page.locator("#tab-editor").click()
    open_metadata(page)
    page.locator("#reset-tree").click()
    page.locator("#reset-confirm").click()
    expect(page.locator("#reset-dialog")).to_be_hidden()
    expect(page.locator("#tree-id")).to_have_text("overview")
    expect(page.locator("#include-id")).to_be_checked()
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
    expect(page.locator("#change-id")).to_be_disabled()
    page.locator("#include-id").check()
    expect(page.locator("#tree-id")).to_have_text(re.compile(r"tree-[a-z2-7]{4}"))


@pytest.mark.parametrize("width", [390, 1280])
def test_id_dialog_validates_and_cancels_without_mutating_metadata(
    page: Page, named_service: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{named_service}/fixture/repo?document=multiple.md&id=overview")
    expect(page.locator("#workspace")).to_be_visible()
    before = captured(page)
    operations = []
    page.on(
        "request",
        lambda request: (
            operations.append(request) if request.url.endswith("/api/op") else None
        ),
    )
    open_id_dialog(page)
    for invalid in ("", "has spaces", "é"):
        page.locator("#draft-id").fill(invalid)
        page.locator("#draft-id-apply").click()
        expect(page.locator("#draft-id-error")).to_be_focused()
        expect(page.locator("#draft-id")).to_have_attribute("aria-invalid", "true")
    page.locator("#draft-id").fill("uncommitted")
    page.keyboard.press("Escape")
    expect(page.locator("#id-dialog")).to_be_hidden()
    expect(page.locator("#change-id")).to_be_focused()
    expect(page.locator("#tree-id")).to_have_text("overview")
    assert captured(page) == before and not operations
    page.locator("#change-id").click()
    expect(page.locator("#draft-id")).to_have_value("overview")
    page.locator("#draft-id-cancel").click()
    expect(page.locator("#change-id")).to_be_focused()
    assert not operations


def test_include_id_failure_rolls_back_and_reinclusion_retains_id(
    page: Page, named_service: str
) -> None:
    page.goto(f"{named_service}/fixture/repo?document=multiple.md&id=overview")
    expect(page.locator("#workspace")).to_be_visible()
    source = captured(page)["source"]
    open_metadata(page)
    pending = []
    page.route("**/api/op", lambda route: pending.append(route))
    with page.expect_request("**/api/op"):
        page.locator("#include-id").uncheck()
    expect(page.locator("#include-id")).to_be_disabled()
    expect(page.locator("#change-id")).to_be_disabled()
    pending[0].fulfill(status=503, json={"error": {"message": "Try again"}})
    expect(page.locator("#include-id")).to_be_checked()
    expect(page.locator("#change-id")).to_be_enabled()
    expect(page.locator("#tree-id")).to_have_text("overview")
    page.unroute("**/api/op")
    toggle_inclusion(page, included=False)
    expect(page.locator("#tree-id")).to_have_text("overview")
    toggle_inclusion(page, included=True)
    expect(page.locator("#tree-id")).to_have_text("overview")
    assert captured(page)["source"] == source


def test_id_dialog_locks_cancellation_during_save_and_focuses_server_error(
    page: Page, named_service: str
) -> None:
    page.goto(f"{named_service}/fixture/repo?document=multiple.md&id=overview")
    expect(page.locator("#workspace")).to_be_visible()
    open_id_dialog(page)
    pending = []
    page.route("**/api/op", lambda route: pending.append(route))
    page.locator("#draft-id").fill("replacement")
    with page.expect_request("**/api/op"):
        page.locator("#draft-id-apply").click()
    expect(page.locator("#draft-id-cancel")).to_be_disabled()
    expect(page.locator("#draft-id-apply")).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.locator("#id-dialog")).to_be_visible()
    pending[0].fulfill(status=503, json={"error": {"message": "Try again"}})
    expect(page.locator("#draft-id-error")).to_be_focused()
    expect(page.locator("#draft-id")).to_have_value("replacement")
    expect(page.locator("#draft-id-cancel")).to_be_enabled()
    page.locator("#draft-id-cancel").click()
    expect(page.locator("#tree-id")).to_have_text("overview")


def test_id_dialog_resize_keeps_desktop_settings_out_of_top_layer(
    page: Page, named_service: str
) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{named_service}/fixture/repo?document=multiple.md&id=overview")
    expect(page.locator("#workspace")).to_be_visible()
    open_id_dialog(page)
    page.set_viewport_size({"width": 1280, "height": 844})
    page.locator("#draft-id-cancel").click()
    expect(page.locator("#change-id")).to_be_focused()
    assert not page.locator("#settings").evaluate(
        "panel => panel.matches(':popover-open')"
    )
