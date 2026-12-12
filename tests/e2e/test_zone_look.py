"""E2E: the look of the drop zones, of the left pane's heads and elements, and of the line beside the figure (Issue #521)."""

from __future__ import annotations

import re

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.test_scatter import place, wait_idle, watch_errors

pytestmark = pytest.mark.e2e

TRANSPARENT = "rgba(0, 0, 0, 0)"
# A name far wider than Wrap's band with any font (Issue #572).
LONG = "long_" + "n" * 60
# A numeric column whose name mixes Latin and Japanese letters (Issue #603).
MIXED = "Temp温度(℃)"


@pytest.fixture
def scatter_frame(scatter_frame: pl.DataFrame) -> pl.DataFrame:
    """Return the shared frame with a categorical column of a long name and a numeric column of a Japanese name."""
    return scatter_frame.with_columns(pl.col("facet").alias(LONG), pl.col("y").alias(MIXED))


def zone(page: Page, role: str) -> Locator:
    """Return the drop zone of `role`."""
    return page.locator(f'.zone[data-role="{role}"]')


def column(page: Page, name: str) -> Locator:
    """Return the listed column `name`."""
    return page.locator("#columns .column").filter(has=page.get_by_text(name, exact=True))


def border(locator: Locator) -> dict:
    """Return the style, color and width of the top border of `locator`."""
    return locator.evaluate(
        """e => {
          const style = getComputedStyle(e);
          return {style: style.borderTopStyle, color: style.borderTopColor, width: style.borderTopWidth};
        }"""
    )


def center(box: dict) -> tuple[float, float]:
    """Return the middle of a bounding box."""
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def test_an_empty_zone_shows_its_border_and_icon_only_while_a_column_is_dragged(
    app_page: Page,
) -> None:
    """Before a drag an empty zone is its ground alone; from a column's dragstart to its dragend it has a dashed border and its icon; a placed chip is its text, with no box."""
    page = app_page
    expect(column(page, "x")).to_be_visible()
    col = zone(page, "col")
    icon = col.locator(".zone-icon")
    assert border(col)["color"] == TRANSPARENT
    expect(icon).to_be_hidden()

    data = page.evaluate_handle("() => new DataTransfer()")
    column(page, "x").dispatch_event("dragstart", {"dataTransfer": data})
    line = border(col)
    assert line["style"] == "dashed"
    assert line["color"] != TRANSPARENT
    expect(icon).to_be_visible()
    column(page, "x").dispatch_event("dragend", {"dataTransfer": data})
    assert border(col)["color"] == TRANSPARENT
    expect(icon).to_be_hidden()

    place(page, "x", "x")
    chip = zone(page, "x").locator(".chip")
    style = chip.evaluate(
        "e => { const s = getComputedStyle(e); return [s.backgroundColor, s.borderTopStyle, s.borderTopWidth]; }"
    )
    assert style[0] == TRANSPARENT
    assert style[1] == "none" or style[2] == "0px"


def test_color_and_symbol_lead_the_top_row_by_their_icons(app_page: Page) -> None:
    """The row above the figure holds Color, Symbol, Facet column and Wrap; Color is named by its title and label, not by text; a column on it draws its legend."""
    page = app_page
    errors = watch_errors(page)
    expect(column(page, "x")).to_be_visible()
    roles = page.locator("#top > *").evaluate_all("els => els.map((e) => e.dataset.role)")
    assert roles == ["color", "symbol", "col", "wrap"]
    color = zone(page, "color")
    expect(color).to_have_attribute("title", "Color")
    expect(color).to_have_attribute("aria-label", "Color")
    expect(zone(page, "symbol")).to_have_attribute("aria-label", "Symbol")
    assert color.text_content() == ""
    # The left edge of the row is that of Y: no corner left empty.
    assert abs(color.bounding_box()["x"] - zone(page, "y").bounding_box()["x"]) < 1

    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "color", "color")
    expect(page.locator("#legend .legend-title")).to_have_text("color")
    expect(page.locator("#legend .legend-name")).to_contain_text(["a", "b", "c"])
    assert errors == []


