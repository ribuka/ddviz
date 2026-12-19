"""E2E: the menu of an axis's tick labels reverses its column's axes and back, on the page alone."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_axis_menu import FULL, _settled
from tests.e2e.test_scatter import (
    BOXES,
    PAINTED_PIXEL,
    SCROLL_AND_SETTLE,
    place,
    wait_idle,
    watch_errors,
)
from tests.waits import nothing_happens_within

pytestmark = pytest.mark.e2e

# The requests that aggregate, draw or select: a reversal makes none.
AGGREGATING = re.compile(r"/api/(plot|view|overview|selection)\b")

# The x or y axes of plotly's layout, by key: their offset and whether they
# are reversed (their range descends).
AXES = """(letter) => {
  const full = document.getElementById("plot")._fullLayout;
  const out = {};
  for (const [key, axis] of Object.entries(full)) {
    if (!new RegExp(`^${letter}axis\\\\d*$`).test(key)) continue;
    const [a, b] = axis.range.map((v) => axis.r2l(v));
    out[key] = { offset: axis._offset, reversed: b < a, range: [a, b] };
  }
  return out;
}"""


def _record(page: Page) -> list[str]:
    """Record the URLs of the requests that aggregate, draw or select."""
    urls: list[str] = []
    page.on(
        "request",
        lambda request: AGGREGATING.search(request.url) and urls.append(request.url),
    )
    return urls


def _right_click_shown_tick(page: Page, side: str) -> None:
    """Right-click the middle one of the tick labels plotly shows on `side` ("x" or "y").

    A log axis also has labels it does not show (no box), and a redraw may
    replace them: the boxes are read in one go.
    """
    boxes = [
        box
        for box in page.locator(f"#plot .{side}tick text").evaluate_all(BOXES)
        if box["width"] > 0 and box["height"] > 0
    ]
    box = boxes[len(boxes) // 2]
    page.mouse.click(
        box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, button="right"
    )


def _reverse(page: Page, side: str, heading: str, checked: bool = False) -> None:
    """Pick Reverse in the menu of the middle tick of `side`'s first axis."""
    _right_click_shown_tick(page, side)
    menu = page.locator(".axis-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text(heading)
    item = menu.get_by_role("button", name="Reverse")
    expect(item).to_be_enabled()
    if checked:
        expect(item).to_have_class("scale-menu-item checked")
    else:
        expect(item).not_to_have_class("scale-menu-item checked")
    item.click()
    expect(menu).to_have_count(0)


def _range(page: Page, key: str) -> list[float]:
    """Return the range of plotly's axis `key`, in linear units, in plotly's order."""
    return page.evaluate(
        f"() => {{ const a = {FULL}.{key}; return a.range.map((v) => a.r2l(v)); }}"
    )


def test_the_tick_menu_reverses_x_and_y_without_a_request(app_page: Page) -> None:
    """X, Y and both turn at the shown range, keep the hover on the drawn points and the CSV of the plot data, and turn back; no request aggregates."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    # A zoom, which the reversal keeps.
    page.evaluate("Plotly.relayout('plot', {'xaxis.range': [-1, 1.5]})")
    _settled(page)
    page.wait_for_function(
        "() => !document.querySelector('#plot').classList.contains('pending')"
    )
    button = page.locator('#plot-bar [title^="Save data"]')

    def saved() -> bytes:
        button.click()
        with page.expect_download() as info:
            page.locator(".data-menu").get_by_role("button", name="CSV").click()
        return Path(info.value.path()).read_bytes()

    before = saved()
    urls = _record(page)

    _reverse(page, "x", "X axis: x")
    page.wait_for_function(f"() => {FULL}.xaxis.range[0] > {FULL}.xaxis.range[1]")
    assert _range(page, "xaxis") == [pytest.approx(1.5), pytest.approx(-1)]
    assert not page.evaluate(AXES, "y")["yaxis"]["reversed"]

    # The hover finds the row under a drawn point: the images turned with the axis.
    wait_idle(page)
    pixel = page.wait_for_function(PAINTED_PIXEL).json_value()
    with page.expect_request(lambda r: "/api/hover" in r.url) as hover:
        page.mouse.move(pixel["x"], pixel["y"])
    # Pixels per bin stay positive on a reversed axis.
    query = parse_qs(urlparse(hover.value.url).query)
    assert float(query["sx"][0]) > 0 and float(query["sy"][0]) > 0
    label = page.locator("#hover-label")
    expect(label).to_contain_text("Row: ")
    lines = dict(line.split(": ", 1) for line in label.inner_text().splitlines())
    at = page.evaluate(
        """([px, py]) => {
          const full = document.getElementById("plot")._fullLayout;
          const rect = document.getElementById("plot").getBoundingClientRect();
          const xa = full.xaxis, ya = full.yaxis;
          return {
            x: xa.p2l(px - rect.left - xa._offset), y: ya.p2l(py - rect.top - ya._offset),
            dx: Math.abs(xa.range[1] - xa.range[0]) / xa._length,
            dy: Math.abs(ya.range[1] - ya.range[0]) / ya._length,
          };
        }""",
        [pixel["x"], pixel["y"]],
    )
    # Within the 20px of the nearest row's search.
    assert abs(float(lines["x"]) - at["x"]) <= 21 * at["dx"]
    assert abs(float(lines["y"]) - at["y"]) <= 21 * at["dy"]
    page.mouse.move(0, 0)

    _reverse(page, "y", "Y axis: y")
    page.wait_for_function(f"() => {FULL}.yaxis.range[0] > {FULL}.yaxis.range[1]")
    assert page.evaluate(AXES, "x")["xaxis"]["reversed"]
    # The rows saved do not change with the direction.
    assert saved() == before

    # Back: the same ranges, ascending.
    _reverse(page, "x", "X axis: x", checked=True)
    page.wait_for_function(f"() => {FULL}.xaxis.range[0] < {FULL}.xaxis.range[1]")
    assert _range(page, "xaxis") == [pytest.approx(-1), pytest.approx(1.5)]
    _reverse(page, "y", "Y axis: y", checked=True)
    page.wait_for_function(f"() => {FULL}.yaxis.range[0] < {FULL}.yaxis.range[1]")
    nothing_happens_within(page, 300)
    # The CSV is fetched from the result kept (`/api/plot-data`), not aggregated.
    assert [u for u in urls if "/api/plot-data/" not in u] == []
    assert errors == []


def test_a_reversed_axis_zooms_selects_and_resets_in_ascending_values(  # noqa: PLR0915
    app_page: Page,
) -> None:
    """On reversed axes, a zoom and a box send ascending ranges; the selection stays through a reversal; Reset axes drops it."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    _reverse(page, "x", "X axis: x")
    _reverse(page, "y", "Y axis: y")
    page.wait_for_function(f"() => {FULL}.yaxis.range[0] > {FULL}.yaxis.range[1]")

    # A zoom of plotly's (descending, as plotly keeps it) sends ascending values.
    with page.expect_request("**/api/view") as request:
        page.evaluate("Plotly.relayout('plot', {'xaxis.range': [1, -1]})")
    (x_range,) = request.value.post_data_json["x_ranges"]
    assert x_range == [pytest.approx(-1), pytest.approx(1)]
    _settled(page)
    page.wait_for_function(
        "() => !document.querySelector('#plot').classList.contains('pending')"
    )
    # The view drawn keeps the direction.
    assert _range(page, "xaxis") == [pytest.approx(1), pytest.approx(-1)]

    # A Box Select drag sends the ascending values under the box's edges.
    page.evaluate("Plotly.relayout('plot', {dragmode: 'select'})")
    box = page.locator("#plot .nsewdrag").first.bounding_box()
    x0, x1 = box["x"] + box["width"] * 0.2, box["x"] + box["width"] * 0.8
    y0, y1 = box["y"] + box["height"] * 0.2, box["y"] + box["height"] * 0.8
    expected = page.evaluate(
        """([a, b, c, d]) => {
          const full = document.getElementById("plot")._fullLayout;
          const rect = document.querySelector("#plot .nsewdrag").getBoundingClientRect();
          const x = [a, b].map((p) => full.xaxis.p2l(p - rect.left)).sort((u, v) => u - v);
          const y = [c, d].map((p) => full.yaxis.p2l(p - rect.top)).sort((u, v) => u - v);
          return { x, y };
        }""",
        [x0, x1, y0, y1],
    )
    with page.expect_request("**/api/selection") as request:
        page.mouse.move(x0, y0)
        page.mouse.down()
        page.mouse.move(x1, y1, steps=5)
        page.mouse.up()
    sent = request.value.post_data_json
    assert sent["x_range"] == [pytest.approx(v, abs=0.05) for v in expected["x"]]
    assert sent["y_range"] == [pytest.approx(v, abs=0.05) for v in expected["y"]]
    table = page.locator("#table")
    expect(table).to_be_visible()

    # A reversal back keeps the selection and its table, with no request.
    urls = _record(page)
    _reverse(page, "y", "Y axis: y", checked=True)
    page.wait_for_function(f"() => {FULL}.yaxis.range[0] < {FULL}.yaxis.range[1]")
    nothing_happens_within(page, 300)
    expect(table).to_be_visible()
    assert urls == []
    _reverse(page, "y", "Y axis: y")
    page.wait_for_function(f"() => {FULL}.yaxis.range[0] > {FULL}.yaxis.range[1]")

    # Reset axes goes back to the overview, still reversed, and drops the selection.
    page.evaluate("Plotly.relayout('plot', {dragmode: 'zoom'})")
    plot = page.locator("#plot .nsewdrag").first.bounding_box()
    page.mouse.click(
        plot["x"] + plot["width"] / 2, plot["y"] + plot["height"] / 2, button="right"
    )
    page.locator(".plot-menu").get_by_role("button", name="Reset axes").click()
    expect(table).to_be_hidden()
    _settled(page)
    x_axis = page.evaluate(AXES, "x")["xaxis"]
    y_axis = page.evaluate(AXES, "y")["yaxis"]
    assert x_axis["reversed"] and y_axis["reversed"]
    # The overview's range: wider than the zoom.
    assert x_axis["range"][0] > 1 and x_axis["range"][1] < -1
    # A new size (the overview aggregated again) keeps it too.
    page.set_viewport_size({"width": 1100, "height": 760})
    _settled(page)
    assert page.evaluate(AXES, "x")["xaxis"]["reversed"]
    assert errors == []


def test_a_categorical_axis_and_the_strips_of_a_scrolled_grid_turn(
    app_page: Page,
) -> None:
    """A categorical X turns its bands; the strips of a scrolled grid open the menu of their column."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 800, "height": 600})
    place(page, "color", "x")
    place(page, "y", "y")
    place(page, "facet", "col")
    expect(page.locator("#stage")).to_have_class(re.compile(r"\bscrolls\b"))
    page.locator("#scroller").evaluate(SCROLL_AND_SETTLE, 10_000)
    urls = _record(page)
    menu = page.locator(".axis-menu")
    for side, title in [("x", "X axis: color"), ("y", "Y axis: y")]:
        before = page.locator(f".sticky-strip .tick.{side}").evaluate_all(BOXES)
        texts = page.locator(f".sticky-strip .tick.{side}").all_inner_texts()
        tick = before[-1]
        page.mouse.click(
            tick["x"] + tick["width"] / 2,
            tick["y"] + tick["height"] / 2,
            button="right",
        )
        expect(menu.locator(".scale-menu-heading")).to_have_text(title)
        expect(page.locator(".plot-menu")).to_have_count(0)
        menu.get_by_role("button", name="Reverse").click()
        page.wait_for_function(
            f"() => {FULL}.{side}axis.range[0] > {FULL}.{side}axis.range[1]"
        )
        page.locator("#scroller").evaluate(SCROLL_AND_SETTLE, 10_000)
        # The strip's labels follow: the same labels, in the other order on screen.
        after = page.locator(f".sticky-strip .tick.{side}")
        coord = "x" if side == "x" else "y"

        def order(boxes: list[dict], names: list[str], coord: str = coord) -> list[str]:
            pairs = zip([b[coord] for b in boxes], names, strict=True)
            return [n for _, n in sorted(pairs)]

        turned = order(after.evaluate_all(BOXES), after.all_inner_texts())
        assert turned == list(reversed(order(before, texts)))
    nothing_happens_within(page, 300)
    assert urls == []
    assert errors == []
