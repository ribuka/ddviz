"""E2E: undo and redo of the drawing settings, by the keys, and by the buttons of the window (Issue #277, #521)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, Request, Route, expect

from tests.e2e.test_app_menu import in_window
from tests.e2e.test_axis_freeze import card
from tests.e2e.test_kept_ranges import zoom
from tests.e2e.test_scatter import (
    FRAMES,
    drop_on_filters,
    place,
    wait_idle,
    watch_errors,
)
from tests.waits import nothing_happens_within, pump

pytestmark = pytest.mark.e2e

UNDO = "Undo (Ctrl+Z)"
REDO = "Redo (Ctrl+Y)"
FULL = "document.getElementById('plot')._fullLayout"


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write x and y around 0, and z around 100."""
    rng = np.random.default_rng(0)
    n = 2000
    frame = pl.DataFrame(
        {
            "x": rng.normal(0, 1, n),
            "y": rng.normal(0, 1, n),
            "z": rng.normal(100, 1, n),
        }
    )
    path = tmp_path / "undo.parquet"
    frame.write_parquet(path)
    return path


def plots(page: Page) -> list[dict[str, Any]]:
    """Collect the bodies of the plot requests the page sends from now on."""
    bodies: list[dict[str, Any]] = []

    def on_request(request: Request) -> None:
        if request.url.endswith("/api/plot"):
            bodies.append(request.post_data_json)

    page.on("request", on_request)
    return bodies


def press(page: Page, keys: str) -> dict[str, Any]:
    """Press `keys` with nothing focused, and return the body of the plot it asks for, once drawn."""
    page.evaluate("document.activeElement?.blur()")
    with page.expect_request("**/api/plot") as request:
        page.keyboard.press(keys)
    wait_idle(page)
    return request.value.post_data_json


def click(page: Page, label: str) -> dict[str, Any]:
    """Click the button `label`, and return the body of the plot it asks for, once drawn."""
    with page.expect_request("**/api/plot") as request:
        page.get_by_role("button", name=label).click()
    wait_idle(page)
    return request.value.post_data_json


def chip_names(page: Page, role: str) -> list[str]:
    """Return the names of a role's chips."""
    return page.locator(f'.zone[data-role="{role}"] .chip-name').all_inner_texts()


def x_and_y(page: Page) -> None:
    """Place x on X and y on Y."""
    expect(page.locator("#columns .column").first).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")


