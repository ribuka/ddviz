"""E2E: the results a graph tab keeps while another tab is shown (Issue #765).

The page is served as the window serves it, as in `test_tabs.py`. A tab
shown again draws the figure it kept and asks the server for its view and
selection, which the server kept for it: no plot is aggregated. Over the
limit of the hover files, the server drops the results of the tab seen
longest ago, which is aggregated again once shown.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from ddviz.server.settings_store import SettingsStore
from tests.e2e.test_app_menu import in_window
from tests.e2e.test_kept_ranges import shown, zoom
from tests.e2e.test_scatter import place, watch_errors
from tests.e2e.test_selection_table import drag_box, selected_title
from tests.e2e.test_tabs import add_button, add_tab, aggregations, show, tab, tab_list
from tests.e2e.test_undo import chip_names

pytestmark = pytest.mark.e2e


@pytest.fixture
def desktop() -> bool:
    """Serve the page as the window does: a browser has no tabs."""
    return True


@pytest.fixture
def settings_store(tmp_path: Path) -> SettingsStore:
    """Return the default settings of a shared file, missing, in a folder of its own, which a test changes by a save."""
    folder = tmp_path / "config"
    folder.mkdir()
    return SettingsStore.load(folder / "settings.toml")


@pytest.fixture
def tabs_page(app_page: Page) -> Page:
    """Return the page loaded as the window's, with its graph tabs and their limit read (as `test_tabs.tabs_page`)."""
    in_window(app_page)
    expect(tab_list(app_page)).to_have_count(1)
    expect(add_button(app_page)).to_be_enabled()
    return app_page


def draw_xy(page: Page) -> dict:
    """Place x and y on the tab shown; return the meta of the plot of both."""
    place(page, "x", "x")
    with page.expect_response("**/api/plot") as answer:
        place(page, "y", "y")
    return answer.value.json()["meta"]


def result_dir(tmp_path: Path, task: int) -> Path:
    """Return the directory of the plot task `task` of the served app (its root is ``run-*`` under `tmp_path`)."""
    (root,) = tmp_path.glob("run-*")
    return root / "tasks" / str(task)


def test_a_tab_shown_again_draws_its_kept_view_and_selection_without_a_task(tabs_page: Page) -> None:
    """A tab left zoomed with a box comes back from what it kept: no plot is asked for, the view and the selection come without a task, and the axes, the box's rows and the table are as left."""
    page = tabs_page
    errors = watch_errors(page)
    draw_xy(page)
    zoom(page, {"xaxis.range": [-1, 1], "yaxis.range": [-1, 1]})
    rows = drag_box(page, -40, -40, 80)
    add_tab(page)
    draw_xy(page)
    sent = aggregations(page)
    with page.expect_response("**/api/view") as view, page.expect_response("**/api/selection") as selection:
        show(page, "Graph 1")
    assert [name for name, _ in sent] == ["/api/view"]
    assert view.value.json()["meta"]["task_seconds"] == 0
    assert selection.value.json()["rows"] == rows
    assert shown(page, "xaxis") == pytest.approx([-1, 1])
    expect(page.locator("#table .table-title")).to_have_text(selected_title(rows))
    assert errors == []


def test_over_the_hover_limit_the_tab_seen_longest_ago_is_aggregated_again(
    tabs_page: Page, settings_store: SettingsStore, tmp_path: Path
) -> None:
    """Under a limit of 2.5 results' hover files, the third tab's plot drops the results of the tab seen longest ago (its directory goes), not those of the tab shown nor of the tab seen since; that tab is aggregated again once shown, and its result drops the tab seen longest ago then. A tab closed drops its results."""
    page = tabs_page
    errors = watch_errors(page)
    one = draw_xy(page)
    settings_store.save({"hover.max_temp_gb": one["hover"]["bytes"] * 2.5 / 2**30})
    add_tab(page)
    two = draw_xy(page)
    sent = aggregations(page)
    # Graph 1 is shown again: Graph 2 is now the tab seen longest ago.
    show(page, "Graph 1")
    assert sent == []
    add_tab(page)
    three = draw_xy(page)
    assert not result_dir(tmp_path, two["task"]).exists()
    assert result_dir(tmp_path, one["task"]).exists()
    assert result_dir(tmp_path, three["task"]).exists()
    sent.clear()
    with page.expect_response("**/api/plot") as again:
        show(page, "Graph 2")
    assert [name for name, _ in sent] == ["/api/plot"]
    assert chip_names(page, "y") == ["y"]
    # Its new result drops Graph 1's, now the tab seen longest ago.
    assert not result_dir(tmp_path, one["task"]).exists()
    assert result_dir(tmp_path, three["task"]).exists()
    with page.expect_response("**/api/tabs/*"):
        tab(page, "Graph 3").locator(".titlebar-tab-close").click(force=True)
    expect(tab_list(page)).to_have_count(2)
    assert not result_dir(tmp_path, three["task"]).exists()
    assert result_dir(tmp_path, again.value.json()["meta"]["task"]).exists()
    assert errors == []


def test_a_tab_shown_again_after_the_area_changed_size_is_aggregated_again(tabs_page: Page) -> None:
    """A tab's kept result is of the size it was aggregated for: shown again after the window grew while a tab without a figure was shown (the server is told of that tab), the tab asks for its plot at the new size."""
    page = tabs_page
    errors = watch_errors(page)
    sent = aggregations(page)
    draw_xy(page)
    (_, first), *_ = [entry for entry in sent if entry[0] == "/api/plot"]
    with page.expect_request(lambda request: request.method == "POST" and request.url.endswith("/show")):
        add_tab(page)
    viewport = page.viewport_size
    assert viewport is not None
    page.set_viewport_size({"width": viewport["width"] + 200, "height": viewport["height"]})
    sent.clear()
    with page.expect_response("**/api/plot"):
        show(page, "Graph 1")
    assert [name for name, _ in sent] == ["/api/plot"]
    assert sent[0][1]["width"] > first["width"]
    assert errors == []
