"""Editor note columns follow accepted presentation settings and visible rows."""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import Page, expect  # noqa: E402

pytestmark = pytest.mark.browser


def set_alignment(page: Page, enabled: bool) -> None:
    if page.locator(".settings-open").is_visible():
        page.locator(".settings-open").click()
    page.locator("#align_annotations").set_checked(enabled)
    expect(page.locator("#rows")).to_have_attribute("aria-busy", "false")
    if page.locator("#settings:popover-open").count():
        page.locator('#settings [popovertargetaction="hide"]').click()


def assert_aligned(page: Page) -> None:
    page.wait_for_function("""() => {
        const notes = [...document.querySelectorAll('#rows .note')];
        return notes.length > 1 && notes.every(note =>
            Math.abs(note.getBoundingClientRect().left - notes[0].getBoundingClientRect().left) < 1);
    }""")
    bounds = page.locator("#rows .row").evaluate_all("""rows => ({
        head: Math.max(...rows.map(row => row.querySelector('.row-head').getBoundingClientRect().right)),
        note: rows.find(row => row.querySelector('.note')).querySelector('.note').getBoundingClientRect().left,
    })""")
    assert bounds["note"] > bounds["head"]
    assert page.locator("#rows .row").first.evaluate(
        "node => node.clientWidth >= node.closest('.tree-scroll').clientWidth"
    )


@pytest.mark.parametrize("width", [390, 1280])
def test_editor_annotation_column_tracks_visible_heads_and_saved_setting(
    page: Page, service: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{service}/fixture/repo?root=.")
    expect(page.locator("#rows .row")).to_have_count(9)
    page.evaluate("document.fonts.ready")
    for path in ("", "docs", "src/app.py"):
        row = page.locator(f'#rows .row[data-path="{path}"]')
        row.focus()
        page.locator("#row-note").click()
        page.locator("#note-text").fill(f"Note for {path or 'root'}")
        page.locator("#note-save").click()
        expect(row.locator(".note")).to_be_visible()
    notes = page.locator("#rows .note")
    before = notes.evaluate_all(
        "nodes => nodes.map(node => node.getBoundingClientRect().left)"
    )
    assert max(before) - min(before) > 1
    set_alignment(page, True)
    assert_aligned(page)
    page.locator('#rows .row[data-path="src"] .fold').click()
    expect(notes).to_have_count(2)
    assert_aligned(page)
    page.reload()
    expect(notes).to_have_count(2)
    assert_aligned(page)
    page.locator('#rows .row[data-path="src"] .fold').click()
    expect(notes).to_have_count(3)
    assert_aligned(page)
    page.locator("#tui-mode").click()
    root = page.locator('#rows .row[data-path=""]')
    root.focus()
    root.press("ArrowDown")
    expect(page.locator('#rows .row[data-selected="true"]')).not_to_have_attribute(
        "data-path", ""
    )
    assert_aligned(page)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    set_alignment(page, False)
    after = notes.evaluate_all(
        "nodes => nodes.map(node => node.getBoundingClientRect().left)"
    )
    assert max(after) - min(after) > 1


def test_rejected_alignment_change_keeps_editor_layout(
    page: Page, service: str
) -> None:
    page.goto(f"{service}/fixture/repo?root=.")
    expect(page.locator("#rows .row")).to_have_count(9)
    page.route(
        "**/api/op",
        lambda route: route.fulfill(
            status=503, json={"error": {"message": "Unavailable"}}
        ),
    )
    page.locator("#align_annotations").check()
    expect(page.locator("#align_annotations")).not_to_be_checked()
    expect(page.locator("#rows")).not_to_have_class("rows align-annotations")