def test_a_browser_has_no_buttons_and_undoes_by_the_keys(app_page: Page) -> None:
    """In a browser no button of undo, redo or the favorites is made; Ctrl+Z and Ctrl+Y undo and redo."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").first).to_be_visible()
    expect(page.locator(".undo-button")).to_have_count(0)
    expect(page.locator(".favorites-button")).to_have_count(0)
    expect(page.locator("#titlebar")).to_have_count(0)
    x_and_y(page)
    place(page, "z", "y")
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]
    assert chip_names(page, "y") == ["y"]
    assert press(page, "Control+y")["encoding"]["y"] == ["z"]
    assert chip_names(page, "y") == ["z"]
    assert errors == []


@pytest.mark.parametrize("desktop", [True])
def test_undo_and_redo_a_column_replaced(page: Page, app_page: Page) -> None:
    """In the window, undo puts the Y replaced back and plots it; redo puts the new one back; the buttons follow, disabled on a new page."""
    in_window(page)
    errors = watch_errors(page)
    expect(page.get_by_role("button", name=UNDO)).to_be_disabled()
    expect(page.get_by_role("button", name=REDO)).to_be_disabled()
    x_and_y(page)
    undo = page.get_by_role("button", name=UNDO)
    redo = page.get_by_role("button", name=REDO)
    expect(undo).to_be_enabled()
    expect(redo).to_be_disabled()
    place(page, "z", "y")
    assert click(page, UNDO)["encoding"]["y"] == ["y"]
    assert chip_names(page, "y") == ["y"]
    expect(redo).to_be_enabled()
    assert click(page, REDO)["encoding"]["y"] == ["z"]
    assert chip_names(page, "y") == ["z"]
    expect(redo).to_be_disabled()
    # Ctrl+Y and Ctrl+Shift+Z redo too.
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]
    assert press(page, "Control+y")["encoding"]["y"] == ["z"]
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]
    assert press(page, "Control+Shift+z")["encoding"]["y"] == ["z"]
    # Back to x alone, which draws its histograms (Issue #460), then to the
    # first step, the empty graph, which draws no figure, so does not plot.
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]
    assert press(page, "Control+z")["encoding"]["y"] == []
    assert chip_names(page, "x") == ["x"]
    assert chip_names(page, "y") == []
    sent = plots(page)
    page.keyboard.press("Control+z")
    wait_idle(page)
    assert sent == []
    assert chip_names(page, "x") == []
    assert chip_names(page, "y") == []
    expect(page.locator("#empty")).to_be_visible()
    expect(undo).to_be_disabled()
    assert errors == []


def test_undo_takes_back_each_setting(app_page: Page) -> None:
    """The size of the markers, a log Y, an element and a filter come back with Ctrl+Z."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)

    # The size of every series' markers.
    points = page.locator('#elements .element[data-element="points"]')
    points.click(button="right")
    with page.expect_request("**/api/plot") as request:
        page.locator(".shape-menu").get_by_text("9 px", exact=True).click()
    assert request.value.post_data_json["shape_size"] == 9
    wait_idle(page)
    assert press(page, "Control+z")["shape_size"] is None

    # A log Y, from the menu of its tick labels.
    ticks = page.locator("#plot .ytick text")
    box = ticks.nth(ticks.count() // 2).bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, button="right")
    with page.expect_request("**/api/plot") as request:
        page.locator(".axis-menu").get_by_role("button", name="Log scale").click()
    assert request.value.post_data_json["axis_scales"] == {"x": {}, "y": {"y": "log"}}
    wait_idle(page)
    assert press(page, "Control+z")["axis_scales"] == {"x": {}, "y": {}}
    page.wait_for_function(f"() => {FULL}.yaxis.type === 'linear'")

    # The lines joining the points.
    line = page.locator('#elements .element[data-element="line"]')
    with page.expect_request("**/api/plot") as request:
        line.click()
    assert request.value.post_data_json["encoding"]["elements"] == ["points", "line"]
    wait_idle(page)
    assert press(page, "Control+z")["encoding"]["elements"] == ["points"]
    expect(line).to_have_attribute("aria-pressed", "false")

    # A condition of the filter.
    drop_on_filters(page, page.locator("#columns .column").filter(has=page.get_by_text("x", exact=True)), 1)
    # One edit: the low end alone. Each end entered is an edit of its own,
    # and each result drawn a step.
    inputs = card(page, "x").locator(".filter-range input")
    with page.expect_request("**/api/overview"):
        inputs.first.fill("0")
        inputs.first.press("Enter")
    wait_idle(page)
    body = press(page, "Control+z")
    assert body["filters"] == []
    # The card added is a step of its own: it stays, at its whole range.
    expect(inputs.first).not_to_have_value("0")
    # Redo sends the condition again.
    body = press(page, "Control+y")
    assert [f["column"] for f in body["filters"]] == ["x"]
    assert errors == []


def test_a_zoom_makes_no_step(app_page: Page) -> None:
    """After a zoom, Ctrl+Z takes back the edit before it."""
    page = app_page
    x_and_y(page)
    place(page, "z", "y")
    zoom(page, {"xaxis.range": [-1.0, 1.0]})
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]


def test_ctrl_z_in_a_text_field_is_the_fields(app_page: Page) -> None:
    """With the column search box focused, Ctrl+Z sends no plot and leaves the graph."""
    page = app_page
    x_and_y(page)
    place(page, "z", "y")
    sent = plots(page)
    search = page.locator(".column-search")
    search.click()
    search.press("Control+z")
    page.keyboard.press("Escape")
    nothing_happens_within(page, 300)
    assert sent == []
    assert chip_names(page, "y") == ["z"]


@pytest.mark.parametrize("desktop", [True])
def test_undo_while_plotting_cancels_the_edit(page: Page, app_page: Page) -> None:
    """Ctrl+Z while a plot is held puts the chips back; the held result, once it comes, is not drawn; the window's buttons follow."""
    in_window(page)
    errors = watch_errors(page)
    x_and_y(page)
    held: list[Route] = []

    def hold(route: Route) -> None:
        if not held:
            held.append(route)
        else:
            route.continue_()

    page.route("**/api/plot", hold)
    source = page.locator("#columns .column").filter(has=page.get_by_text("z", exact=True))
    source.drag_to(page.locator('.zone[data-role="y"]'))
    page.wait_for_function("() => document.getElementById('plot').classList.contains('busy')")
    assert chip_names(page, "y") == ["z"]
    redo = page.get_by_role("button", name=REDO)
    expect(page.get_by_role("button", name=UNDO)).to_be_enabled()
    expect(redo).to_be_disabled()
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+z")
    assert chip_names(page, "y") == ["y"]
    # The result of z (around 100) comes, and is dropped.
    held[0].continue_()
    wait_idle(page)
    nothing_happens_within(page, 300)
    wait_idle(page)
    assert chip_names(page, "y") == ["y"]
    lo, hi = page.evaluate(f"{FULL}.yaxis.range")
    assert -10 < lo < hi < 10
    # The step shown stays: nothing to redo, and undo goes to x alone.
    expect(redo).to_be_disabled()
    page.unroute("**/api/plot")
    page.keyboard.press("Control+z")
    assert chip_names(page, "y") == []
    assert chip_names(page, "x") == ["x"]
    assert errors == []