def test_facet_icons_stand_in_the_middle_and_the_chips_beside_them(app_page: Page) -> None:
    """An empty Facet column or Facet row centers its icon; a column placed stands right of the icon (Facet column) or below it (Facet row)."""
    page = app_page
    expect(column(page, "x")).to_be_visible()
    for role in ["col", "row"]:
        box = zone(page, role).bounding_box()
        icon = zone(page, role).locator(".zone-icon").bounding_box()
        zx, zy = center(box)
        ix, iy = center(icon)
        assert abs(zx - ix) <= 1, role
        assert abs(zy - iy) <= 1, role

    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "facet", "col")
    icon = zone(page, "col").locator(".zone-icon").bounding_box()
    chip = zone(page, "col").locator(".chip").bounding_box()
    assert chip["x"] >= icon["x"] + icon["width"]
    place(page, "color", "row")
    icon = zone(page, "row").locator(".zone-icon").bounding_box()
    chip = zone(page, "row").locator(".chip").bounding_box()
    assert chip["y"] >= icon["y"] + icon["height"]


def test_a_japanese_name_on_y_lies_on_its_side_as_latin_letters_do(app_page: Page) -> None:
    """Y's chip lays every letter of its name on its side, Japanese as Latin, so that the rotated zone reads all of it bottom to top (Issue #603).

    The check reads the computed style, not the glyphs' boxes, so that it
    holds with the fonts of any runner: `vertical-rl` stands Japanese letters
    upright by default (`text-orientation: mixed`), and the zone's 180° turn
    put them upside down.
    """
    page = app_page
    place(page, "x", "x")
    place(page, MIXED, "y")
    name = zone(page, "y").locator(".chip-name")
    expect(name).to_have_css("writing-mode", "vertical-rl")
    expect(name).to_have_css("text-orientation", "sideways")


def test_wrap_is_a_hook_that_takes_a_drop_on_its_band_and_its_leg(app_page: Page) -> None:
    """Wrap's leg is as long as its band is high, with Facet row 4px below it as the zones are apart; a column dropped on the band or on the leg goes on Wrap."""
    page = app_page
    expect(column(page, "x")).to_be_visible()
    wrap = zone(page, "wrap")
    band = wrap.bounding_box()
    leg = wrap.locator(".wrap-leg").bounding_box()
    row = zone(page, "row").bounding_box()
    assert abs(leg["y"] - (band["y"] + band["height"])) < 1
    assert abs(leg["height"] - band["height"]) < 1
    assert abs(row["y"] - (leg["y"] + leg["height"]) - 4) < 1
    # The leg stands over Facet row, at the band's right end.
    assert abs(leg["x"] + leg["width"] - (band["x"] + band["width"])) < 1
    assert abs(leg["x"] - row["x"]) < 1

    place(page, "x", "x")
    place(page, "y", "y")
    column(page, "color").drag_to(wrap)
    expect(wrap.locator(".chip-name")).to_have_text("color")
    wait_idle(page)
    column(page, "facet").drag_to(wrap.locator(".wrap-leg"))
    expect(wrap.locator(".chip-name")).to_have_text("facet")
    wait_idle(page)


def right(box: dict) -> float:
    """Return the right end of a bounding box."""
    return box["x"] + box["width"]


def test_a_long_name_on_wrap_ends_in_an_ellipsis_inside_its_band(app_page: Page) -> None:
    """A name wider than Wrap's band keeps the band 100px, its outline, leg and Facet row ending with it, and the chip inside it left of the icon (Issue #572)."""
    page = app_page
    expect(column(page, "x")).to_be_visible()
    place(page, LONG, "wrap")
    wrap = zone(page, "wrap")
    band = wrap.bounding_box()
    assert abs(band["width"] - 100) < 1
    for part in [wrap.locator(".wrap-outline"), wrap.locator(".wrap-leg"), zone(page, "row")]:
        assert abs(right(part.bounding_box()) - right(band)) < 1
    chip = wrap.locator(".chip").bounding_box()
    icon = wrap.locator(".zone-icon").bounding_box()
    assert chip["x"] >= band["x"]
    assert right(chip) <= icon["x"] + 1
    name = wrap.locator(".chip-name")
    assert name.evaluate("e => e.scrollWidth > e.clientWidth")
    expect(wrap.locator(".chip")).to_have_attribute("title", LONG)


