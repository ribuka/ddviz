"""E2E: each zone's history of recent columns, put back with the zone's settings for them (Issue #523)."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.test_axis_tick_angle import place_second
from tests.e2e.test_scatter import (
    PAINTED_PIXEL,
    SETTLED,
    apply_color_bins,
    drop_at,
    place,
    wait_idle,
    watch_errors,
)
from tests.e2e.test_undo import press

pytestmark = pytest.mark.e2e

ROWS = 400
# The palette's first color, and the one picked for the first level.
PALETTE_FIRST = "rgb(31, 119, 180)"
BLACK = "rgb(0, 0, 0)"


@pytest.fixture
def scatter_frame() -> pl.DataFrame:
    """Return x, y and two more numeric columns for X, two numbers to color by and two categorical columns."""
    rng = np.random.default_rng(0)
    return pl.DataFrame(
        {
            "x": rng.normal(0, 1, ROWS),
            "y": rng.normal(0, 1, ROWS),
            "x2": rng.normal(5, 1, ROWS),
            "x3": rng.normal(-5, 1, ROWS),
            "volt": rng.normal(0, 1, ROWS),
            "watt": rng.normal(10, 1, ROWS),
            "kind": rng.choice(["a", "b", "c"], ROWS).tolist(),
            "grade": rng.choice(["p", "q"], ROWS).tolist(),
        }
    )


def chip(page: Page, role: str, index: int = 0) -> Locator:
    """Return the chip at `index` of a role's zone."""
    return page.locator(f'.zone[data-role="{role}"] .chip').nth(index)


def history_menu(page: Page) -> Locator:
    """Return the menu of a zone's history."""
    return page.locator(".zone-history-menu")


def open_history(page: Page, role: str, index: int = 0) -> Locator:
    """Hover the chip at `index` of a role's zone, press its ▾ and return the menu it opens."""
    target = chip(page, role, index)
    target.hover()
    target.locator(".chip-history").click()
    expect(history_menu(page)).to_be_visible()
    return history_menu(page)


def put_back(page: Page, menu: Locator, column: str) -> dict[str, Any]:
    """Pick `column` in the history's menu and return the body of the plot it asks for, once drawn."""
    with page.expect_request("**/api/plot") as request:
        menu.locator(f'[data-column="{column}"]').click()
    expect(menu).to_have_count(0)
    wait_idle(page)
    return request.value.post_data_json


def place_asking(page: Page, column: str, role: str) -> dict[str, Any]:
    """Drop a listed column on a role's zone and return the body of the plot it asks for, once drawn."""
    with page.expect_request("**/api/plot") as request:
        place(page, column, role)
    return request.value.post_data_json


def x_and_y(page: Page) -> None:
    """Draw x against y."""
    place(page, "x", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)


def test_the_history_button_shows_on_hover_and_puts_the_column_back(app_page: Page) -> None:
    """Color's ▾ hides until the chip is hovered or focused; picking the column before puts it back and the replaced one in the history."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    place(page, "kind", "color")
    # Nothing has left Color yet: no ▾.
    expect(chip(page, "color").locator(".chip-history")).to_have_count(0)
    place(page, "grade", "color")
    button = chip(page, "color").locator(".chip-history")
    page.mouse.move(1, 1)
    expect(button).to_be_hidden()
    chip(page, "color").hover()
    expect(button).to_be_visible()
    page.mouse.move(1, 1)
    expect(button).to_be_hidden()
    # The keyboard's focus on the chip's × shows it too.
    chip(page, "color").locator(".chip-remove").focus()
    expect(button).to_be_visible()
    page.evaluate("document.activeElement.blur()")

    menu = open_history(page, "color")
    expect(menu.locator(".scale-menu-item")).to_have_text(["kind"])
    body = put_back(page, menu, "kind")
    assert body["encoding"]["color"] == "kind"
    expect(chip(page, "color").locator(".chip-name")).to_have_text("kind")
    menu = open_history(page, "color")
    expect(menu.locator(".scale-menu-item")).to_have_text(["grade"])
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    assert errors == []


def test_the_intervals_come_back_from_the_history_but_not_from_the_list(app_page: Page) -> None:
    """A numeric color column cut into 5 intervals gets them back from the history; dropped again from the column list, it is a gradient."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    place(page, "volt", "color")
    apply_color_bins(page, page.locator("#legend .colorbar"), "5")
    page.wait_for_function(SETTLED)
    assert place_asking(page, "watt", "color")["color_bins"] is None

    body = put_back(page, open_history(page, "color"), "volt")
    assert body["encoding"]["color"] == "volt"
    assert body["color_bins"]["n"] == 5

    place(page, "watt", "color")
    body = place_asking(page, "volt", "color")
    assert body["encoding"]["color"] == "volt"
    assert body["color_bins"] is None
    assert errors == []


def pick_first_color(page: Page) -> None:
    """Pick black for the first color level in its legend marker's menu."""
    legend = page.locator("#legend")
    legend.locator(".legend-marker").first.click(button="right")
    page.locator(".shape-menu").get_by_text("色", exact=True).hover()
    page.locator('.color-panel .color-cell[title="#000000"]').click()
    expect(legend.locator(".legend-item .swatch").first).to_have_css("background-color", BLACK)