@pytest.mark.parametrize("desktop", [True])
def test_the_window_has_the_buttons_in_its_title_bar(page: Page, app_page: Page) -> None:
    """In the window the buttons stand right of `…` and left of the graph tabs, out of the caption's drag, and undo."""
    in_window(page)
    menu = page.locator("#titlebar .titlebar-menu").bounding_box()
    undo = page.locator("#titlebar").get_by_role("button", name=UNDO)
    redo = page.locator("#titlebar").get_by_role("button", name=REDO)
    tabs = page.locator("#titlebar .titlebar-tabs").bounding_box()
    a, b = undo.bounding_box(), redo.bounding_box()
    assert menu["x"] + menu["width"] <= a["x"]
    assert a["x"] + a["width"] <= b["x"]
    assert b["x"] + b["width"] <= tabs["x"]
    # The two are narrow and touch, so their icons are 14px apart and read as
    # one pair; the gaps outside stay 17px from an icon, as before.
    assert a["width"] == pytest.approx(28, abs=0.5)
    assert b["width"] == pytest.approx(28, abs=0.5)
    assert b["x"] - (a["x"] + a["width"]) == pytest.approx(0, abs=0.5)
    icon_a = undo.locator("svg").evaluate("(e) => e.getBoundingClientRect().toJSON()")
    icon_b = redo.locator("svg").evaluate("(e) => e.getBoundingClientRect().toJSON()")
    assert icon_b["left"] - icon_a["right"] == pytest.approx(14, abs=1)
    assert icon_a["left"] - (menu["x"] + menu["width"]) == pytest.approx(17, abs=1)
    after_redo = redo.evaluate("(e) => e.nextElementSibling.getBoundingClientRect().left")
    assert after_redo - icon_b["right"] == pytest.approx(17, abs=1)
    for button in (undo, redo):
        assert button.evaluate("(e) => getComputedStyle(e).appRegion") == "no-drag"
        assert button.evaluate("(e) => e.getBoundingClientRect().height") == pytest.approx(menu["height"])
    x_and_y(page)
    place(page, "z", "y")
    with page.expect_request("**/api/plot") as request:
        undo.click()
    assert request.value.post_data_json["encoding"]["y"] == ["y"]
    wait_idle(page)
    assert chip_names(page, "y") == ["y"]


def hold_next_plot(page: Page) -> list[Route]:
    """Hold the next plot request until the test lets it go; the others go through."""
    held: list[Route] = []

    def hold(route: Route) -> None:
        if not held:
            held.append(route)
        else:
            route.continue_()

    page.route("**/api/plot", hold)
    return held


def replace_y_held(page: Page) -> list[Route]:
    """Drop z on Y with its plot held, and wait for the plot to be in flight."""
    held = hold_next_plot(page)
    source = page.locator("#columns .column").filter(has=page.get_by_text("z", exact=True))
    source.drag_to(page.locator('.zone[data-role="y"]'))
    page.wait_for_function("() => document.getElementById('plot').classList.contains('busy')")
    assert chip_names(page, "y") == ["z"]
    return held


def reverse_x(page: Page) -> None:
    """Reverse X from the menu of its tick labels."""
    ticks = page.locator("#plot .xtick text")
    box = ticks.nth(ticks.count() // 2).bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, button="right")
    page.locator(".axis-menu").get_by_role("button", name="Reverse").click()


def x_reversed(page: Page) -> bool:
    """Return whether plotly draws X reversed."""
    return page.evaluate(f"() => {{ const r = {FULL}.xaxis.range; return r[0] > r[1]; }}")


def let_go(page: Page, held: list[Route], fail: bool) -> None:
    """Let the held plot go, or answer it with a failure, and wait for it to settle."""
    if fail:
        held[0].fulfill(status=500, body="boom")
        expect(page.locator("#status")).to_contain_text("boom")
    else:
        held[0].continue_()
    wait_idle(page)
    page.unroute("**/api/plot")


@pytest.mark.parametrize("fail", [False, True])
def test_a_direction_set_while_plotting_is_a_step_of_its_own(app_page: Page, fail: bool) -> None:
    """A direction reversed while an edit is plotted is a step without the edit; the edit, drawn, is the next step."""
    page = app_page
    page.add_style_tag(content="#toasts, #toasts * { pointer-events: none !important; }")
    x_and_y(page)
    held = replace_y_held(page)
    reverse_x(page)
    page.wait_for_function(f"() => {{ const r = {FULL}.xaxis.range; return r[0] > r[1]; }}")
    let_go(page, held, fail)
    assert x_reversed(page)
    if not fail:
        assert chip_names(page, "y") == ["z"]
        # The edit goes back, the direction stays.
        assert press(page, "Control+z")["encoding"]["y"] == ["y"]
        assert x_reversed(page)
    else:
        assert chip_names(page, "y") == ["y"]
    # Then the direction goes back, on the graph drawn before the edit.
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]
    assert not x_reversed(page)
    assert chip_names(page, "y") == ["y"]