def test_a_long_name_on_wrap_keeps_the_band_in_a_narrow_window(app_page: Page) -> None:
    """In a 700px window, with a long name on Wrap, the band stays inside the top row and its leg over Facet row (Issue #572)."""
    page = app_page
    page.set_viewport_size({"width": 700, "height": 800})
    expect(column(page, "x")).to_be_visible()
    place(page, "color", "color")
    place(page, LONG, "wrap")
    top = page.locator("#top").bounding_box()
    wrap = zone(page, "wrap")
    band = wrap.bounding_box()
    leg = wrap.locator(".wrap-leg").bounding_box()
    row = zone(page, "row").bounding_box()
    assert abs(band["width"] - 100) < 1
    assert right(band) <= right(top) + 1
    assert abs(leg["x"] - row["x"]) < 1
    assert abs(right(leg) - right(row)) < 1


def test_the_elements_fit_one_row_of_the_narrowest_left_pane(app_page: Page) -> None:
    """At the left pane's narrowest the elements' buttons stand in one row inside it, and two pressed are both on."""
    page = app_page
    expect(column(page, "x")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    handle = page.locator(".left-resize").bounding_box()
    x, y = handle["x"] + handle["width"] / 2, handle["y"] + 100
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 400, y, steps=5)
    page.mouse.up()
    left = page.locator("#left").evaluate(
        "e => ({x: e.getBoundingClientRect().left, inner: e.clientWidth})"
    )
    assert left["inner"] <= 217
    wait_idle(page)
    buttons = page.locator("#elements .element")
    boxes = [buttons.nth(i).bounding_box() for i in range(buttons.count())]
    assert len(boxes) == 5
    assert len({round(box["y"]) for box in boxes}) == 1
    assert boxes[0]["x"] >= left["x"]
    assert boxes[-1]["x"] + boxes[-1]["width"] <= left["x"] + left["inner"]

    for name in ["line", "smooth"]:
        with page.expect_request("**/api/plot"):
            page.locator(f'#elements .element[data-element="{name}"]').click()
        wait_idle(page)
    for name in ["line", "smooth"]:
        expect(page.locator(f'#elements .element[data-element="{name}"]')).to_have_class(
            re.compile(r"\bon\b")
        )


def test_the_left_pane_names_its_parts_by_icons(app_page: Page) -> None:
    """The column list's icon shares the row of its search box, and the filter pane's head names it by an icon."""
    page = app_page
    expect(column(page, "x")).to_be_visible()
    icon = page.locator("#columns .pane-icon")
    expect(icon).to_have_attribute("title", "Columns")
    expect(icon).to_have_attribute("aria-label", "Columns")
    search = page.locator(".column-search").bounding_box()
    assert abs(center(icon.bounding_box())[1] - center(search)[1]) < 2
    expect(page.locator("#filters .pane-icon")).to_have_attribute("aria-label", "Filters")
    expect(page.locator("#columns .pane-head")).to_have_count(0)


def test_a_faint_line_parts_the_figure_from_the_right_column(app_page: Page) -> None:
    """The right column has a 1px line of #e4e4e4 on its left."""
    page = app_page
    side = page.locator("#side").evaluate(
        "e => { const s = getComputedStyle(e); return [s.borderLeftStyle, s.borderLeftWidth, s.borderLeftColor]; }"
    )
    assert side == ["solid", "1px", "rgb(228, 228, 228)"]
