"""Opening notices use native dismissal and precede optional note transfer."""

import pytest
from playwright.sync_api import Page, expect

from .test_document_ids import named_service as named_service

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("dismissal", ["close", "escape", "backdrop"])
def test_fallback_notice_dismissal_and_no_repeat(
    page: Page, named_service: str, dismissal: str
) -> None:
    page.goto(f"{named_service}/fixture/repo?document=duplicate.md")
    dialog = page.locator("#opening-dialog")
    expect(dialog).to_be_visible()
    expect(dialog.locator("button")).to_be_focused()
    expect(page.locator("#opening-message")).not_to_be_empty()
    if dismissal == "close":
        dialog.locator("button").click()
    elif dismissal == "escape":
        page.keyboard.press("Escape")
    else:
        page.mouse.click(1, 1)
    expect(dialog).to_be_hidden()
    expect(page.locator("#rows .row").first).to_be_visible()
    page.locator("#rows .row").first.focus()
    page.locator("#row-note").click()
    page.locator("#note-text").fill("changed")
    page.locator("#note-save").click()
    expect(dialog).to_be_hidden()
    page.reload()
    expect(page.locator("#rows .row").first).to_be_visible()
    expect(dialog).to_be_hidden()


def test_explicit_selection_does_not_show_fallback_notice(
    page: Page, named_service: str
) -> None:
    page.goto(f"{named_service}/fixture/repo?document=multiple.md&id=details")
    expect(page.locator("#rows .row").first).to_be_visible()
    expect(page.locator("#opening-dialog")).to_be_hidden()


def test_opening_notice_precedes_note_transfer(page: Page, named_service: str) -> None:
    page.goto(f"{named_service}/fixture/repo?document=transfer.md")
    expect(page.locator("#opening-dialog")).to_be_visible()
    expect(page.locator("#placement-dialog")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(page.locator("#opening-dialog")).to_be_hidden()
    expect(page.locator("#placement-dialog")).to_be_visible()
    expect(page.locator("dialog[open]")).to_have_count(1)