@pytest.mark.parametrize("fail", [False, True])
def test_a_card_added_while_plotting_is_a_step_of_its_own(app_page: Page, fail: bool) -> None:
    """A filter card added while an edit is plotted is a step without the edit; the edit, drawn, is the next step."""
    page = app_page
    page.add_style_tag(content="#toasts, #toasts * { pointer-events: none !important; }")
    x_and_y(page)
    held = replace_y_held(page)
    drop_on_filters(page, page.locator("#columns .column").filter(has=page.get_by_text("x", exact=True)), 1)
    let_go(page, held, fail)
    expect(page.locator(".filter-card")).to_have_count(1)
    if not fail:
        assert press(page, "Control+z")["encoding"]["y"] == ["y"]
        expect(page.locator(".filter-card")).to_have_count(1)
    # Then the card goes, on the graph drawn before the edit.
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]
    expect(page.locator(".filter-card")).to_have_count(0)
    assert chip_names(page, "y") == ["y"]


def test_undo_while_plotting_keeps_a_direction_set_meanwhile(app_page: Page) -> None:
    """Ctrl+Z while an edit is plotted cancels the edit and keeps the direction reversed meanwhile."""
    page = app_page
    x_and_y(page)
    held = replace_y_held(page)
    reverse_x(page)
    page.wait_for_function(f"() => {{ const r = {FULL}.xaxis.range; return r[0] > r[1]; }}")
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+z")
    assert chip_names(page, "y") == ["y"]
    let_go(page, held, False)
    assert x_reversed(page)
    assert chip_names(page, "y") == ["y"]
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]
    assert not x_reversed(page)


# Holds the next figure plotly draws until `window.releaseDraw()`.
HOLD_DRAW = """() => {
  const draw = Plotly.newPlot;
  window.releaseDraw = null;
  Plotly.newPlot = (...args) => {
    Plotly.newPlot = draw;
    return new Promise((done) => {
      window.releaseDraw = () => draw.apply(Plotly, args).then(done);
    });
  };
}"""


def test_a_plot_superseded_while_drawn_is_no_step(app_page: Page) -> None:
    """A plot whose figure a newer edit supersedes while it is drawn is not committed: undo skips it."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    page.evaluate(HOLD_DRAW)
    column = page.locator("#columns .column")
    y_zone = page.locator('.zone[data-role="y"]')
    column.filter(has=page.get_by_text("z", exact=True)).drag_to(y_zone)
    page.wait_for_function("() => window.releaseDraw !== null")
    # y again, its plot held while z's figure is drawn.
    held = hold_next_plot(page)
    column.filter(has=page.get_by_text("y", exact=True)).drag_to(y_zone)
    while not held:
        pump(page, 50)
    # z's figure drawn (the evaluation awaits it), and what follows it handled.
    page.evaluate("window.releaseDraw()")
    page.evaluate(FRAMES)
    held[0].continue_()
    wait_idle(page)
    page.unroute("**/api/plot")
    assert chip_names(page, "y") == ["y"]
    lo, hi = page.evaluate(f"{FULL}.yaxis.range")
    assert -10 < lo < hi < 10
    # The step before is x alone, which draws its histograms (Issue #460): z
    # was never committed.
    assert press(page, "Control+z")["encoding"]["y"] == []
    assert chip_names(page, "y") == []
    assert chip_names(page, "x") == ["x"]
    assert errors == []


def test_a_card_added_while_undo_fails_keeps_the_direction_shown(app_page: Page) -> None:
    """A card added while an undo is plotted takes only the card: when the undo fails, the direction shown stays for the next plot."""
    page = app_page
    page.add_style_tag(content="#toasts, #toasts * { pointer-events: none !important; }")
    x_and_y(page)
    reverse_x(page)
    page.wait_for_function(f"() => {{ const r = {FULL}.xaxis.range; return r[0] > r[1]; }}")
    held = hold_next_plot(page)
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+z")
    page.wait_for_function("() => document.getElementById('plot').classList.contains('busy')")
    drop_on_filters(page, page.locator("#columns .column").filter(has=page.get_by_text("x", exact=True)), 1)
    let_go(page, held, True)
    assert x_reversed(page)
    expect(page.locator(".filter-card")).to_have_count(1)
    place(page, "z", "y")
    assert x_reversed(page)