def test_the_colors_picked_come_back_from_the_history_but_not_from_the_list(app_page: Page) -> None:
    """The color picked for a level comes back with its column from the history; dropped again from the column list, the column has the palette's."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    place(page, "kind", "color")
    pick_first_color(page)
    swatch = page.locator("#legend .legend-item .swatch").first
    place(page, "grade", "color")
    expect(swatch).to_have_css("background-color", PALETTE_FIRST)

    put_back(page, open_history(page, "color"), "kind")
    expect(swatch).to_have_css("background-color", BLACK)

    place(page, "grade", "color")
    place(page, "kind", "color")
    expect(swatch).to_have_css("background-color", PALETTE_FIRST)
    assert errors == []


def pick_first_shape(page: Page) -> None:
    """Pick the shape x for the first symbol level in its legend marker's menu, and wait for the plot it asks for."""
    marker = page.locator("#legend .legend-marker").first
    marker.click(button="right")
    page.locator(".shape-menu").get_by_text("形", exact=True).hover()
    with page.expect_request("**/api/plot") as request:
        page.locator('.shape-panel .shape-cell[data-shape="x"]').click()
    assert list(request.value.post_data_json["level_shapes"].values()) == ["x"]
    wait_idle(page)


def test_the_shapes_picked_come_back_from_the_history_but_not_from_the_list(app_page: Page) -> None:
    """The shape picked for a symbol level comes back with its column from the history; dropped again from the column list, none is sent."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    place(page, "grade", "symbol")
    pick_first_shape(page)
    assert place_asking(page, "kind", "symbol")["level_shapes"] is None

    body = put_back(page, open_history(page, "symbol"), "grade")
    assert body["encoding"]["symbol"] == "grade"
    assert list(body["level_shapes"].values()) == ["x"]

    place(page, "kind", "symbol")
    body = place_asking(page, "grade", "symbol")
    assert body["level_shapes"] is None
    assert errors == []


def set_wrap_cols(page: Page, cols: str) -> None:
    """Set the wrap's panels to a row in its form, and wait for the plot it asks for."""
    chip(page, "wrap").click(button="right")
    form = page.locator(".wrap-menu")
    form.get_by_label("指定").check()
    page.locator("#wrap-cols-input").fill(cols)
    with page.expect_request("**/api/plot") as request:
        form.get_by_role("button", name="Apply").click()
    assert request.value.post_data_json["wrap_cols"] == int(cols)
    wait_idle(page)


def test_the_panels_to_a_row_come_back_from_the_history_but_not_from_the_list(app_page: Page) -> None:
    """Wrap's number of panels to a row comes back with its column from the history; dropped again from the column list, it is automatic."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    place(page, "kind", "wrap")
    set_wrap_cols(page, "1")
    assert place_asking(page, "grade", "wrap")["wrap_cols"] is None

    body = put_back(page, open_history(page, "wrap"), "kind")
    assert body["encoding"]["wrap"] == "kind"
    assert body["wrap_cols"] == 1

    place(page, "grade", "wrap")
    body = place_asking(page, "kind", "wrap")
    assert body["wrap_cols"] is None
    assert errors == []


def test_the_history_of_x_replaces_the_axis_of_the_chip_pressed(app_page: Page) -> None:
    """With two columns on X, the second chip's ▾ replaces the second axis alone; the first stays."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    place_second(page, "x2", "x")
    names = page.locator('.zone[data-role="x"] .chip-name')
    expect(names).to_have_text(["x", "x2"])
    # A drop on the middle of the second axis's region replaces it.
    second = chip(page, "x", 1).bounding_box()
    zone = page.locator('.zone[data-role="x"]').bounding_box()
    drop_at(page, "x3", "x", second["x"] + second["width"] / 2 - zone["x"], zone["height"] / 2)
    wait_idle(page)
    expect(names).to_have_text(["x", "x3"])

    menu = open_history(page, "x", 1)
    expect(menu.locator(".scale-menu-item")).to_have_text(["x2"])
    body = put_back(page, menu, "x2")
    assert body["encoding"]["x"] == ["x", "x2"]
    expect(names).to_have_text(["x", "x2"])
    assert errors == []


def test_an_empty_zone_opens_its_history_with_a_right_click(app_page: Page) -> None:
    """An empty Facet row with no history opens nothing on a right click; after its column is removed with ×, the right click opens the history, which places the column picked."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    row = page.locator('.zone[data-role="row"]')
    row.click(button="right")
    expect(history_menu(page)).to_have_count(0)
    expect(page.locator(".zone-menu")).to_have_count(0)

    place(page, "kind", "row")
    with page.expect_request("**/api/plot"):
        chip(page, "row").locator(".chip-remove").click()
    wait_idle(page)
    expect(row.locator(".chip")).to_have_count(0)
    row.click(button="right")
    menu = history_menu(page)
    expect(menu.locator(".scale-menu-item")).to_have_text(["kind"])
    body = put_back(page, menu, "kind")
    assert body["encoding"]["row"] == "kind"
    expect(chip(page, "row").locator(".chip-name")).to_have_text("kind")
    assert errors == []


def test_a_column_put_back_is_one_step_of_undo_and_the_history_is_no_setting(app_page: Page) -> None:
    """Ctrl+Z after a column put back from the history goes back to the column before; the drawing settings (those of the file and the favorites) hold no history."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    place(page, "volt", "color")
    place(page, "watt", "color")
    put_back(page, open_history(page, "color"), "volt")
    # The history now offers watt alone, which no zone holds.
    text = page.evaluate("window.ddvizDrawFile()")
    assert text is not None
    assert "watt" not in text
    assert "history" not in json.dumps(json.loads(text)["settings"]).lower()

    assert press(page, "Control+z")["encoding"]["color"] == "watt"
    expect(chip(page, "color").locator(".chip-name")).to_have_text("watt")
    assert errors == []
