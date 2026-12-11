"""Live SVG workflow seams; domain combinations are tested without the UI."""

from __future__ import annotations

import asyncio

import pytest
from textual.widgets import Button, Input, Static

from treestamp.editor import EditorController
from treestamp.tui import TreestampApp
from treestamp.tui_export import SvgExportScreen
from treestamp.tui_export_steps import (
    AddImageScreen,
    StageSvgScreen,
    SvgRecoveryScreen,
    UpdateSvgScreen,
)

from .conftest import Repo
from .test_editor import make_editor
from .tui_support import open_export, rendered_text


@pytest.fixture
def editor(repo: Repo) -> EditorController:
    return make_editor(repo)


def test_long_export_path_and_errors_keep_actions_visible_in_small_terminal(
    repo: Repo, editor: EditorController, monkeypatch: pytest.MonkeyPatch
) -> None:
    from treestamp import tui_export
    from treestamp.errors import GitEnvironmentError
    from treestamp.svg_staging import SvgStaging

    directory = (
        repo.path / ("nested-documentation-" + "a" * 60) / ("assets-" + "b" * 60)
    )
    directory.mkdir(parents=True)
    filename = "project-structure-" + "c" * 70 + ".svg"
    saved_path = directory / filename
    publish = tui_export.publish_write
    reason = "permission denied for export destination " * 30

    def save_failure(*args: object, **kwargs: object) -> None:
        raise OSError(reason)

    def stage_failure(self: SvgStaging) -> None:
        raise GitEnvironmentError(reason)

    def controls_inside_panel(
        screen: SvgExportScreen | StageSvgScreen | AddImageScreen,
        panel_selector: str,
        *selectors: str,
    ) -> None:
        panel = screen.query_one(panel_selector)
        for selector in selectors:
            button = screen.query_one(selector, Button)
            assert button.region.width > 0 and button.region.height > 0
            assert button.region.intersection(panel.content_region) == button.region

    async def journey() -> None:
        app = TreestampApp(editor)
        async with app.run_test(size=(60, 16)) as pilot:
            await open_export(pilot)
            screen = app.screen
            assert isinstance(screen, SvgExportScreen)
            relative_path = saved_path.relative_to(repo.path).as_posix()
            screen.query_one(Input).value = relative_path
            await pilot.pause()
            monkeypatch.setattr(tui_export, "publish_write", save_failure)
            assert await pilot.click("#svg-export-save")
            await pilot.pause()
            assert reason in rendered_text(
                screen.query_one("#svg-export-error", Static)
            )
            controls_inside_panel(
                screen,
                "#svg-export-panel",
                "#svg-export-save",
                "#svg-export-back",
                "#svg-export-cancel",
            )
            assert await pilot.click("#svg-export-back")
            await pilot.pause()
            assert screen.query_one("#svg-action-step").display
            assert not saved_path.exists()
            monkeypatch.setattr(tui_export, "publish_write", publish)
            assert await pilot.click("#svg-action-save")
            await pilot.pause()
            assert screen.query_one(Input).value == relative_path
            assert await pilot.click("#svg-export-save")
            await pilot.pause()
            assert isinstance(app.screen, StageSvgScreen)
            controls_inside_panel(
                app.screen, ".confirm-panel", "#confirm-yes", "#confirm-no"
            )
            monkeypatch.setattr(SvgStaging, "stage", stage_failure)
            assert await pilot.click("#confirm-yes")
            await pilot.pause()
            assert isinstance(app.screen, UpdateSvgScreen)
            assert await pilot.click("#confirm-no")
            await pilot.pause()
            assert isinstance(app.screen, SvgRecoveryScreen)
            assert rendered_text(
                app.screen.query_one("#confirmation", Static)
            ).startswith("SVG saved, but staging failed")
            controls_inside_panel(
                app.screen, ".confirm-panel", "#confirm-yes", "#confirm-no"
            )
            assert await pilot.click("#confirm-no")
            await pilot.pause()
            assert isinstance(app.screen, AddImageScreen)
            controls_inside_panel(
                app.screen, ".confirm-panel", "#svg-add-yes", "#svg-add-no"
            )
            assert await pilot.click("#svg-add-no")
            await pilot.pause()
            assert len(app.screen_stack) == 1
            assert saved_path.exists()
            assert (
                saved_path.relative_to(repo.path).as_posix()
                not in repo.git("ls-files").splitlines()
            )

    asyncio.run(journey())
