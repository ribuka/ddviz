"""E2E: build a scatter plot by drag and drop and hover over a row."""

from __future__ import annotations

import re
import time
from collections.abc import Callable

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import ConsoleMessage, Locator, Page, Request, Route, expect

from tests.e2e.conftest import TOKEN, close_start_table, wait_columns_counted

pytestmark = pytest.mark.e2e

# Returns a painted pixel of the image layers in client coordinates, or null.
PAINTED_PIXEL = """() => {
  const canvas = document.querySelector("canvas.image-layers");
  if (!canvas || canvas.width === 0) return null;
  const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  const cx = canvas.width / 2;
  const cy = canvas.height / 2;
  let best = null;
  for (let i = 3; i < data.length; i += 4) {
    if (data[i] === 0) continue;
    const p = (i - 3) / 4;
    const x = p % canvas.width;
    const y = Math.floor(p / canvas.width);
    const d = (x - cx) ** 2 + (y - cy) ** 2;
    if (!best || d < best.d) best = { x, y, d };
  }
  if (!best) return null;
  const rect = canvas.getBoundingClientRect();
  const scale = rect.width / canvas.width;
  return { x: rect.left + (best.x + 0.5) * scale, y: rect.top + (best.y + 0.5) * scale };
}"""


# Whether the status shows a result: no plot is being aggregated.
SETTLED = """() => {
  const text = document.querySelector("#status").textContent;
  return text.includes("row") && !text.includes("Aggregating");
}"""


def drawn_task(page: Page) -> str:
    """Return the task of the result the status shows.

    The status marks it in `data-task`; its text may stay the same over a
    new result (the same rows), so tests wait for the mark.
    """
    status = page.locator("#status")
    expect(status).to_have_attribute("data-task", re.compile(r"^\d+$"))
    return status.get_attribute("data-task")


def new_result(page: Page, task: str) -> None:
    """Wait for the status to show a result after the one of `task`."""
    expect(page.locator("#status")).not_to_have_attribute("data-task", task)


# Whether nothing is being aggregated: no conversion covers the page, the
# plot area is not busy (`markBusy` in app.js: a plot in flight, or a result
# of a view or a new size waited for, also before a new size or margin is
# aggregated), and the status shows neither "Aggregating" (the selected rows) nor
# a task's progress (`task N: <stage>`; a result, which may start with its
# task, an error or nothing is fine).
IDLE = r"""() => {
  const text = document.querySelector("#status").textContent;
  return document.getElementById("converting").hidden
    && !document.getElementById("plot").classList.contains("busy")
    && !text.includes("Aggregating")
    && !/^task \d+: [a-z ]+$/.test(text);
}"""
# Waits two frames: a drawn figure may resize the plot area or move the chips
# (`ResizeObserver`, `plotly_afterplot`), which the next frame tells.
FRAMES = "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"


# Longer than plotly's double click (`doubleClickDelay`, 500ms in plotly
# 4.1.1): the first press of a double click reaches plotly, which would count
# it with a previous press within that time.
APART_MS = 600


def wait_apart(page: Page) -> None:
    """Wait until the last mouse press on the plot (`LAST_PRESS` of conftest.py) is `APART_MS` ago."""
    page.wait_for_function(
        f"() => performance.now() - (window.lastPress ?? -Infinity) > {APART_MS}"
    )


def wait_idle(page: Page) -> None:
    """Wait until nothing is aggregated, and still nothing (the same status) two frames later.

    A drop that makes the graph drawable starts a plot, even of numeric Y
    columns alone (a band), and the result drawn may aggregate again for its margin.
    A drag during either is lost (Issue #140).
    """
    status = page.locator("#status")
    for _ in range(20):
        page.wait_for_function(IDLE)
        before = status.text_content()
        page.evaluate(FRAMES)
        if page.evaluate(IDLE) and status.text_content() == before:
            return
    raise AssertionError("the page did not stop aggregating")


def place(page: Page, column: str, role: str) -> None:
    """Drag a column onto a role's zone, check that it landed, and wait for what it starts to be drawn (`wait_idle`)."""
    source = page.locator("#columns .column").filter(
        has=page.get_by_text(column, exact=True)
    )
    zone = page.locator(f'.zone[data-role="{role}"]')
    source.drag_to(zone)
    expect(zone.locator(".chip-name")).to_have_text(column)
    wait_idle(page)


def test_a_scatter_plot_draws_and_hovers(
    app_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """Dropping x and y draws the points on the canvas; hovering one shows its row; the status shows the rows of a result and, while a plot runs, what it does, never the task number (Issue #134)."""
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    expect(page.locator("#empty")).to_be_visible()
    page.evaluate(
        """() => {
          window.statusTexts = [];
          const status = document.querySelector("#status");
          new MutationObserver(() => window.statusTexts.push(status.textContent)).observe(
            status, { childList: true, characterData: true, subtree: true },
          );
        }"""
    )

    # X alone draws its histograms (Issue #460): each drop waits for its
    # plot, so that the pixel is a point, not a bar (Issue #471).
    place(page, "x", "x")
    place(page, "y", "y")

    pixel = page.wait_for_function(PAINTED_PIXEL).json_value()
    expect(page.locator("#empty")).to_be_hidden()
    # The default limit of the hover files leaves every column in.
    expect(page.locator("#hover-warning")).to_be_hidden()

    page.mouse.move(pixel["x"], pixel["y"])
    label = page.locator("#hover-label")
    expect(label).to_be_visible()
    expect(label).to_contain_text("Row: ")
    lines = dict(line.split(": ", 1) for line in label.inner_text().splitlines())
    row = scatter_frame.row(int(lines["Row"]), named=True)
    for column in ["x", "y"]:
        assert float(lines[column]) == pytest.approx(row[column], rel=1e-5)
    # Without a color column the pixel's count names no series ("None" once).
    assert re.fullmatch(r"\d+ rows?", lines["This pixel"])

    rows = scatter_frame.filter(pl.col("x").is_finite(), pl.col("y").is_finite()).height
    status = page.locator("#status")
    expect(status).to_have_text(f"{rows:,} rows")
    task = drawn_task(page)
    # Coloring keeps the rows: the new result is known by its task.
    place(page, "color", "color")
    new_result(page, task)
    page.wait_for_function(SETTLED)
    expect(status).to_have_text(f"{rows:,} rows")
    texts = page.evaluate("window.statusTexts")
    assert any(text.endswith("…") for text in texts), texts
    assert not any(re.search(r"task\s*\d", text) for text in texts), texts


# Panels in the top row of the plotted figure, or null before one.
TOP_ROW_PANELS = """() => {
  const layout = document.getElementById("plot").layout;
  if (!layout?.yaxis) return null;
  const top = layout.yaxis.domain[1];
  return ["", "2", "3"].filter((s) => layout[`yaxis${s}`]?.domain[1] === top).length;
}"""


def wait_top_row(page: Page, n: int) -> None:
    """Wait until the figure puts `n` panels in its top row."""
    page.wait_for_function(f"() => ({TOP_ROW_PANELS})() === {n}")


def test_the_wrap_form_sets_the_panels_to_a_row(app_page: Page) -> None:  # noqa: PLR0915
    """A column on Wrap removes Facet column's and draws a panel per level, labeled by the level; a right click on Wrap opens the form of the panels to a row: a draft until applied, checked, and replotted only for a new number."""
    page = app_page
    plots: list[str] = []
    page.on(
        "request",
        lambda r: plots.append(r.url) if r.url.endswith("/api/plot") else None,
    )
    expect(page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    wrap = page.locator('.zone[data-role="wrap"]')
    form = page.locator(".wrap-menu")
    automatic = form.get_by_role("radio", name=re.compile("^Auto"))
    manual = form.get_by_role("radio", name="Custom")
    field = form.get_by_label("Panels")
    error = form.locator(".wrap-menu-error")

    # An empty Wrap opens nothing.
    wrap.click(button="right")
    expect(form).to_have_count(0)

    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "facet", "col")
    place(page, "color", "wrap")
    expect(page.locator('.zone[data-role="col"] .chip')).to_have_count(0)
    page.wait_for_function(PAINTED_PIXEL)
    # The row of a null color is a panel of its own (`test_nulls.py`).
    expect(page.locator("#plot .annotation-text")).to_have_text(
        ["a", "b", "c", "(null)"]
    )
    # The zone shows no number to a row.
    expect(wrap.locator("input")).to_have_count(0)
    expect(wrap).not_to_contain_text("Auto")
    wrap.locator(".chip-name").click(button="right")
    expect(form).to_be_visible()
    expect(form.locator(".scale-menu-heading")).to_have_text("Panels per row")
    # Three levels from here on.
    form.get_by_role("checkbox", name="Show null rows").uncheck()
    expect(page.locator("#plot .annotation-text")).to_have_text(["a", "b", "c"])
    page.wait_for_function(SETTLED)
    label = form.locator(".wrap-menu-choice").first
    expect(label).to_have_text(re.compile(r"^Auto \(\d+\)$"))
    auto = int(re.search(r"\d+", label.inner_text()).group())
    wait_top_row(page, auto)
    expect(automatic).to_be_checked()
    expect(field).to_be_disabled()
    expect(field).to_have_value("")
    # The form stays in the window, though Wrap lies at its right edge.
    box = form.bounding_box()
    width = page.viewport_size["width"]
    assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= width

    # A bad number shows the error and keeps the plot (the numbers taken:
    # `tests/js/test_wrapmenu.py`).
    manual.check()
    expect(field).to_be_enabled()
    count = len(plots)
    field.fill("0")
    field.press("Enter")
    expect(error).to_have_text("Enter an integer from 1 to 9007199254740991")
    expect(form).to_be_visible()
    page.wait_for_timeout(300)
    assert len(plots) == count
    wait_top_row(page, auto)

    # A good number with blanks and leading zeros, by the apply button: one to a row.
    field.fill(" 01 ")
    expect(error).to_be_hidden()
    form.get_by_role("button", name="Apply").click()
    expect(form).to_have_count(0)
    wait_top_row(page, 1)
    page.wait_for_function(SETTLED)
    assert len(plots) == count + 1

    # Reopened on the room beside the chip: the number set, as an integer.
    zone = wrap.bounding_box()
    assert zone is not None
    wrap.click(
        button="right", position={"x": zone["width"] - 4, "y": zone["height"] / 2}
    )
    expect(manual).to_be_checked()
    expect(field).to_have_value("1")
    # Still the automatic number of the size, not the one set.
    expect(label).to_have_text(f"Auto ({auto})")

    # Escape, a click outside and another right click drop the draft.
    automatic.check()
    page.keyboard.press("Escape")
    expect(form).to_have_count(0)
    wrap.locator(".chip-name").click(button="right")
    expect(field).to_have_value("1")
    field.fill("2")
    page.locator('.zone[data-role="col"]').click()
    expect(form).to_have_count(0)
    wrap.locator(".chip-name").click(button="right")
    field.fill("3")
    # Above the form, which opened at the middle of the chip.
    wrap.click(button="right", position={"x": 2, "y": 1})
    expect(form).to_have_count(1)
    expect(field).to_have_value("1")
    # The same number again plots nothing.
    field.press("Enter")
    expect(form).to_have_count(0)
    page.wait_for_timeout(300)
    assert len(plots) == count + 1

    # More than the levels: three to a row, the number set kept.
    wrap.locator(".chip-name").click(button="right")
    field.fill("10")
    field.press("Enter")
    wait_top_row(page, 3)
    page.wait_for_function(SETTLED)
    wrap.locator(".chip-name").click(button="right")
    expect(field).to_have_value("10")

    # Back to automatic, applied by Enter on the choice.
    automatic.check()
    expect(field).to_be_disabled()
    expect(field).to_have_value("")
    automatic.press("Enter")
    expect(form).to_have_count(0)
    wait_top_row(page, auto)
    page.wait_for_function(SETTLED)

    # A new size gives a new automatic number, shown while one is set.
    wrap.locator(".chip-name").click(button="right")
    manual.check()
    field.fill("1")
    field.press("Enter")
    wait_top_row(page, 1)
    page.wait_for_function(SETTLED)
    size = page.viewport_size
    width = "document.getElementById('plot').layout.width"
    before = page.evaluate(width)
    page.set_viewport_size({"width": 1280, "height": 400})
    page.wait_for_function(f"{width} !== {before}")
    page.wait_for_function(SETTLED)
    wait_top_row(page, 1)
    wrap.locator(".chip-name").click(button="right")
    resized = int(re.search(r"\d+", label.inner_text()).group())
    assert resized != auto
    automatic.check()
    automatic.press("Enter")
    wait_top_row(page, resized)
    page.wait_for_function(SETTLED)
    page.set_viewport_size(size)
    wait_top_row(page, auto)
    page.wait_for_function(SETTLED)

    # Without X and Y there is no figure (X alone draws its histograms,
    # Issue #460): no number shown, the setting kept and used by the next
    # plot.
    page.locator('.zone[data-role="y"] .chip-remove').click()
    wait_idle(page)
    page.locator('.zone[data-role="x"] .chip-remove').click()
    expect(page.locator("#empty")).to_be_visible()
    count = len(plots)
    wrap.locator(".chip-name").click(button="right")
    expect(label).to_have_text("Auto")
    manual.check()
    field.fill("2")
    field.press("Enter")
    page.wait_for_timeout(300)
    assert len(plots) == count
    expect(page.locator("#empty")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    wait_top_row(page, 2)
    # Another column elsewhere keeps the number.
    place(page, "facet", "symbol")
    wait_top_row(page, 2)

    # A wrap column whose plot fails (too many levels) closes the form and
    # keeps the column and the number (Issue #101).
    wrap.locator(".chip-name").click(button="right")
    expect(form).to_be_visible()
    page.locator("#columns .column").filter(
        has=page.get_by_text("label", exact=True)
    ).drag_to(wrap)
    expect(form).to_have_count(0)
    expect(page.locator("#status")).to_have_class("notice-error")
    expect(wrap.locator(".chip-name")).to_have_text("color")
    # The error's toast lies over Wrap.
    toasts = page.locator("#toasts .toast")
    toasts.get_by_role("button", name="Close").click()
    expect(toasts).to_have_count(0)
    wrap.locator(".chip-name").click(button="right")
    expect(field).to_have_value("2")
    page.keyboard.press("Escape")
    wait_top_row(page, 2)
    # Another wrap column goes back to automatic.
    place(page, "facet", "wrap")
    wrap.locator(".chip-name").click(button="right")
    expect(automatic).to_be_checked()


def test_box_plots_draw_over_the_bands_and_hover(
    app_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """A text column on X draws a band per level, ticked with its names, with points on, box plots off and smoothing lines unavailable; the box plot icon draws a box per level; without points, hovering a box shows its numbers; a numeric X turns box plots off."""
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    # X alone draws its histograms (Issue #460): each drop waits for its
    # plot, so that the painted pixels are the bands' points (Issue #471).
    place(page, "color", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)
    expect(page.locator("#plot .xtick text")).to_have_text(["a", "b", "c"])
    icons = page.locator("#elements .element")
    expect(icons).to_have_count(6)
    points, box = (
        page.locator('#elements .element[data-element="points"]'),
        page.locator('#elements .element[data-element="box"]'),
    )
    expect(points).to_have_attribute("aria-pressed", "true")
    expect(box).to_be_enabled()
    expect(box).to_have_attribute("aria-pressed", "false")
    # A categorical x has no smoothing lines, but lines (Issue #192).
    expect(page.locator('#elements .element[data-element="smooth"]')).to_be_disabled()
    expect(page.locator('#elements .element[data-element="line"]')).to_be_enabled()
    # Histograms too: they take any X and Y column (Issue #459).
    expect(page.locator('#elements .element[data-element="hist"]')).to_be_enabled()
    # Bar charts too: a categorical X and a numeric Y on a linear axis (Issue #652).
    expect(page.locator('#elements .element[data-element="bar"]')).to_be_enabled()
    # Points are the only element drawn: they stay on.
    points.click()
    expect(points).to_have_attribute("aria-pressed", "true")
    box.click()
    expect(box).to_have_attribute("aria-pressed", "true")
    points.click()
    expect(points).to_have_attribute("aria-pressed", "false")
    # Box plots are the only element drawn: they stay on.
    box.click()
    expect(box).to_have_attribute("aria-pressed", "true")

    values = scatter_frame.filter(pl.col("color") == "b", pl.col("y").is_finite())["y"]
    median = float(values.median())
    # The middle of the band of b, at its median, once the boxes are drawn.
    at = page.wait_for_function(
        """(median) => {
          const gd = document.getElementById("plot");
          const full = gd._fullLayout;
          if (!full?.xaxis || !document.querySelector("#status").textContent.includes("row")) return null;
          const rect = gd.getBoundingClientRect();
          return {
            x: rect.left + full.xaxis._offset + full.xaxis.l2p(1),
            y: rect.top + full.yaxis._offset + full.yaxis.l2p(median),
          };
        }""",
        arg=median,
    ).json_value()
    label = page.locator("#hover-label")
    expect(label).to_be_hidden()
    page.mouse.move(at["x"], at["y"])
    expect(label).to_be_visible()
    lines = dict(line.split(": ", 1) for line in label.inner_text().splitlines())
    assert lines["color"] == "b"
    assert int(lines["Rows"].replace(",", "")) == values.len()
    assert float(lines["50%"]) == pytest.approx(median, rel=1e-5)

    # A numeric column on X cannot have box plots: the points come back.
    source = columns.filter(has=page.get_by_text("x", exact=True))
    source.drag_to(page.locator('.zone[data-role="x"] .chip'))
    expect(page.locator('.zone[data-role="x"] .chip-name')).to_have_text("x")
    expect(box).to_be_disabled()
    expect(box).to_have_attribute("aria-pressed", "false")
    expect(points).to_have_attribute("aria-pressed", "true")


def test_box_plots_without_x_lie_in_one_band(
    app_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """With Y alone, points lie in one band; box plots side by side are ticked by series and hover without an x line."""
    page = app_page
    expect(page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    place(page, "y", "y")
    place(page, "color", "color")
    page.wait_for_function(PAINTED_PIXEL)
    expect(page.locator("#plot .xtick text")).to_have_count(0)
    points, box = (
        page.locator('#elements .element[data-element="points"]'),
        page.locator('#elements .element[data-element="box"]'),
    )
    expect(box).to_be_enabled()
    expect(page.locator('#elements .element[data-element="smooth"]')).to_be_disabled()
    box.click()
    # The row of a null color is a series of its own (Show null rows).
    expect(page.locator("#plot .xtick text")).to_have_text(["a", "b", "c", "(null)"])
    points.click()
    expect(points).to_have_attribute("aria-pressed", "false")

    values = scatter_frame.filter(pl.col("color") == "b", pl.col("y").is_finite())["y"]
    median = float(values.median())
    # The box of b lies under its tick, the second of the band's.
    at = page.wait_for_function(
        """(median) => {
          const gd = document.getElementById("plot");
          const full = gd._fullLayout;
          const status = document.querySelector("#status").textContent;
          if (!full?.xaxis || !status.includes("outliers")) return null;
          const rect = gd.getBoundingClientRect();
          return {
            x: rect.left + full.xaxis._offset + full.xaxis.l2p(full.xaxis.tickvals[1]),
            y: rect.top + full.yaxis._offset + full.yaxis.l2p(median),
          };
        }""",
        arg=median,
    ).json_value()
    label = page.locator("#hover-label")
    page.mouse.move(at["x"], at["y"])
    expect(label).to_be_visible()
    lines = dict(line.split(": ", 1) for line in label.inner_text().splitlines())
    # The one band is no column: the series comes first.
    assert next(iter(lines)) == "color"
    assert lines["color"] == "b"
    assert int(lines["Rows"].replace(",", "")) == values.len()
    assert float(lines["50%"]) == pytest.approx(median, rel=1e-5)


def test_smoothing_lines_draw_alone_and_change_their_method(app_page: Page) -> None:
    """The smoothing line icon draws a line per series; without points only the lines are painted; its menu picks another method, which plots again."""
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    for column, role in [("y", "y"), ("color", "color")]:
        place(page, column, role)
    page.wait_for_function(PAINTED_PIXEL)
    points, smooth = (
        page.locator('#elements .element[data-element="points"]'),
        page.locator('#elements .element[data-element="smooth"]'),
    )
    expect(smooth).to_be_enabled()
    expect(smooth).to_have_attribute("title", re.compile("GCV"))
    smooth.click()
    expect(smooth).to_have_attribute("aria-pressed", "true")
    points.click()
    expect(points).to_have_attribute("aria-pressed", "false")
    status = page.locator("#status")
    expect(status).to_contain_text("no points drawn")
    page.wait_for_function(PAINTED_PIXEL)
    task = drawn_task(page)

    smooth.click(button="right")
    menu = page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-item.checked").first).to_have_text(
        "GCV smoothing spline"
    )
    menu.get_by_text("lowess", exact=True).click()
    expect(menu).to_have_count(0)
    expect(smooth).to_have_attribute("title", re.compile("lowess, frac = 2/3"))
    new_result(page, task)
    expect(status).to_contain_text("no points drawn")
    page.wait_for_function(PAINTED_PIXEL)


def keyword_frame() -> pl.DataFrame:
    """Return 2000 rows of x, y and a label of one level per row, a few of which hold the keywords abc and 123."""
    rng = np.random.default_rng(0)
    n = 2000
    labels = ["ABC-123", "123-abc", "ABC", "abc-12"]
    return pl.DataFrame(
        {
            "x": rng.normal(0, 1, n),
            "y": rng.normal(0, 1, n),
            "label": labels + [f"r{i}" for i in range(len(labels), n)],
        }
    )


@pytest.mark.parametrize("scatter_frame", [keyword_frame()])
def test_a_column_with_too_many_levels_filters_by_contained_text(
    app_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """The label column, one level per row, switched to its text box (Contains); the plot then draws only the rows whose label holds every keyword, in any case and order; a blank box keeps every row."""
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    source = columns.filter(has=page.get_by_text("label", exact=True))
    source.drag_to(page.locator("#filters"))
    card = page.locator(".filter-card")
    # Its 2000 levels are few enough to search: the card starts with them.
    card.locator('.filter-mode [data-mode="contains"]').click()
    expect(card).to_contain_text("Filter 2,000 levels by text")
    status = page.locator("#status")
    task = drawn_task(page)
    box = card.locator(".filter-contains input")
    # The Enter that commits an IME conversion keeps the box in use.
    box.focus()
    box.evaluate(
        """(box) => box.dispatchEvent(new KeyboardEvent("keydown", {
          key: "Enter", keyCode: 229, isComposing: true, bubbles: true,
        }))"""
    )
    expect(box).to_be_focused()
    box.fill("r12")
    box.press("Enter")
    new_result(page, task)
    expect(status).to_contain_text(" (filtered)")
    page.wait_for_function(SETTLED)
    kept = scatter_frame.filter(
        pl.col("label").str.contains("r12", literal=True),
        pl.col("x").is_finite(),
        pl.col("y").is_finite(),
    ).height
    expect(status).to_have_text(f"{kept:,} rows (filtered)")

    # Every keyword, in any case and order: ABC-123 and 123-abc stay.
    task = drawn_task(page)
    box.fill("  abc 123 ")
    box.press("Enter")
    new_result(page, task)
    page.wait_for_function(SETTLED)
    expect(status).to_have_text("2 rows (filtered)")

    # A blank box sends no condition.
    task = drawn_task(page)
    box.fill("   ")
    box.press("Enter")
    new_result(page, task)
    page.wait_for_function(SETTLED)
    expect(status).to_have_text(f"{scatter_frame.height:,} rows")
    # Its "…" menu has "Create flag…" and "Stash" alone: no "Sort by" (Issue #679, #680).
    card.get_by_role("button", name="Card actions").click()
    expect(page.locator(".filter-card-actions .scale-menu-item")).to_have_text(["Create flag…", "Stash"])
    page.keyboard.press("Escape")


# Requests that aggregate a plot.
AGGREGATING = ("/api/plot", "/api/overview", "/api/view")


def test_the_levels_of_a_card_sort_by_name_or_count(app_page: Page) -> None:  # noqa: PLR0915
    """"Sort by" puts the levels in the order of their counts and back, keeping the ticks and aggregating nothing; Escape and a click outside close it; a numeric card's "…" menu has "Stash" alone (Issue #679)."""
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    filters = page.locator("#filters")
    columns.filter(has=page.get_by_text("x", exact=True)).drag_to(filters)
    columns.filter(has=page.get_by_text("color", exact=True)).drag_to(filters)
    cards = page.locator(".filter-card")
    expect(cards).to_have_count(2)
    card = cards.nth(1)
    # The levels; color's (null) row stays last in either order.
    levels = card.locator(".filter-level:not(.filter-null)")
    names = levels.locator(".filter-level-name")
    every = card.locator(".filter-level-name")
    expect(names).to_have_text(["a", "b", "c"])
    cards.nth(0).get_by_role("button", name="Card actions").click()
    expect(page.locator(".filter-card-actions .scale-menu-item")).to_have_text(["Create flag…", "Stash"])
    page.keyboard.press("Escape")
    status = page.locator("#status")
    task = drawn_task(page)
    card.locator(".filter-level").filter(
        has=page.get_by_text("b", exact=True)
    ).locator("input").check()
    new_result(page, task)
    page.wait_for_function(SETTLED)
    ticked = card.locator(".filter-level input:checked")
    expect(ticked).to_have_count(1)
    task = drawn_task(page)
    counts = dict(
        zip(
            names.all_inner_texts(),
            (
                int(t.replace(",", ""))
                for t in levels.locator(".filter-level-count").all_inner_texts()
            ),
            strict=True,
        )
    )
    by_count = sorted(counts, key=lambda name: -counts[name])
    assert by_count != ["a", "b", "c"]

    requests: list[str] = []
    page.on(
        "request",
        lambda r: requests.append(r.url) if r.url.endswith(AGGREGATING) else None,
    )
    button = card.get_by_role("button", name="Card actions")
    button.click()
    menu = page.locator(".filter-card-actions")
    expect(menu.locator(".scale-menu-heading")).to_have_text("Sort by")
    expect(menu.locator(".scale-menu-item")).to_have_text(["Name", "Count", "Create flag…", "Stash"])
    expect(menu.locator(".scale-menu-item.checked")).to_have_text("Name")
    menu.get_by_text("Count", exact=True).click()
    expect(menu).to_have_count(0)
    expect(names).to_have_text(by_count)
    expect(every).to_have_text([*by_count, "(null)"])
    checked = card.locator(".filter-level").filter(has=page.locator("input:checked"))
    expect(checked.locator(".filter-level-name")).to_have_text(["b"])
    button.click()
    expect(menu.locator(".scale-menu-item.checked")).to_have_text("Count")
    # Count again changes nothing.
    menu.get_by_text("Count", exact=True).click()
    expect(names).to_have_text(by_count)

    button.click()
    expect(menu).to_have_count(1)
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    button.click()
    expect(menu).to_have_count(1)
    page.locator("#status").click()
    expect(menu).to_have_count(0)
    button.click()
    menu.get_by_text("Name", exact=True).click()
    expect(names).to_have_text(["a", "b", "c"])
    page.wait_for_timeout(600)
    assert requests == []
    expect(status).to_have_attribute("data-task", task)
    expect(ticked).to_have_count(1)

    # A button at the bottom of the window opens the menu above it, within the window.
    height = page.viewport_size["height"]
    button.evaluate(
        "(b, h) => Object.assign(b.style, { position: 'fixed', top: `${h - 22}px`, left: '40px' })",
        height,
    )
    button.click()
    box = menu.bounding_box()
    assert box["y"] >= 0 and box["y"] + box["height"] <= height
    menu.get_by_text("Count", exact=True).click()
    expect(names).to_have_text(by_count)
    button.evaluate("(b) => b.removeAttribute('style')")

    # Another card's button switches to its own menu; its own button closes it.
    columns.filter(has=page.get_by_text("facet", exact=True)).drag_to(filters)
    expect(cards).to_have_count(3)
    other = cards.nth(2).get_by_role("button", name="Card actions")
    expect(cards.nth(2).locator(".filter-level-name")).to_have_text(["p", "q"])
    button.click()
    expect(menu.locator(".scale-menu-item.checked")).to_have_text("Count")
    other.click()
    expect(menu).to_have_count(1)
    expect(menu.locator(".scale-menu-item.checked")).to_have_text("Name")
    other.click()
    expect(menu).to_have_count(0)

    # A card placed again starts by name.
    card.locator(".filter-card-remove").click()
    columns.filter(has=page.get_by_text("color", exact=True)).drag_to(filters)
    expect(cards.nth(2).locator(".filter-level-name")).to_have_text(
        ["a", "b", "c", "(null)"]
    )


def test_symbol_draws_shapes_with_a_legend_of_their_own(app_page: Page) -> None:  # noqa: PLR0915
    """Symbol without a color column draws its levels in shapes of 7 px and one color, with the shape legend alone, whose markers change a level's shape; beside color, a legend of shapes toggled on its own, a marker's menu changes its level's size, the points' icon every level's."""
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)
    one_color = page.evaluate(OPAQUE_COLORS)
    assert len(one_color) == 1
    place(page, "facet", "symbol")
    page.wait_for_function(PAINTED_PIXEL)
    legend = page.locator("#legend")
    items = legend.locator(".legend-item")
    shapes = items.filter(has=page.locator("canvas"))
    # The shape legend alone: every item is a shape, under the one title.
    expect(shapes).to_have_count(2)
    expect(items).to_have_count(2)
    expect(legend.locator(".legend-title")).to_have_text("facet")
    expect(shapes.first.locator("canvas")).to_have_attribute("width", "7")
    expect(shapes.nth(1).locator("canvas")).to_have_attribute("width", "7")
    assert page.evaluate(OPAQUE_COLORS) == one_color
    task = drawn_task(page)
    marker = shapes.nth(1).locator(".legend-marker")
    marker.click(button="right")
    menu = page.locator(".shape-menu")
    menu.get_by_text("Shape", exact=True).hover()
    panel = page.locator(".shape-panel")
    expect(panel.locator(".shape-cell.current")).to_have_attribute(
        "data-shape", "square"
    )
    panel.locator('.shape-cell[data-shape="x"]').click()
    new_result(page, task)
    page.wait_for_function(SETTLED)
    marker.click(button="right")
    menu.get_by_text("Shape", exact=True).hover()
    expect(panel.locator(".shape-cell.current")).to_have_attribute("data-shape", "x")
    page.keyboard.press("Escape")
    assert page.evaluate(OPAQUE_COLORS) == one_color

    place(page, "color", "color")
    page.wait_for_function(PAINTED_PIXEL)
    expect(legend.locator(".legend-title")).to_have_text(["color", "facet"])
    expect(shapes).to_have_count(2)
    expect(shapes.first.locator("canvas")).to_have_attribute("width", "7")

    shapes.first.click()
    expect(shapes.first).to_have_class(re.compile("inactive"))
    expect(legend.locator(".legend-item.inactive")).to_have_count(1)

    task = drawn_task(page)
    marker.click(button="right")
    expect(menu.locator(".scale-menu-heading")).to_have_text(
        re.compile('^Size of shape ".+"$')
    )
    expect(menu.locator(".scale-menu-item.checked")).to_have_text("7 px")
    menu.get_by_text("11 px", exact=True).click()
    expect(menu).to_have_count(0)
    new_result(page, task)
    page.wait_for_function(SETTLED)
    # Only that level's shapes grow.
    expect(shapes.nth(1).locator("canvas")).to_have_attribute("width", "11")
    expect(shapes.first.locator("canvas")).to_have_attribute("width", "7")
    page.wait_for_function(PAINTED_PIXEL)
    points = page.locator('#elements .element[data-element="points"]')
    expect(points).to_have_attribute("title", re.compile("7–11 px"))

    # The points' icon sizes every level, dropping the level's own size.
    task = drawn_task(page)
    points.click(button="right")
    expect(menu.locator(".scale-menu-heading")).to_have_text("Point size (all series)")
    # The size of every series is still 7 px; picking it drops the level's 11 px.
    expect(menu.locator(".scale-menu-item.checked")).to_have_count(0)
    menu.get_by_text("7 px", exact=True).click()
    new_result(page, task)
    page.wait_for_function(SETTLED)
    expect(shapes.nth(1).locator("canvas")).to_have_attribute("width", "7")
    expect(shapes.first.locator("canvas")).to_have_attribute("width", "7")
    expect(points).to_have_attribute("title", re.compile(r"\(7 px\)"))



def test_a_symbol_level_takes_a_shape_picked_on_its_marker(app_page: Page) -> None:  # noqa: PLR0915
    """A symbol item's marker opens a menu whose shape panel redraws the level in another shape; another symbol column drops it."""
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    for column, role in [("y", "y"), ("color", "color"), ("facet", "symbol")]:
        place(page, column, role)
    page.wait_for_function(PAINTED_PIXEL)
    legend = page.locator("#legend")
    shapes = legend.locator(".legend-item").filter(has=page.locator("canvas"))
    expect(shapes).to_have_count(2)
    sample = shapes.nth(1).locator("canvas")
    before = sample.evaluate("(canvas) => canvas.toDataURL()")
    marker = shapes.nth(1).locator(".legend-marker")
    expect(marker).to_have_attribute(
        "title", "Right-click to change this level's shape and size"
    )

    # The color legend's markers have no shape item.
    legend.locator(".legend-marker").first.click(button="right")
    menu = page.locator(".shape-menu")
    expect(menu.locator(".color-item")).to_have_count(1)
    expect(menu.locator(".shape-item")).to_have_count(0)
    page.keyboard.press("Escape")

    task = drawn_task(page)
    marker.click(button="right")
    expect(menu.locator(".scale-menu-item").first).to_have_text("Shape")
    expect(menu.locator(".scale-menu-item.checked")).to_have_text("7 px")
    menu.get_by_text("Shape", exact=True).hover()
    panel = page.locator(".shape-panel")
    expect(panel).to_be_visible()
    expect(panel.locator(".shape-cell")).to_have_count(12)
    # The second level takes the second shape.
    expect(panel.locator(".shape-cell.current")).to_have_attribute(
        "data-shape", "square"
    )
    # Away to a size, the panel closes.
    menu.get_by_text("9 px", exact=True).hover()
    expect(panel).to_have_count(0)
    menu.get_by_text("Shape", exact=True).hover()
    panel.locator('.shape-cell[data-shape="x"]').click()
    expect(menu).to_have_count(0)
    new_result(page, task)
    page.wait_for_function(SETTLED)
    page.wait_for_function(PAINTED_PIXEL)
    assert sample.evaluate("(canvas) => canvas.toDataURL()") != before

    marker.click(button="right")
    menu.get_by_text("Shape", exact=True).hover()
    expect(panel.locator(".shape-cell.current")).to_have_attribute("data-shape", "x")
    # The size stays as it was.
    expect(menu.locator(".scale-menu-item.checked")).to_have_text("7 px")
    task = drawn_task(page)
    panel.get_by_text("Reset to default shape").click()
    new_result(page, task)
    page.wait_for_function(SETTLED)
    assert sample.evaluate("(canvas) => canvas.toDataURL()") == before

    # The shape stays while the symbol column does, and goes with another.
    marker.click(button="right")
    menu.get_by_text("Shape", exact=True).hover()
    panel.locator('.shape-cell[data-shape="x"]').click()
    page.wait_for_function(SETTLED)
    assert sample.evaluate("(canvas) => canvas.toDataURL()") != before
    page.locator('.zone[data-role="color"] .chip-remove').click()
    page.wait_for_function(SETTLED)
    place(page, "color", "symbol")
    place(page, "facet", "symbol")
    place(page, "color", "color")
    page.wait_for_function(PAINTED_PIXEL)
    assert sample.evaluate("(canvas) => canvas.toDataURL()") == before


# The colors of the opaque pixels of the image layers, as "r,g,b".
OPAQUE_COLORS = """() => {
  const canvas = document.querySelector("canvas.image-layers");
  const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  const colors = new Set();
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] === 255) colors.add(`${data[i]},${data[i + 1]},${data[i + 2]}`);
  }
  return [...colors];
}"""


# Whether the image layers have a pixel of the color [r, g, b].
HAS_COLOR = """([r, g, b]) => {
  const canvas = document.querySelector("canvas.image-layers");
  const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] === 255 && data[i] === r && data[i + 1] === g && data[i + 2] === b) return true;
  }
  return false;
}"""


def test_a_color_level_takes_a_color_picked_on_its_marker(app_page: Page) -> None:  # noqa: PLR0915
    """A color item's marker opens a menu whose color panel recolors the level without aggregating; another color column drops it, and an interval's marker opens the scale's menu."""
    page = app_page
    plots: list[str] = []
    page.on("request", lambda r: plots.append(r.url) if "/api/plot" in r.url else None)
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    # The images land after the status: the drop waits for them.
    page.wait_for_function(PAINTED_PIXEL)
    place(page, "color", "color")
    page.wait_for_function(PAINTED_PIXEL)
    legend = page.locator("#legend")
    swatch = legend.locator(".legend-item .swatch").first
    expect(swatch).to_have_css("background-color", "rgb(31, 119, 180)")
    marker = legend.locator(".legend-marker").first
    expect(marker).to_have_attribute("title", "Right-click to change the color and the marker size")

    marker.click(button="right")
    menu = page.locator(".shape-menu")
    menu.get_by_text("Color", exact=True).hover()
    panel = page.locator(".color-panel")
    expect(panel).to_be_visible()
    # Hues in columns, five shades under them and a row of grays.
    expect(panel.locator(".color-cell")).to_have_count(70)
    expect(panel.locator(".color-cell.current")).to_have_attribute("title", "#1f77b4")
    expect(panel.get_by_text("More colors…")).to_be_visible()
    # Away to a size, the panel closes; back on the color, it opens again.
    menu.get_by_text("9 px", exact=True).hover()
    expect(panel).to_have_count(0)
    menu.get_by_text("Color", exact=True).hover()
    asked = len(plots)
    panel.locator('.color-cell[title="#000000"]').click()
    expect(menu).to_have_count(0)
    expect(swatch).to_have_css("background-color", "rgb(0, 0, 0)")
    page.wait_for_function(HAS_COLOR, arg=[0, 0, 0])
    assert len(plots) == asked

    marker.click(button="right")
    menu.get_by_text("Color", exact=True).hover()
    expect(panel.locator(".color-cell.current")).to_have_attribute("title", "#000000")
    panel.get_by_text("Reset to default color").click()
    expect(swatch).to_have_css("background-color", "rgb(31, 119, 180)")
    page.wait_for_function(f"() => !({HAS_COLOR})([0, 0, 0])")
    assert len(plots) == asked

    # The code field is in HEX from the start: a bad code is marked, a good
    # one (with or without "#", 3 or 6 digits) is picked with Enter.
    marker.click(button="right")
    menu.get_by_text("Color", exact=True).hover()
    code = panel.locator(".color-hex-input")
    expect(code).to_have_value("#1f77b4")
    code.fill("#12345")
    code.press("Enter")
    expect(code).to_have_class(re.compile("invalid"))
    expect(menu).to_be_visible()
    code.fill("0f0")
    code.press("Enter")
    expect(menu).to_have_count(0)
    expect(swatch).to_have_css("background-color", "rgb(0, 255, 0)")
    page.wait_for_function(HAS_COLOR, arg=[0, 255, 0])
    assert len(plots) == asked

    # The color stays while the color column does, and goes with another.
    marker.click(button="right")
    menu.get_by_text("Color", exact=True).hover()
    panel.locator('.color-cell[title="#000000"]').click()
    expect(swatch).to_have_css("background-color", "rgb(0, 0, 0)")
    place(page, "facet", "color")
    expect(swatch).to_have_css("background-color", "rgb(31, 119, 180)")
    place(page, "color", "color")
    expect(swatch).to_have_css("background-color", "rgb(31, 119, 180)")

    # The intervals of a numeric column take the scale's colors: their
    # markers open the scale's menu.
    place(page, "x", "color")
    apply_color_bins(page, legend.locator(".colorbar"), "3")
    page.wait_for_function(SETTLED)
    # The title is the column's name alone, without how it is cut.
    expect(legend.locator(".legend-title")).to_have_text("x")
    marker = legend.locator(".legend-marker").first
    expect(marker).to_have_attribute("title", "Right-click to change the coloring")
    marker.click(button="right")
    menu = page.locator(".scale-menu")
    expect(menu.get_by_label("Intervals")).to_have_value("3")
    expect(menu.get_by_text("Point size (all series)")).to_be_visible()
    expect(menu.get_by_text("Colors", exact=True)).to_be_visible()
    expect(page.locator(".color-panel")).to_have_count(0)


def watch_color_bins(page: Page) -> list[object]:
    """Collect the ``color_bins`` of each plot request from now on."""
    asked: list[object] = []

    def request(r: Request) -> None:
        if r.method == "POST" and r.url.endswith("/api/plot"):
            asked.append(r.post_data_json.get("color_bins"))

    page.on("request", request)
    return asked


def test_the_number_of_intervals_is_typed_applied_and_dropped(app_page: Page) -> None:  # noqa: PLR0915
    """The scale's menu has a field for the number of intervals in place of fixed counts: blank on a gradient, the number applied on intervals; apply or Enter cuts into a new number, the same number plots nothing, Escape, a click outside or another right click drop the draft, and a wrong number shows the error without a request. The color bar, the title and the markers of the intervals open it; the way to cut picked on a gradient is kept."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "x", "color")
    legend = page.locator("#legend")
    bar = legend.locator(".colorbar")
    expect(bar).to_be_visible()
    asked = watch_color_bins(page)
    menu = page.locator(".scale-menu")
    number = menu.get_by_label("Intervals")
    # The legend counts the intervals and the missing level (x has a null).

    bar.click(button="right")
    expect(number).to_have_value("")
    expect(menu.get_by_text(re.compile(r"^\d+ 個$"))).to_have_count(0)
    # The way to cut picked on a gradient plots nothing and is kept.
    menu.get_by_text("Equal row counts", exact=True).click()
    expect(menu).to_have_count(0)
    apply_color_bins(page, bar, "7")
    page.wait_for_function(SETTLED)
    expect(bar).to_have_count(0)
    expect(legend.locator(".legend-item")).to_have_count(7 + 1)
    assert asked == [{"n": 7, "by": "rows"}]

    # The title opens the menu on 7; Enter cuts into 4.
    title = legend.locator(".legend-title")
    title.click(button="right")
    expect(number).to_have_value("7")
    expect(menu.get_by_text("Equal row counts", exact=True)).to_have_class(
        "scale-menu-item checked"
    )
    number.fill("4")
    number.press("Enter")
    expect(menu).to_have_count(0)
    page.wait_for_function(SETTLED)
    expect(legend.locator(".legend-item")).to_have_count(4 + 1)
    assert asked[-1] == {"n": 4, "by": "rows"}

    # A marker of the intervals opens it on 4; applying 4 again plots nothing.
    marker = legend.locator(".legend-marker").first
    count = len(asked)
    apply_color_bins(page, marker, " 04 ")
    # Escape, a click outside and another right click drop the draft.
    marker.click(button="right")
    number.fill("9")
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    title.click(button="right")
    expect(number).to_have_value("4")
    number.fill("9")
    page.locator("#status").click()
    expect(menu).to_have_count(0)
    marker.click(button="right")
    expect(number).to_have_value("4")
    number.fill("9")
    title.click(button="right")
    expect(number).to_have_value("4")
    # A wrong number keeps the menu with the error, and asks nothing.
    number.fill("101")
    menu.get_by_role("button", name="Apply").click()
    expect(menu.locator(".scale-menu-count-error")).to_have_text(
        "Enter an integer from 2 to 100"
    )
    expect(number).to_be_focused()
    number.fill("5")
    expect(menu.locator(".scale-menu-count-error")).to_be_hidden()
    page.keyboard.press("Escape")
    page.evaluate(FRAMES)
    assert len(asked) == count

    # Back to the gradient.
    title.click(button="right")
    menu.get_by_text("Continuous (gradient)", exact=True).click()
    page.wait_for_function(SETTLED)
    expect(bar).to_be_visible()
    assert asked[-1] is None
    bar.click(button="right")
    expect(number).to_have_value("")
    page.keyboard.press("Escape")
    assert errors == []


def _number_is_off(page: Page, note: str) -> None:
    """Check that the scale's menu of x on Color has the number off with `note`, and the gradient's item on."""
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "x", "color")
    bar = page.locator("#legend .colorbar")
    expect(bar).to_be_visible()
    bar.click(button="right")
    menu = page.locator(".scale-menu")
    expect(menu.get_by_label("Intervals")).to_be_disabled()
    expect(menu.get_by_role("button", name="Apply")).to_be_disabled()
    expect(menu.locator(".scale-menu-count-note")).to_have_text(note)
    expect(menu.get_by_text("Continuous (gradient)", exact=True)).to_be_enabled()
    page.keyboard.press("Escape")


# How long the number of intervals may stay off once the settings answer: Playwright's default for `expect`.
NUMBER_ON_TIMEOUT = 5.0


def _open_until_number_on(page: Page, opener: Locator) -> Locator:
    """Open the color scale's menu by a right click on `opener` until its number of intervals is on.

    The page takes the settings only after it reads the answer's JSON, and
    an open menu keeps the limit it was opened with, so a menu opened in
    between has the number off: close it and open it again.

    Parameters
    ----------
    page : Page
        The page with the menu.
    opener : Locator
        What opens the menu by a right click.

    Returns
    -------
    Locator
        The open menu, with the number of intervals on.
    """
    menu = page.locator(".scale-menu")
    deadline = time.monotonic() + NUMBER_ON_TIMEOUT
    while True:
        opener.click(button="right")
        expect(menu).to_be_visible()
        if menu.get_by_label("Intervals").is_enabled():
            return menu
        if time.monotonic() > deadline:
            pytest.fail(f"The number of intervals stays off {NUMBER_ON_TIMEOUT} s after the settings answer")
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)


def test_the_number_waits_for_the_settings(bare_page: Page, app_url: str) -> None:
    """Until ``GET /api/settings`` answers the number of intervals is off; once it does it can be applied."""
    held: list[Route] = []
    bare_page.route("**/api/settings", lambda route: held.append(route))
    bare_page.goto(f"{app_url}/?token={TOKEN}")
    close_start_table(bare_page)
    expect(bare_page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    _number_is_off(bare_page, "Could not get the most intervals allowed")
    assert len(held) == 1
    with bare_page.expect_response("**/api/settings"):
        held[0].continue_()
    bar = bare_page.locator("#legend .colorbar")
    menu = _open_until_number_on(bare_page, bar)
    menu.get_by_label("Intervals").fill("3")
    menu.get_by_role("button", name="Apply").click()
    expect(menu).to_have_count(0)
    bare_page.wait_for_function(SETTLED)
    expect(bare_page.locator("#legend .legend-item")).to_have_count(3 + 1)


def test_the_number_is_off_when_the_settings_fail(bare_page: Page, app_url: str) -> None:
    """A failed ``GET /api/settings`` leaves the number of intervals off; the page draws as before."""
    bare_page.route("**/api/settings", lambda route: route.abort())
    bare_page.goto(f"{app_url}/?token={TOKEN}")
    close_start_table(bare_page)
    expect(bare_page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    _number_is_off(bare_page, "Could not get the most intervals allowed")


# Holds the decoding of images until `window.releaseImages()`.
HOLD_IMAGES = """() => {
  const hold = new Promise((resolve) => { window.releaseImages = resolve; });
  const original = window.createImageBitmap;
  window.createImageBitmap = async (...args) => {
    await hold;
    return original(...args);
  };
}"""


def test_a_color_picked_while_the_images_decode_draws_them(app_page: Page) -> None:
    """A color picked before the images of a view are decoded draws them in that color.

    A plot's figure and legend change only once its images are decoded
    (Issue #101), so the images decoding under the legend are a view's.
    """
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "color", "color")
    page.wait_for_function(PAINTED_PIXEL)
    page.evaluate(HOLD_IMAGES)
    with page.expect_response("**/api/view"):
        page.evaluate("Plotly.relayout('plot', {'xaxis.range': [-0.5, 0.5]})")
    legend = page.locator("#legend")
    legend.locator(".legend-marker").first.click(button="right")
    page.locator(".shape-menu").get_by_text("Color", exact=True).hover()
    page.locator('.color-panel .color-cell[title="#000000"]').click()
    expect(legend.locator(".legend-item .swatch").first).to_have_css(
        "background-color", "rgb(0, 0, 0)"
    )
    page.evaluate("() => window.releaseImages()")
    page.wait_for_function(HAS_COLOR, arg=[0, 0, 0])


# Number of painted pixels of the image layers.
PAINTED_COUNT = """() => {
  const canvas = document.querySelector("canvas.image-layers");
  const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  let n = 0;
  for (let i = 3; i < data.length; i += 4) if (data[i] !== 0) n++;
  return n;
}"""


def test_points_are_circles_sized_by_the_legend_and_the_color_bar(
    app_page: Page,
) -> None:
    """Without a symbol the points are 5px circles; the points' icon, or a gradient's color bar menu changes their size. Without a color column the legend shows no item."""
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    # Without a scatter plot, the points' icon opens no menu.
    points = page.locator('#elements .element[data-element="points"]')
    points.click(button="right")
    expect(page.locator(".shape-menu")).to_have_count(0)
    place(page, "x", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)
    small = page.evaluate(PAINTED_COUNT)
    expect(points).to_have_attribute(
        "title", re.compile("5 px.*Right-click to change the size")
    )
    points.click(button="right")
    menu = page.locator(".shape-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text("Point size (all series)")
    expect(menu.locator(".scale-menu-item.checked")).to_have_text("5 px")
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)

    task = drawn_task(page)
    # A single color has no legend: the points' icon opens the menu.
    legend = page.locator("#legend")
    expect(legend.locator(".legend-item")).to_have_count(0)
    expect(legend.locator(".legend-title")).to_have_count(0)
    points.click(button="right")
    expect(menu.locator(".scale-menu-item.checked")).to_have_text("5 px")
    menu.get_by_text("9 px", exact=True).click()
    expect(menu).to_have_count(0)
    new_result(page, task)
    page.wait_for_function(SETTLED)
    page.wait_for_function(f"() => ({PAINTED_COUNT})() > {small}")

    # A gradient has no markers: its color bar's menu has the size, kept.
    place(page, "x", "color")
    bar = legend.locator(".colorbar")
    expect(bar).to_be_visible()
    task = drawn_task(page)
    bar.click(button="right")
    menu = page.locator(".scale-menu")
    expect(menu.get_by_text("Point size (all series)")).to_be_visible()
    expect(menu.locator(".scale-menu-item.checked").last).to_have_text("9 px")
    menu.get_by_text("3 px", exact=True).click()
    expect(menu).to_have_count(0)
    new_result(page, task)
    page.wait_for_function(SETTLED)
    page.wait_for_function(PAINTED_PIXEL)

    # In a low window the longer menu stays on screen and scrolls.
    page.set_viewport_size({"width": 1280, "height": 240})
    page.wait_for_function(SETTLED)
    bar.click(button="right")
    box = menu.bounding_box()
    assert box["y"] >= 0 and box["y"] + box["height"] <= 240
    expect(menu.get_by_text("15 px", exact=True)).not_to_be_in_viewport()
    for item in (menu.get_by_label("Intervals"), menu.get_by_role("button", name="Apply")):
        item.scroll_into_view_if_needed()
        expect(item).to_be_in_viewport()


def overlaps(a: dict, b: dict) -> bool:
    """Whether two bounding boxes overlap."""
    return not (
        a["x"] + a["width"] <= b["x"]
        or b["x"] + b["width"] <= a["x"]
        or a["y"] + a["height"] <= b["y"]
        or b["y"] + b["height"] <= a["y"]
    )


# Scrolls a scroller to a left position and draws for it (a scroll event, also
# when it does not move), then waits two frames: the scroll event of a move
# comes before the next frame's animation frame callbacks.
SCROLL_AND_SETTLE = """async (s, left) => {
  s.scrollLeft = left;
  s.dispatchEvent(new Event("scroll"));
  for (let i = 0; i < 2; i++) await new Promise((resolve) => requestAnimationFrame(resolve));
}"""

# The bounding boxes of elements in the viewport, all read in one go.
BOXES = """(els) => els.map((e) => {
  const { x, y, width, height } = e.getBoundingClientRect();
  return { x, y, width, height };
})"""


def test_the_plot_bar_replaces_the_mode_bar_and_stays_in_sight(app_page: Page) -> None:
    """The plot bar at the top of the right column holds the mode bar's buttons (plotly's does not show), shows the drag mode pressed, resets the axes, and stays where it is while a grid scrolls."""
    page = app_page
    bar = page.locator("#plot-bar")
    # Two panels of their smallest width do not fit: the grid scrolls.
    page.set_viewport_size({"width": 800, "height": 600})
    columns = page.locator("#columns .column")
    expect(columns.filter(has_text="label")).to_be_visible()
    # Without a figure, no bar.
    expect(bar).to_be_hidden()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "facet", "col")
    expect(page.locator("#stage")).to_have_class(re.compile(r"\bscrolls\b"))
    expect(bar).to_be_visible()
    expect(page.locator("#plot .modebar")).to_have_count(0)
    # The top margin has no row of the mode bar.
    assert page.evaluate("document.getElementById('plot')._fullLayout.margin.t") == 30
    titles = bar.get_by_role("button").evaluate_all("(els) => els.map((e) => e.title)")
    assert titles == ["Zoom", "Pan", "Box Select", "Reset axes", "Save data (CSV / Parquet)"]
    pressed = bar.locator('[aria-pressed="true"]')
    expect(pressed).to_have_attribute("aria-label", "Pan")
    # At the top of the right column, above the legend, out of the area that scrolls.
    box = bar.bounding_box()
    assert abs(box["y"] - page.locator("#side").bounding_box()["y"]) < 1
    assert box["y"] + box["height"] <= page.locator("#legend").bounding_box()["y"]
    for left in [10_000, 0]:
        page.locator("#scroller").evaluate(SCROLL_AND_SETTLE, left)
        assert bar.bounding_box() == box

    bar.get_by_role("button", name="Zoom", exact=True).click()
    assert page.evaluate("document.getElementById('plot')._fullLayout.dragmode") == "zoom"
    expect(pressed).to_have_count(1)
    expect(pressed).to_have_attribute("aria-label", "Zoom")

    # A zoom, then Reset axes goes back to the overview without aggregating.
    status = page.locator("#status")
    area = page.locator("#plot .nsewdrag").first.bounding_box()
    cx = area["x"] + area["width"] / 2
    cy = area["y"] + area["height"] / 2
    page.mouse.move(cx - 30, cy - 30)
    page.mouse.down()
    page.mouse.move(cx + 30, cy + 30, steps=5)
    page.mouse.up()
    expect(status).to_contain_text("In view:")
    page.wait_for_function(SETTLED)
    plots: list[str] = []
    page.on(
        "request",
        lambda request: "/api/plot" in request.url and plots.append(request.url),
    )
    bar.get_by_role("button", name="Reset axes").click()
    expect(status).not_to_contain_text("In view:")
    assert plots == []
    # The drag mode stays as it was.
    expect(pressed).to_have_attribute("aria-label", "Zoom")


def test_the_plot_bar_saves_the_plot_data(app_page: Page) -> None:
    """The plot bar's save button opens a menu that saves the plot's rows: its radios pick the rows and columns (the toasts of the saves: `test_saves.py`)."""
    page = app_page
    place(page, "x", "x")
    place(page, "y", "y")
    button = page.locator('#plot-bar [title^="Save data"]')
    button.click()
    menu = page.locator(".data-menu")
    expect(menu).to_be_visible()
    radios = menu.get_by_role("radio")
    expect(radios).to_have_text(
        ["Drawn rows", "All filtered rows", "Drawn columns", "All columns"]
    )
    expect(menu.get_by_role("radiogroup", name="Rows")).to_be_visible()
    expect(menu.get_by_role("radiogroup", name="Columns")).to_be_visible()
    expect(menu.get_by_role("radio", name="Drawn rows")).to_have_attribute(
        "aria-checked", "true"
    )
    expect(menu.get_by_role("radio", name="Drawn columns")).to_have_attribute(
        "aria-checked", "true"
    )
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)

    button.click()
    with page.expect_download() as info:
        menu.get_by_role("button", name="CSV").click()
    download = info.value
    assert re.fullmatch(r"scatter_\d{8}-\d{6}\.csv", download.suggested_filename)
    table = pl.read_csv(download.path())
    assert table.columns == ["index", "x", "y"]
    status = page.locator("#status").text_content()
    assert status.startswith(f"{table.height:,} rows")
    expect(menu).to_have_count(0)

    # The radios keep the menu open, and stay picked when it opens again.
    button.click()
    menu.get_by_role("radio", name="All filtered rows").click()
    menu.get_by_role("radio", name="All columns").click()
    expect(menu).to_be_visible()
    expect(menu.get_by_role("radio", name="Drawn rows")).to_have_attribute(
        "aria-checked", "false"
    )
    page.keyboard.press("Escape")
    button.click()
    expect(menu.get_by_role("radio", name="All columns")).to_have_attribute(
        "aria-checked", "true"
    )

    with page.expect_download() as info:
        menu.get_by_role("button", name="Parquet").click()
    every = pl.read_parquet(info.value.path())
    assert every.columns == ["index", "x", "y", "label", "color", "facet"]
    assert every.height > table.height


def drop_at(page: Page, column: str, role: str, x: float, y: float) -> None:
    """Drag a column from the list onto a role's zone at a point relative to the zone, and wait for the plot."""
    source = page.locator("#columns .column").filter(
        has=page.get_by_text(column, exact=True)
    )
    zone = page.locator(f'.zone[data-role="{role}"]')
    source.drag_to(zone, target_position={"x": x, "y": y})
    page.wait_for_function(SETTLED)


def test_axis_drops_split_the_zone_into_a_region_per_axis(app_page: Page) -> None:
    """Without drawn axes, X and Y are split into equal regions per column: the first quarter of the n-th goes in before the n-th axis, the last quarter after it, the middle half replaces it."""
    page = app_page
    expect(page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    x_zone = page.locator('.zone[data-role="x"]')
    y_zone = page.locator('.zone[data-role="y"]')
    x_names = x_zone.locator(".chip-name")
    y_names = y_zone.locator(".chip-name")

    def drop(column: str, zone: Locator, x: float, y: float) -> None:
        page.locator("#columns .column").filter(
            has=page.get_by_text(column, exact=True)
        ).drag_to(zone, target_position={"x": x, "y": y})

    # Y runs top to bottom; categorical columns without X draw nothing.
    place(page, "color", "y")
    zone = y_zone.bounding_box()
    center = zone["width"] / 2
    drop("facet", y_zone, center, zone["height"] * 0.1)
    expect(y_names).to_have_text(["facet", "color"])
    # The start of the second half goes in between them.
    drop("label", y_zone, center, zone["height"] * 0.55)
    expect(y_names).to_have_text(["facet", "label", "color"])
    # The middle of the first third replaces the first.
    drop("x", y_zone, center, zone["height"] / 6)
    expect(y_names).to_have_text(["x", "label", "color"])
    for _ in range(3):
        y_zone.locator(".chip-remove").first.click()
    expect(y_names).to_have_count(0)

    # X runs left to right. X alone draws its histograms (Issue #460): its
    # plots are held, so that no axes are drawn. One axis: the whole zone is
    # its region.
    held: list[Route] = []
    page.route("**/api/plot", lambda route: held.append(route))
    zone = x_zone.bounding_box()
    middle = zone["height"] / 2
    drop("x", x_zone, zone["width"] / 2, middle)
    expect(x_names).to_have_text(["x"])
    drop("y", x_zone, zone["width"] * 0.4, middle)
    expect(x_names).to_have_text(["y"])
    drop("x", x_zone, zone["width"] * 0.9, middle)
    expect(x_names).to_have_text(["y", "x"])
    # Two axes: the end of the first half goes in between them.
    drop("facet", x_zone, zone["width"] * 0.45, middle)
    expect(x_names).to_have_text(["y", "facet", "x"])
    # Three axes: the middle of the third replaces the third.
    drop("color", x_zone, zone["width"] * 5 / 6, middle)
    expect(x_names).to_have_text(["y", "facet", "color"])


def test_axis_drop_marks_follow_the_regions(app_page: Page) -> None:
    """While dragging over X, the line and the outline follow the regions: the middle outlines the column it replaces, the ends show a line; the status bar says nothing, as X takes the column."""
    page = app_page
    expect(page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    x_zone = page.locator('.zone[data-role="x"]')
    reason = page.locator("#drop-reason")
    line = page.locator("#drop-line")
    source = page.locator("#columns .column").filter(
        has=page.get_by_text("facet", exact=True)
    )
    # Playwright's mouse fires no dragover while the button is held: send
    # the drag's events to the elements instead.
    data = page.evaluate_handle("() => new DataTransfer()")
    source.dispatch_event("dragstart", {"dataTransfer": data})
    zone = x_zone.bounding_box()
    middle = zone["y"] + zone["height"] / 2

    def over(share: float) -> None:
        x_zone.dispatch_event(
            "dragover",
            {
                "dataTransfer": data,
                "clientX": zone["x"] + zone["width"] * share,
                "clientY": middle,
            },
        )

    over(0.5)
    expect(reason).to_be_hidden()
    expect(x_zone.locator(".chip.target")).to_have_count(1)
    expect(line).to_be_hidden()
    over(0.9)
    expect(reason).to_be_hidden()
    expect(x_zone.locator(".chip.target")).to_have_count(0)
    expect(line).to_be_visible()
    # The line stands right of the chip, not at the end of the region.
    chip = x_zone.locator(".chip").bounding_box()
    box = line.bounding_box()
    assert chip["x"] + chip["width"] <= box["x"] < chip["x"] + chip["width"] + 6
    over(0.1)
    expect(reason).to_be_hidden()
    box = line.bounding_box()
    assert chip["x"] - 6 < box["x"] + box["width"] <= chip["x"]
    page.evaluate("() => document.dispatchEvent(new DragEvent('dragend'))")
    expect(reason).to_be_hidden()
    # The end of the last region goes in last: no "+" after the chips.
    expect(page.locator(".zone-add")).to_have_count(0)


def test_facet_row_reads_top_to_bottom_and_the_kind_tabs_show_the_chosen(
    app_page: Page,
) -> None:
    """Facet row is not rotated, as plotly's row labels, while Y is; the column list speaks English, fills the chosen kind's tab and lists none on the flag tab of the columns added, of which there are none.

    The flag tab is a one-colored outline icon (Issue #676): no text, one
    `svg` in `currentColor` only, white on the chosen tab as the tab's text;
    the list has no box of a least share of non-null rows.
    """
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    expect(page.locator(".column-search")).to_have_attribute("placeholder", "Search ...")
    expect(page.locator(".filter-drop")).to_have_text("Drop a column to filter")
    tabs = page.locator(".column-kinds button")
    expect(tabs).to_have_text(["All", "Numeric", "Categorical", ""])
    expect(tabs.nth(3)).to_have_attribute("title", "Added columns")
    expect(tabs.nth(3)).to_have_attribute("aria-label", "Added columns")
    flag = tabs.nth(3).locator("svg")
    expect(flag).to_have_count(1)
    expect(flag.locator("path")).to_have_attribute("stroke", "currentColor")
    paints = flag.evaluate(
        """s => [s, ...s.querySelectorAll("*")].flatMap((e) =>
             ["fill", "stroke"].map((a) => e.getAttribute(a)).filter((v) => v !== null))"""
    )
    assert set(paints) <= {"currentColor", "none"}, paints
    expect(page.locator(".column-min-share")).to_have_count(0)
    on = {"background-color": "rgb(42, 111, 219)", "color": "rgb(255, 255, 255)"}
    for name, value in on.items():
        expect(tabs.nth(0)).to_have_css(name, value)
    tabs.nth(1).click()
    expect(tabs.nth(1)).to_have_class(re.compile(r"\bon\b"))
    for name, value in on.items():
        expect(tabs.nth(1)).to_have_css(name, value)
    expect(tabs.nth(0)).not_to_have_css("background-color", on["background-color"])
    # Without a column added, the flag tab lists none; chosen, its icon is as white as a chosen tab's text.
    tabs.nth(3).click()
    expect(page.locator("#columns .column")).to_have_count(0)
    white = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--text-on-color')")
    expect(flag).to_have_css("color", page.evaluate(
        "(c) => { const e = document.createElement('span'); e.style.color = c; document.body.append(e);"
        " const v = getComputedStyle(e).color; e.remove(); return v; }",
        white,
    ))
    tabs.nth(0).click()

    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "facet", "row")
    expect(page.locator('.zone[data-role="row"]')).to_have_css("transform", "none")
    expect(page.locator('.zone[data-role="y"]')).not_to_have_css("transform", "none")
    # Read from the top: the name starts above the "×".
    chip = page.locator('.zone[data-role="row"] .chip')
    name = chip.locator(".chip-name").bounding_box()
    remove = chip.locator(".chip-remove").bounding_box()
    assert name["y"] < remove["y"]


def assert_kinds_fit(page: Page) -> None:
    """Assert the four column-kind buttons lie in one row inside the left pane's content, without a horizontal scroll."""
    buttons = page.locator(".column-kinds button")
    expect(buttons).to_have_count(4)
    left = page.locator("#left").evaluate(
        "e => ({x: e.getBoundingClientRect().left, inner: e.clientWidth})"
    )
    boxes = [buttons.nth(i).bounding_box() for i in range(4)]
    assert len({round(box["y"]) for box in boxes}) == 1
    assert boxes[0]["x"] >= left["x"]
    assert boxes[3]["x"] + boxes[3]["width"] <= left["x"] + left["inner"]
    # The handle to resize stands over the pane's right edge; the column list and the row do not scroll.
    for scrolled in ("#columns", ".column-kinds"):
        assert page.locator(scrolled).evaluate("e => e.scrollWidth <= e.clientWidth"), scrolled
    # No label is clipped: each button is as wide as its text needs.
    assert buttons.evaluate_all("bs => bs.every((b) => b.scrollWidth <= b.clientWidth)")


def test_the_left_pane_at_its_narrowest_holds_the_column_kinds(app_page: Page) -> None:
    """At its default width of 240px and dragged to its narrowest, the left pane holds All, Numeric, Categorical and the flag tab in one row (Issue #635); folded by the activity bar, it is gone."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    assert page.locator("#left").evaluate("e => parseFloat(getComputedStyle(e).width)") == 240
    assert_kinds_fit(page)
    handle = page.locator(".left-resize").bounding_box()
    x, y = handle["x"] + handle["width"] / 2, handle["y"] + 100
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 400, y, steps=5)
    page.mouse.up()
    width = page.locator("#left").evaluate("e => parseFloat(getComputedStyle(e).width)")
    assert 216 <= width < 240
    assert_kinds_fit(page)
    tabs = page.locator(".column-kinds button")
    tabs.nth(2).click()
    expect(tabs.nth(2)).to_have_class(re.compile(r"\bon\b"))

    page.locator(".activity-columns").click()
    expect(page.locator("#left")).to_have_class(re.compile(r"\bcollapsed\b"))
    expect(page.locator("#left")).to_be_hidden()


def test_the_column_list_keeps_its_items_while_the_shares_are_counted(
    app_page: Page,
) -> None:
    """While the shares are counted the list asks again every second; an answer listing the same columns keeps their items, and a drag from one still drops.

    A replaced item under the pointer while it is pressed made Chrome drop the
    drag now and then (Issue #37).
    """
    page = app_page

    def pending(route: Route) -> None:
        # Keep the shares pending, so that the list keeps asking again.
        found = route.fetch().json()
        found["shares"] = "pending"
        found["rows"] = None
        for column in found["columns"]:
            column["nonnull"] = None
            column["share"] = None
        route.fulfill(json=found)

    page.route("**/api/columns?*", pending)
    page.reload()
    close_start_table(page)
    source = page.locator("#columns .column").filter(
        has=page.get_by_text("y", exact=True)
    )
    expect(source).to_be_visible()
    source.evaluate("(item) => { window.shownItem = item; }")
    with page.expect_response("**/api/columns?*") as answer:
        pass
    answer.value.finished()
    # The answer is shown in the task after its body arrives.
    page.evaluate("() => new Promise((r) => setTimeout(r, 100))")
    assert page.evaluate("() => window.shownItem.isConnected")
    zone = page.locator('.zone[data-role="y"]')
    source.drag_to(zone)
    expect(zone.locator(".chip-name")).to_have_text("y")


def test_the_page_of_the_tests_waits_for_the_counts_of_the_column_list(
    loaded_page: Page,
) -> None:
    """`wait_columns_counted` (which `app_page` calls) returns only after the answer with the counts, past every pending one: the list then asks no more and stops moving.

    The count's note while they are counted wraps in the pane on Windows, and
    the list moved up under a column pressed then (Issue #749).
    """
    page = loaded_page
    answers: list[str] = []

    def pending_twice(route: Route) -> None:
        found = route.fetch().json()
        if len(answers) < 2:
            found["shares"] = "pending"
            for column in found["columns"]:
                column["nonnull"] = None
                column["share"] = None
        answers.append(found["shares"])
        route.fulfill(json=found)

    page.route("**/api/columns?*", pending_twice)
    page.reload()
    close_start_table(page)
    wait_columns_counted(page)
    assert answers[:2] == ["pending", "pending"]
    assert answers[-1] == "done"
    expect(page.locator("#columns .column-count")).not_to_contain_text("(")


# Records whether the notice of a pending aggregation shows from now on.
WATCH_PENDING = """() => {
  const notice = document.getElementById("pending");
  window.pendingShown = false;
  new MutationObserver(() => {
    if (!notice.hidden) window.pendingShown = true;
  }).observe(notice, { attributes: true });
}"""


def test_the_pending_mark_shows_only_on_a_slow_result(app_page: Page) -> None:
    """A zoom fades the images and shows "Aggregating…" only when its result takes long; a fast one is drawn without them (Issue #45)."""
    page = app_page
    place(page, "x", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)
    plot = page.locator("#plot")
    notice = page.locator("#pending")

    # A result that comes at once is drawn without the mark. The server
    # answers a zoom to its view again with that view, without a worker: a
    # worker may take longer than the delay, as when the standby is still
    # importing polars after the plot (over 1s on Windows).
    zoom = "Plotly.relayout('plot', {'xaxis.range': [0.2, 0.8]})"
    page.evaluate(zoom)
    expect(page.locator("#status")).to_contain_text("In view")
    page.wait_for_function(SETTLED)
    page.evaluate("Plotly.relayout('plot', {'xaxis.autorange': true})")
    expect(page.locator("#status")).not_to_contain_text("In view")
    page.wait_for_function(SETTLED)
    page.evaluate(WATCH_PENDING)
    with page.expect_response("**/api/view") as answer:
        page.evaluate(zoom)
    assert answer.value.json()["meta"]["task_seconds"] == 0
    expect(page.locator("#status")).to_contain_text("In view")
    page.wait_for_function(SETTLED)
    assert not page.evaluate("window.pendingShown")
    expect(plot).not_to_have_class(re.compile(r"\bpending\b"))

    # A result held back is marked once the delay passes, and unmarked when drawn.
    held: list[Route] = []

    def hold(route: Route) -> None:
        held.append(route)

    page.route("**/api/view", hold)
    page.evaluate("Plotly.relayout('plot', {'xaxis.range': [0.3, 0.7]})")
    page.wait_for_function(
        "() => document.getElementById('status').textContent.includes('Aggregating the view')"
    )
    expect(notice).to_be_hidden()
    expect(plot).not_to_have_class(re.compile(r"\bpending\b"))
    expect(notice).to_be_visible()
    expect(plot).to_have_class(re.compile(r"\bpending\b"))
    assert len(held) == 1
    held[0].continue_()
    page.wait_for_function(SETTLED)
    expect(notice).to_be_hidden()
    expect(plot).not_to_have_class(re.compile(r"\bpending\b"))


def test_a_right_click_on_the_plot_picks_the_drag_mode_and_resets_the_axes(  # noqa: PLR0915
    app_page: Page,
) -> None:
    """The plot's right-click menu checks the drag mode, switches it as the plot bar does, resets the axes to the overview without aggregating, and keeps a box selection."""
    page = app_page
    place(page, "x", "x")
    place(page, "y", "y")
    plots: list[str] = []
    page.on(
        "request",
        lambda request: "/api/plot" in request.url and plots.append(request.url),
    )
    menu = page.locator(".plot-menu")
    box = page.locator("#plot .nsewdrag").first.bounding_box()
    cx = box["x"] + box["width"] / 2
    cy = box["y"] + box["height"] / 2
    status = page.locator("#status")

    def dragmode() -> str:
        return page.evaluate("document.getElementById('plot')._fullLayout.dragmode")

    def pick(name: str, x: float = cx, y: float = cy) -> None:
        page.mouse.click(x, y, button="right")
        menu.get_by_role("button", name=name, exact=True).click()
        expect(menu).to_have_count(0)

    # Pan is the starting mode and is checked.
    page.mouse.click(cx, cy, button="right")
    expect(menu.locator(".checked")).to_have_text("Pan")
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)

    pick("Zoom")
    assert dragmode() == "zoom"
    expect(page.locator('#plot-bar [aria-pressed="true"]')).to_have_attribute(
        "aria-label", "Zoom"
    )
    page.mouse.move(cx - 60, cy - 60)
    page.mouse.down()
    page.mouse.move(cx + 60, cy + 60, steps=5)
    page.mouse.up()
    expect(status).to_contain_text("In view:")
    page.wait_for_function(SETTLED)

    pick("Reset axes")
    expect(status).not_to_contain_text("In view:")
    assert plots == []

    pick("Box Select")
    assert dragmode() == "select"
    page.mouse.move(cx - 60, cy - 60)
    page.mouse.down()
    page.mouse.move(cx + 60, cy + 60, steps=5)
    page.mouse.up()
    table = page.locator("#table")
    expect(table).to_be_visible()
    selections = "document.getElementById('plot').layout.selections.length"
    assert page.evaluate(selections) == 1
    # Right clicks, also two in a row, inside and outside the box neither drop
    # nor change the selection.
    for x, y in [(cx, cy), (cx, cy), (box["x"] + 5, box["y"] + 5)]:
        page.mouse.click(x, y, button="right")
        expect(menu).to_be_visible()
    page.keyboard.press("Escape")
    expect(table).to_be_visible()
    assert page.evaluate(selections) == 1
    assert dragmode() == "select"

    # An axis's tick labels open the axis's own menu (Issue #90; the x ticks
    # lie under the table).
    tick = page.locator("#plot .ytick text").first.bounding_box()
    page.mouse.click(
        tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2, button="right"
    )
    expect(page.locator(".axis-menu")).to_be_visible()
    expect(menu).to_have_count(0)
    page.keyboard.press("Escape")
    assert plots == []


def test_sort_by_picks_name_or_count_and_picking_it_again_restores_the_file_order(
    app_page: Page,
) -> None:
    """"Sort by" opens Name and Count, checks the order in use, and picking it again goes back to the file order; Count waits for the shares (Issue #67)."""
    page = app_page
    names = page.locator("#columns .column-name")
    button = page.locator(".column-order")
    menu = page.locator(".sort-menu")
    expect(names).to_have_text(["x", "y", "label", "color", "facet"])
    expect(page.locator(".column-hide-empty")).to_be_enabled()

    def pick(text: str) -> None:
        button.click()
        menu.get_by_text(text, exact=True).click()
        expect(menu).to_have_count(0)

    button.click()
    expect(menu.locator(".scale-menu-item")).to_have_text(["Name", "Count"])
    expect(menu.locator(".checked")).to_have_count(0)
    menu.get_by_text("Name", exact=True).click()
    expect(names).to_have_text(["color", "facet", "label", "x", "y"])
    expect(button).to_have_text("Sort by")
    button.click()
    expect(menu.locator(".checked")).to_have_text("Name")
    menu.get_by_text("Count", exact=True).click()
    # x and color hold a null each; ties keep the file order.
    expect(names).to_have_text(["y", "label", "facet", "x", "color"])
    pick("Count")
    expect(names).to_have_text(["x", "y", "label", "color", "facet"])
    button.click()
    expect(menu.locator(".checked")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)

    def pending(route: Route) -> None:
        found = route.fetch().json()
        found["shares"] = "pending"
        route.fulfill(json=found)

    page.route("**/api/columns?*", pending)
    page.reload()
    expect(names.first).to_be_visible()
    button.click()
    expect(menu.get_by_text("Count", exact=True)).to_be_disabled()
    menu.get_by_text("Name", exact=True).click()
    expect(names).to_have_text(["color", "facet", "label", "x", "y"])


def test_a_double_click_on_a_numeric_axis_sets_its_range_ticks_and_lines(  # noqa: PLR0915
    app_page: Page,
) -> None:
    """The axis dialog checks its fields, aggregates the range it sets, and draws ticks and lines on every panel of the column; going back to the overview keeps them."""
    page = app_page
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "facet", "col")
    views: list[str] = []
    page.on("request", lambda r: "/api/view" in r.url and views.append(r.url))
    dialog = page.locator("dialog.axis-dialog")
    full = "document.getElementById('plot')._fullLayout"

    tick = page.locator("#plot .ytick text").first.bounding_box()
    page.mouse.dblclick(tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2)
    expect(dialog).to_be_visible()
    expect(dialog.locator("h2")).to_have_text("Y axis: y")
    shown = page.evaluate(f"{full}.yaxis.range")
    assert float(dialog.locator("input[name=min]").input_value()) == pytest.approx(
        shown[0]
    )

    # A wrong field tells why beside it and changes nothing (each field's
    # reasons: `tests/js/test_axisdialog.py`).
    dialog.locator("input[name=min]").fill("3")
    dialog.locator("input[name=max]").fill("2")
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_be_visible()
    expect(dialog.locator(".axis-dialog-error").nth(1)).to_have_text(
        "Make it greater than the minimum"
    )
    assert views == []

    dialog.locator("input[name=min]").fill("-1")
    dialog.locator("input[name=max]").fill("1")
    dialog.locator("input[name=dtick]").fill("0.5")
    dialog.locator("input[name=minor]").fill("5")
    dialog.locator("input[name=line]").fill("0.25")
    dialog.get_by_role("button", name="Add").click()
    expect(dialog.locator(".axis-dialog-line")).to_have_count(1)
    dialog.get_by_role("button", name="Apply").click()
    expect(page.locator("#status")).to_contain_text("In view:")
    page.wait_for_function(SETTLED)
    expect(dialog).to_be_visible()
    assert len(views) == 1
    # Both panels of y share the range, the ticks and the line.
    axes = page.evaluate(
        f"['yaxis', 'yaxis2'].map((k) => [{full}[k].range, {full}[k].dtick, {full}[k].minor.dtick])"
    )
    assert axes == [[[-1, 1], 0.5, 0.1], [[-1, 1], 0.5, 0.1]]
    shapes = page.evaluate(f"{full}.shapes.map((s) => [s.yref, s.xref, s.y0, s.line.dash])")
    assert shapes == [["y", "x domain", 0.25, "dash"], ["y2", "x2 domain", 0.25, "dash"]]
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)

    # A double click on the plot area goes back to the overview's range; the
    # ticks and the line stay.
    box = page.locator("#plot .nsewdrag").first.bounding_box()
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    expect(page.locator("#status")).not_to_contain_text("In view:")
    assert page.evaluate(f"{full}.yaxis.range") == pytest.approx(shown)
    assert page.evaluate(f"[{full}.yaxis.dtick, {full}.shapes.length]") == [0.5, 2]
    assert len(views) == 1

    # The pencil edits the line's value in the list; Apply moves the line on
    # every panel of the column, asking the server for nothing.
    plots: list[str] = []
    page.on("request", lambda r: "/api/plot" in r.url and plots.append(r.url))
    page.mouse.dblclick(tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2)
    expect(dialog).to_be_visible()
    dialog.locator(".axis-dialog-line-edit").click()
    field = dialog.locator("input.axis-dialog-line-input")
    expect(field).to_have_value("0.25")
    field.fill("-0.5")
    field.press("Enter")
    expect(dialog.locator(".axis-dialog-line-value")).to_have_text(["-0.5"])
    dialog.get_by_role("button", name="Apply").click()
    page.wait_for_function(
        f"{full}.shapes.length === 2 && {full}.shapes.every((s) => s.y0 === -0.5)"
    )
    shapes = page.evaluate(f"{full}.shapes.map((s) => [s.yref, s.y0, s.y1, s.line.dash])")
    assert shapes == [["y", -0.5, -0.5, "dash"], ["y2", -0.5, -0.5, "dash"]]
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    assert plots == []
    assert len(views) == 1

    # Emptied ticks and no lines are plotly's own again.
    page.mouse.dblclick(tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2)
    dialog.locator("input[name=dtick]").fill("")
    dialog.locator("input[name=minor]").fill("")
    dialog.get_by_role("button", name="Delete").click()
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_have_count(0)
    assert page.evaluate(f"[{full}.yaxis.tickmode, {full}.shapes.length]") == ["auto", 0]


def test_two_presses_on_an_axis_within_plotlys_delay_open_its_dialog(
    app_page: Page,
) -> None:
    """Two presses on an axis's tick labels 450ms apart, which plotly counts as a double click (`doubleClickDelay`, 500ms), open the dialog and keep the range."""
    page = app_page
    place(page, "x", "x")
    place(page, "y", "y")
    full = "document.getElementById('plot')._fullLayout"
    assert page.evaluate("document.getElementById('plot')._context.doubleClickDelay") == 500
    shown = page.evaluate(f"{full}.yaxis.range")

    tick = page.locator("#plot .ytick text").first.bounding_box()
    page.mouse.move(tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2)
    page.mouse.down()
    page.mouse.up()
    page.wait_for_timeout(450)
    page.mouse.down()
    page.mouse.up()
    dialog = page.locator("dialog.axis-dialog")
    expect(dialog).to_be_visible()
    expect(dialog.locator("h2")).to_have_text("Y axis: y")
    assert page.evaluate(f"{full}.yaxis.range") == pytest.approx(shown)


def test_the_strips_of_a_scrolled_grid_open_the_axis_dialog(app_page: Page) -> None:
    """Scrolled, the tick labels in the strips open their axis's dialog, not the plot's reset; a range of many digits comes back whole."""
    page = app_page
    page.set_viewport_size({"width": 800, "height": 600})
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "facet", "col")
    expect(page.locator("#stage")).to_have_class(re.compile(r"\bscrolls\b"))
    page.locator("#scroller").evaluate(SCROLL_AND_SETTLE, 10_000)
    assert page.locator("#scroller").evaluate("(s) => s.scrollLeft") > 0
    dialog = page.locator("dialog.axis-dialog")
    full = "document.getElementById('plot')._fullLayout"

    for side, title in [("y", "Y axis: y"), ("x", "X axis: x")]:
        tick = page.locator(f".sticky-strip .tick.{side}").evaluate_all(BOXES)[-1]
        page.mouse.dblclick(
            tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2
        )
        expect(dialog.locator("h2")).to_have_text(title)
        shown = page.evaluate(f"{full}.{side}axis.range")
        values = [
            float(dialog.locator(f"input[name={name}]").input_value())
            for name in ["min", "max"]
        ]
        # The fields hold the very numbers of the range.
        assert values == shown
        dialog.get_by_role("button", name="Cancel").click()
        expect(dialog).to_have_count(0)


def apply_color_bins(page: Page, opener: Locator, text: str) -> None:
    """Open the color scale's menu by a right click on `opener`, type the number of intervals and apply it."""
    opener.click(button="right")
    menu = page.locator(".scale-menu")
    menu.get_by_label("Intervals").fill(text)
    menu.get_by_role("button", name="Apply").click()
    expect(menu).to_have_count(0)


def placed_names(page: Page) -> dict[str, list[str]]:
    """Return the column names on each role's zone, in their order."""
    return {
        role: page.locator(f'.zone[data-role="{role}"] .chip-name').all_inner_texts()
        for role in ["x", "y", "col", "row", "wrap", "color", "symbol"]
    }


def watch_errors(page: Page) -> list[str]:
    """Collect the page's errors and console errors from now on.

    A failed load is left out: Chromium asks for the favicon without the
    cookie (`docs/spec/architecture.md`, "認証").
    """
    errors: list[str] = []

    def console(message: ConsoleMessage) -> None:
        if message.type == "error" and not message.text.startswith(
            "Failed to load resource"
        ):
            errors.append(message.text)

    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", console)
    return errors


def test_a_chip_dragged_to_the_filters_adds_a_card_and_stays_placed(
    app_page: Page,
) -> None:
    """A chip of any role, a second axis's too, dragged with the mouse to the filter pane adds a card and keeps every role as it was."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="label")).to_be_visible()

    def drag(role: str, column: str, index: int = 0) -> None:
        before = placed_names(page)
        chip = page.locator(f'.zone[data-role="{role}"] .chip').nth(index)
        expect(chip.locator(".chip-name")).to_have_text(column)
        chip.drag_to(page.locator("#filters"))
        expect(page.locator(".filter-card-name")).to_have_text([column])
        assert placed_names(page) == before, role
        # The card alone sets no condition.
        expect(page.locator("#status")).not_to_contain_text("(filtered)")
        expect(page.locator("#drop-reason")).to_be_hidden()
        expect(page.locator("#filters")).not_to_have_class(re.compile(r"\bover\b"))
        page.wait_for_function(SETTLED)
        page.locator(".filter-card-remove").click()
        expect(page.locator(".filter-card")).to_have_count(0)
        wait_idle(page)

    # Wrap takes no second axis, and Facet column and Facet row replace it.
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "facet", "wrap")
    place(page, "color", "color")
    place(page, "color", "symbol")
    for role, column in [("x", "x"), ("y", "y"), ("wrap", "facet"), ("color", "color"), ("symbol", "color")]:
        drag(role, column)
    place(page, "facet", "col")
    place(page, "facet", "row")
    # The end of the zone adds a second axis after the first.
    zone = page.locator('.zone[data-role="x"]').bounding_box()
    drop_at(page, "y", "x", zone["width"] * 0.9, zone["height"] / 2)
    zone = page.locator('.zone[data-role="y"]').bounding_box()
    drop_at(page, "x", "y", zone["width"] / 2, zone["height"] * 0.9)
    wait_idle(page)
    for role, column, index in [("col", "facet", 0), ("row", "facet", 0), ("x", "y", 1), ("y", "x", 1)]:
        drag(role, column, index)
    assert errors == []


def test_chips_dragged_to_the_filters_make_the_cards_the_column_list_makes(  # noqa: PLR0915
    app_page: Page,
) -> None:
    """A numeric chip gets a range card and a categorical one a card of levels whose conditions filter the plot; a column already carded is refused and keeps its condition; a folded pane takes a drop on its head and opens; the builder still moves and removes chips afterwards."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "color", "color")
    filters = page.locator("#filters")
    status = page.locator("#status")
    x_chip = page.locator('.zone[data-role="x"] .chip')

    x_chip.drag_to(filters)
    card = page.locator(".filter-card")
    expect(card.locator(".filter-range input")).to_have_count(2)
    lo, hi = card.locator(".filter-range input").all()
    task = drawn_task(page)
    lo.fill("0")
    hi.fill("10")
    hi.press("Enter")
    new_result(page, task)
    page.wait_for_function(SETTLED)
    expect(status).to_contain_text(" (filtered)")
    task = drawn_task(page)

    # The same column again: refused, with the status bar saying so while it hovers.
    x_chip.hover()
    page.mouse.down()
    box = filters.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=5)
    # The drag starts on the first moves; this one is a dragover on the pane.
    page.mouse.move(box["x"] + box["width"] / 2 + 1, box["y"] + box["height"] / 2)
    expect(page.locator("#statusbar #drop-reason")).to_have_text("x is already a filter")
    expect(filters).not_to_have_class(re.compile(r"\bover\b"))
    page.mouse.up()
    expect(page.locator("#drop-reason")).to_be_hidden()
    expect(card).to_have_count(1)
    expect(lo).to_have_value("0")
    expect(status).to_have_attribute("data-task", task)
    expect(page.locator('.zone[data-role="x"] .chip-name')).to_have_text(["x"])

    # A folded pane takes the drop on its head and opens.
    page.locator(".filter-down").click()
    expect(filters).to_have_class(re.compile(r"\bcollapsed\b"))
    page.locator('.zone[data-role="color"] .chip').drag_to(page.locator(".filter-head"))
    expect(filters).not_to_have_class(re.compile(r"\b(collapsed|maximized)\b"))
    expect(page.locator(".filter-up")).to_be_enabled()
    expect(page.locator(".filter-down")).to_be_enabled()
    levels = page.locator(".filter-card").nth(1).locator(".filter-level")
    expect(levels).not_to_have_count(0)
    expect(page.locator('.zone[data-role="color"] .chip-name')).to_have_text(["color"])
    levels.filter(has=page.get_by_text("a", exact=True)).locator("input").check()
    new_result(page, task)
    page.wait_for_function(SETTLED)
    expect(levels.locator("input:checked")).to_have_count(1)

    # The builder still moves a chip between roles and removes one dropped outside.
    page.locator('.zone[data-role="color"] .chip').drag_to(
        page.locator('.zone[data-role="symbol"]')
    )
    expect(page.locator('.zone[data-role="symbol"] .chip-name')).to_have_text(
        ["color"]
    )
    expect(page.locator('.zone[data-role="color"] .chip')).to_have_count(0)
    page.wait_for_function(SETTLED)
    page.locator('.zone[data-role="symbol"] .chip').drag_to(page.locator("#columns"))
    expect(page.locator('.zone[data-role="symbol"] .chip')).to_have_count(0)
    expect(page.locator(".filter-card")).to_have_count(2)
    page.wait_for_function(SETTLED)
    assert errors == []


def dialog_at(page: Page, x: float, y: float) -> str | None:
    """Double-click a point and return the title of the axis dialog it opens, or None; cancel it.

    It waits first for the last press to be apart from it (`wait_apart`).
    """
    wait_apart(page)
    page.mouse.dblclick(x, y)
    dialog = page.locator("dialog.axis-dialog")
    page.wait_for_timeout(100)
    if not dialog.count():
        return None
    expect(dialog).to_have_count(1)
    title = dialog.locator("h2").inner_text()
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_have_count(0)
    return title


def test_a_double_click_on_the_left_margin_of_y_opens_its_dialog(
    app_page: Page,
) -> None:
    """The whole margin left of a numeric y opens its dialog once, keeping the zoom and asking nothing; the plot area's edge, the y zone and its chip open none."""
    from tests.e2e.test_axis_menu import margin_points, y_margins

    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    full = "document.getElementById('plot')._fullLayout"
    page.evaluate("Plotly.relayout('plot', {'yaxis.range': [-0.5, 0.5]})")
    page.wait_for_timeout(300)
    page.wait_for_function(SETTLED)
    expect(page.locator("#status")).to_contain_text("In view:")
    asked: list[str] = []
    page.on(
        "request",
        lambda r: re.search(r"/api/(plot|view|overview)\b", r.url) and asked.append(r.url),
    )
    margins = y_margins(page)
    (row,) = margins["rows"]
    for x, y in margin_points(margins, row):
        assert dialog_at(page, x, y) == "Y axis: y", (x, y)
    assert page.evaluate(f"{full}.yaxis.range") == [-0.5, 0.5]
    expect(page.locator("#status")).to_contain_text("In view:")

    # The y zone, its blank and its chip, open no dialog.
    middle = (row["top"] + row["bottom"]) / 2
    zone = page.locator('.zone[data-role="y"]')
    chip = zone.locator(".chip-name").bounding_box()
    assert dialog_at(page, margins["zone"] - 3, row["bottom"] - 5) is None
    assert dialog_at(page, chip["x"] + chip["width"] / 2, chip["y"] + chip["height"] / 2) is None
    expect(zone.locator(".chip-name")).to_have_text("y")
    assert asked == []

    # The left edge of the plot area, right of the edge of the margin that
    # drags (`marginhandles.js`), goes back to the overview.
    assert dialog_at(page, row["left"] + 4, middle) is None
    page.wait_for_function(f"() => {full}.yaxis.range[0] < -0.5")
    page.wait_for_timeout(300)
    page.wait_for_function(SETTLED)

    # A selection stays, as the range does.
    shown = page.evaluate(f"{full}.yaxis.range")
    selections = box_select(page)
    below = table_top(page)
    points = [(x, y) for x, y in margin_points(margins, row) if y < below - 2]
    assert len(points) >= 4
    for x, y in points:
        assert dialog_at(page, x, y) == "Y axis: y", (x, y)
    assert selections == []
    expect(page.locator("#table-open")).to_be_visible()
    assert page.evaluate(f"{full}.yaxis.range") == shown
    assert errors == []


def test_the_margin_of_an_axis_without_a_dialog_opens_none(app_page: Page) -> None:
    """The margin of a categorical y opens the dialog of its angle; that of a log y opens none, and the menu's items as before."""
    from tests.e2e.test_axis_menu import y_margins

    page = app_page
    place(page, "x", "x")
    place(page, "color", "y")
    margins = y_margins(page)
    (row,) = margins["rows"]
    point = ((margins["zone"] + row["left"]) / 2, row["between"])
    assert dialog_at(page, *point) == "Y axis: color"

    place(page, "y", "y")
    margins = y_margins(page)
    (row,) = margins["rows"]
    point = (margins["zone"] + 1, (row["top"] + row["bottom"]) / 2)
    page.mouse.click(*point, button="right")
    menu = page.locator(".axis-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text("Y axis: y")
    menu.get_by_role("button", name="Log scale").click()
    page.wait_for_function(
        "() => document.getElementById('plot')._fullLayout.yaxis.type === 'log'"
    )
    page.wait_for_timeout(300)
    page.wait_for_function(SETTLED)
    assert dialog_at(page, *point) is None
    page.mouse.click(*point, button="right")
    expect(menu.get_by_role("button", name="Log scale")).to_have_class(
        "scale-menu-item checked"
    )
    page.keyboard.press("Escape")


def box_select(page: Page) -> list[str]:
    """Select rows with a Box Select drag in the middle of the stage, fold the table, and return the list of the requests on the selection from then on.

    The open table lies over the bottom of the stage; folded, it hides and
    `#table-open` in the grid's corner, outside the stage, opens it again
    (`table_top`, Issue #474).
    """
    page.evaluate("Plotly.relayout('plot', {dragmode: 'select'})")
    stage = page.locator("#stage").bounding_box()
    x, y = stage["x"] + stage["width"] / 2, stage["y"] + stage["height"] / 2
    with page.expect_request("**/api/selection"):
        page.mouse.move(x - 30, y - 30)
        page.mouse.down()
        page.mouse.move(x + 30, y + 30, steps=5)
        page.mouse.up()
    expect(page.locator("#table")).to_be_visible()
    page.locator("#table .table-down").click()
    expect(page.locator("#table")).to_have_class(re.compile(r"\bcollapsed\b"))
    expect(page.locator("#table")).to_be_hidden()
    expect(page.locator("#table-open")).to_be_visible()
    page.wait_for_timeout(300)
    asked: list[str] = []
    page.on(
        "request",
        lambda r: "/api/selection" in r.url and asked.append(f"{r.method} {r.url}"),
    )
    return asked


def test_the_table_drags_its_top_edge(app_page: Page) -> None:
    """A drag of the open table's top edge 100px up makes it 100px taller (Issue #198)."""
    page = app_page
    page.set_viewport_size({"width": 1200, "height": 800})
    place(page, "x", "x")
    place(page, "y", "y")
    box_select(page)
    table = page.locator("#table")
    page.locator("#table-open").click()
    expect(table).not_to_have_class(re.compile(r"\b(collapsed|maximized)\b"))
    page.wait_for_timeout(300)
    before = table.evaluate("t => t.offsetHeight")
    box = page.locator(".table-resize").bounding_box()
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y - 100, steps=8)
    page.mouse.up()
    after = table.evaluate("t => t.offsetHeight")
    assert 98 <= after - before <= 102


# The element at the middle of the lowest x tick label, and whether it is
# one of plotly's x axis (its tick labels, or the drag areas over them:
# the middle, the left end and the right end).
X_TICK_HIT = """() => {
  const ticks = [...document.querySelectorAll("#plot .xtick text")];
  const box = ticks.map((t) => t.getBoundingClientRect()).sort((a, b) => b.bottom - a.bottom)[0];
  const element = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  const axis = element?.closest("#plot .xaxislayer-above, #plot .draglayer :is(.xdrag, .wdrag, .edrag)");
  return { axis: axis !== null && axis !== undefined, element: element?.outerHTML.slice(0, 120) ?? null };
}"""


def test_the_folded_table_leaves_the_plot_free(app_page: Page) -> None:
    """Folded, the table hides with its bar and the opener stands in the grid's corner right of X, outside the stage; the x tick labels are free; the opener opens the table to its height and hides; a lost selection hides it; nothing aggregates (Issue #474)."""
    page = app_page
    page.set_viewport_size({"width": 1200, "height": 800})
    place(page, "x", "x")
    place(page, "y", "y")
    page.wait_for_function(SETTLED)
    table, opener = page.locator("#table"), page.locator("#table-open")
    expect(opener).to_be_hidden()
    box_select(page)
    aggregating: list[str] = []
    page.on("request", lambda r: any(p in r.url for p in AGGREGATING) and aggregating.append(r.url))

    # Folded: the table is hidden and the opener lies in the corner right of
    # X and below Facet row, the size of the lock in the left corner.
    expect(table).to_be_hidden()
    expect(opener).to_be_visible()
    expect(opener).to_have_text("▲")
    expect(opener).to_have_attribute("title", re.compile(r"^Open the table of the selected [\d,]+ rows$"))
    expect(opener).to_have_attribute("aria-label", re.compile(r"^Open the table of the selected [\d,]+ rows$"))
    rect = opener.bounding_box()
    stage = page.locator("#stage").bounding_box()
    x_zone = page.locator('#builder > .zone[data-role="x"]').bounding_box()
    row_zone = page.locator('#builder > .zone[data-role="row"]').bounding_box()
    lock = page.locator("#axis-freeze").bounding_box()
    assert not overlaps(rect, stage)
    assert rect["x"] >= x_zone["x"] + x_zone["width"]
    assert rect["y"] >= row_zone["y"] + row_zone["height"]
    assert abs(rect["x"] - row_zone["x"]) <= 1
    assert abs(rect["y"] - x_zone["y"]) <= 1
    assert (rect["width"], rect["height"]) == (lock["width"], lock["height"]) == (30, 30)
    hit = page.evaluate(X_TICK_HIT)
    assert hit["axis"], hit

    # The opener opens the table to the height it was given, and hides.
    opener.click()
    expect(table).to_be_visible()
    expect(table).not_to_have_class(re.compile(r"\b(collapsed|maximized)\b"))
    expect(opener).to_be_hidden()
    assert table.evaluate("t => t.offsetHeight") > 100

    # Folded again, a click beside the box drops the selection: the opener hides.
    page.locator("#table .table-down").click()
    expect(opener).to_be_visible()
    with page.expect_request(lambda r: "/api/selection" in r.url and r.method == "DELETE"):
        page.mouse.click(stage["x"] + stage["width"] / 2 - 120, stage["y"] + stage["height"] / 2)
    expect(opener).to_be_hidden()
    expect(table).to_be_hidden()
    page.wait_for_timeout(300)
    assert aggregating == []


def table_top(page: Page) -> float:
    """Return the top of the open table (client pixels), or the stage's bottom while the table is folded or hidden."""
    box = page.locator("#table").bounding_box()
    if box:
        return box["y"]
    stage = page.locator("#stage").bounding_box()
    return stage["y"] + stage["height"]


# plotly's box of the selection: its entries in the layout and its paths drawn.
BOX_DRAWN = """() => {
  const gd = document.getElementById("plot");
  return [gd.layout.selections?.length ?? 0, gd.querySelectorAll(".selectionlayer path").length];
}"""


def _click_beside(page: Page) -> None:
    """Click beside the box in Box Select, at the plot's top left: the open table lies over its bottom."""
    plot = page.locator("#plot .nsewdrag").first.bounding_box()
    page.mouse.click(plot["x"] + 10, plot["y"] + 10)


def _reset_axes(page: Page) -> None:
    """Press Reset axes of the plot bar."""
    page.locator("#plot-bar").get_by_role("button", name="Reset axes").click()


def _pan_double_click_on_the_box(page: Page) -> None:
    """Double click on the box in Pan: plotly takes the first press to edit the box."""
    page.evaluate("Plotly.relayout('plot', {dragmode: 'pan'})")
    box = page.locator("#plot .selectionlayer path").first.bounding_box()
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def _pan_double_click_beside(page: Page) -> None:
    """Double click beside the box in Pan, at the plot's top left."""
    page.evaluate("Plotly.relayout('plot', {dragmode: 'pan'})")
    plot = page.locator("#plot .nsewdrag").first.bounding_box()
    page.mouse.dblclick(plot["x"] + 10, plot["y"] + 10)


@pytest.mark.parametrize(
    "drop",
    [_click_beside, _reset_axes, _pan_double_click_on_the_box, _pan_double_click_beside],
    ids=["click-beside", "reset-axes", "pan-double-click-on-the-box", "pan-double-click-beside"],
)
def test_a_dropped_selection_drops_plotlys_box(app_page: Page, drop: Callable[[Page], None]) -> None:
    """A click beside the box, Reset axes, and a double click on or beside the box in Pan drop the selection: the table hides, the server is told, and plotly's box goes, also through a zoom that moves only the axes (Issue #675)."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    page.evaluate("Plotly.relayout('plot', {dragmode: 'select'})")
    plot = page.locator("#plot .nsewdrag").first.bounding_box()
    cx, cy = plot["x"] + plot["width"] / 2, plot["y"] + plot["height"] / 2
    with page.expect_request("**/api/selection"):
        page.mouse.move(cx - 40, cy - 40)
        page.mouse.down()
        page.mouse.move(cx + 40, cy + 40, steps=5)
        page.mouse.up()
    table = page.locator("#table")
    expect(table).to_be_visible()
    wait_idle(page)
    selections, paths = page.evaluate(BOX_DRAWN)
    assert selections == 1
    assert paths > 0

    # The first press of a double click would be counted with the drag's.
    wait_apart(page)
    with page.expect_request(lambda r: "/api/selection" in r.url and r.method == "DELETE"):
        drop(page)
    expect(table).to_be_hidden()
    assert page.evaluate(BOX_DRAWN)[0] == 0

    # A zoom draws the same figure again with new ranges alone.
    task = drawn_task(page)
    page.evaluate(
        """() => {
          const [a, b] = document.getElementById("plot")._fullLayout.xaxis.range;
          Plotly.relayout("plot", { "xaxis.range": [a + (b - a) / 4, b - (b - a) / 4] });
        }"""
    )
    new_result(page, task)
    wait_idle(page)
    expect(page.locator("#status")).to_contain_text("In view:")
    assert page.evaluate(BOX_DRAWN) == [0, 0]
    expect(table).to_be_hidden()
    assert errors == []


# Scrolls a grid to a point and waits for the strips to follow.
SCROLL_TO = """async (s, [left, top]) => {
  s.scrollLeft = left;
  s.scrollTop = top;
  s.dispatchEvent(new Event("scroll"));
  for (let i = 0; i < 2; i++) await new Promise((resolve) => requestAnimationFrame(resolve));
}"""


def test_the_left_strip_and_the_gap_left_of_it_open_their_rows_axis(
    app_page: Page,
) -> None:
    """Scrolled both ways and resized, the left strip, its left side and the gap left of it open the axis of the panel row at that height in sight, keeping the selection; above and below the strip, none."""
    from tests.e2e.test_axis_menu import add_second_y, menu_at, y_margins

    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 800, "height": 400})
    place(page, "x", "x")
    place(page, "y", "y")
    add_second_y(page, "x")
    place(page, "facet", "col")
    place(page, "color", "row")
    expect(page.locator("#stage")).to_have_class(re.compile(r"\bscrolls\b"))
    strip = page.locator(".sticky-strip.left")
    selections = box_select(page)

    # One point a row, its x taking turns through both sizes.
    checked = 0
    for size in [None, {"width": 760, "height": 380}]:
        if size:
            page.set_viewport_size(size)
            page.wait_for_timeout(300)
            page.wait_for_function(SETTLED)
        scroller = page.locator("#scroller")
        scroller.evaluate(SCROLL_TO, [10_000, 90])
        assert scroller.evaluate("(s) => s.scrollLeft") > 0
        assert scroller.evaluate("(s) => s.scrollTop") > 0
        margins = y_margins(page)
        box = strip.bounding_box()
        top, bottom = box["y"], min(box["y"] + box["height"], table_top(page) - 2)
        # The strip's right end is taken left of the edge of the margin
        # that drags (`marginhandles.js`), 3 pixels each side of it.
        xs = [
            margins["zone"] + 1,
            (margins["zone"] + margins["stage"]) / 2,
            box["x"] + 1,
            box["x"] + box["width"] - 4,
        ]
        # The levels of Facet row outside, the y columns inside.
        for i, row in enumerate(margins["rows"]):
            seen = [max(row["top"], top), min(row["bottom"], bottom)]
            if seen[1] - seen[0] < 8:
                continue
            column = ["y", "x"][i % 2]
            x, y = xs[checked % len(xs)], (seen[0] + seen[1]) / 2
            assert menu_at(page, x, y) == f"Y axis: {column}", (x, y, size)
            assert dialog_at(page, x, y) == f"Y axis: {column}", (x, y, size)
            checked += 1
        # The x strip at the bottom left is not y's.
        assert menu_at(page, margins["zone"] + 1, bottom + 5) is None
    assert checked >= 4
    assert selections == []
    expect(page.locator("#table-open")).to_be_visible()
    assert errors == []


def drag_filter_edge(page: Page, dy: float) -> None:
    """Drag the filter pane's top edge by `dy` pixels with the mouse (down when positive)."""
    box = page.locator(".filter-resize").bounding_box()
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + dy, steps=8)
    page.mouse.up()


def drop_on_filters(page: Page, source: Locator, cards: int) -> None:
    """Drag `source` to the filter pane and wait for `cards` cards, every one drawn with its summary.

    A card's summary comes later and makes the pane taller. A drag started
    meanwhile can press on what moves under the pointer; Playwright then
    presses again without releasing the button, which starts no drag.
    """
    source.drag_to(page.locator("#filters"))
    expect(page.locator(".filter-card")).to_have_count(cards)
    expect(page.locator(".filter-card-body").filter(has_text="Counting…")).to_have_count(0)


def pane_height(locator: Locator) -> float:
    """Return the height of an element in CSS pixels."""
    return locator.evaluate("e => e.getBoundingClientRect().height")


def test_the_filter_pane_steps_and_drags_its_height_keeping_the_conditions(  # noqa: PLR0915
    app_page: Page,
) -> None:
    """▲ and ▼ step the filter pane through folded, open and maximized, as a double click on its head does; its top edge drags its height within bounds, which open comes back to; none of it changes the conditions, the plot area or sends a request."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 1280, "height": 800})
    expect(page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    filters = page.locator("#filters")
    columns = page.locator("#columns")
    left = page.locator("#left")
    up = page.locator(".filter-up")
    down = page.locator(".filter-down")
    handle = page.locator(".filter-resize")

    # Open at first, below the column list.
    expect(filters).not_to_have_class(re.compile(r"\b(collapsed|maximized)\b"))
    expect(up).to_be_enabled()
    expect(down).to_be_enabled()
    expect(up).to_have_attribute("title", "Fill the left pane")
    expect(down).to_have_attribute("title", "Fold the filter pane")
    expect(handle).to_have_attribute("title", "Drag to resize")
    assert handle.evaluate("e => getComputedStyle(e).cursor") == "ns-resize"

    # A condition, applied.
    page.locator('.zone[data-role="x"] .chip').drag_to(filters)
    expect(page.locator(".filter-card .filter-range input")).to_have_count(2)
    lo, hi = page.locator(".filter-card .filter-range input").all()
    task = drawn_task(page)
    lo.fill("0")
    hi.fill("10")
    hi.press("Enter")
    new_result(page, task)
    page.wait_for_function(SETTLED)
    status = page.locator("#status")
    expect(status).to_contain_text(" (filtered)")
    values = [lo.input_value(), hi.input_value()]
    task = drawn_task(page)
    plot = page.locator("#plot").bounding_box()
    # The footer's memory is fetched about every second whatever the user does.
    requests: list[str] = []
    page.on(
        "request",
        lambda r: requests.append(r.url)
        if "/api/" in r.url and "/api/memory" not in r.url
        else None,
    )

    # Maximized: the whole left pane, the column list hidden.
    up.click()
    expect(filters).to_have_class(re.compile(r"\bmaximized\b"))
    expect(columns).to_be_hidden()
    expect(up).to_be_disabled()
    expect(down).to_have_attribute("title", "Back to the previous height")
    assert abs(pane_height(filters) - left.evaluate("e => e.clientHeight")) <= 2
    expect(status).to_contain_text(" (filtered)")
    down.click()
    expect(filters).not_to_have_class(re.compile(r"\bmaximized\b"))
    expect(columns).to_be_visible()
    default = pane_height(filters)

    # Folded: the head only, no handle.
    down.click()
    expect(filters).to_have_class(re.compile(r"\bcollapsed\b"))
    expect(down).to_be_disabled()
    expect(up).to_have_attribute("title", "Open the filter pane")
    expect(handle).to_be_hidden()
    expect(status).to_contain_text(" (filtered)")

    # A double click on the head steps once: up when folded, down otherwise.
    head = page.locator(".filter-head > span").first
    head.dblclick()
    expect(filters).not_to_have_class(re.compile(r"\bcollapsed\b"))
    head.dblclick()
    expect(filters).to_have_class(re.compile(r"\bcollapsed\b"))
    up.click()
    up.click()
    expect(filters).to_have_class(re.compile(r"\bmaximized\b"))
    head.dblclick()
    expect(filters).not_to_have_class(re.compile(r"\b(collapsed|maximized)\b"))
    # A button's double click steps by its two clicks, not a third time.
    down.dblclick()
    expect(filters).to_have_class(re.compile(r"\bcollapsed\b"))
    up.click()

    # Dragging the edge up makes the pane taller as it moves; a click alone does nothing.
    box = handle.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    assert abs(pane_height(filters) - default) <= 1
    drag_filter_edge(page, -100)
    taller = pane_height(filters)
    assert abs(taller - (default + 100)) <= 2, (default, taller)
    drag_filter_edge(page, 40)
    dragged = pane_height(filters)
    assert abs(dragged - (taller - 40)) <= 2, (taller, dragged)
    expect(columns).to_be_visible()

    # Bounds: the column list keeps 160px, the pane 80px; the state stays open.
    left_height = left.evaluate("e => e.clientHeight")
    drag_filter_edge(page, -2000)
    assert abs(pane_height(filters) - (left_height - 160)) <= 2
    expect(filters).not_to_have_class(re.compile(r"\bmaximized\b"))
    drag_filter_edge(page, 2000)
    assert abs(pane_height(filters) - 80) <= 2
    expect(filters).not_to_have_class(re.compile(r"\bcollapsed\b"))
    drag_filter_edge(page, -150)
    dragged = pane_height(filters)

    # Open comes back to the dragged height from either end.
    down.click()
    up.click()
    assert abs(pane_height(filters) - dragged) <= 1
    up.click()
    down.click()
    assert abs(pane_height(filters) - dragged) <= 1

    # Folding the left pane keeps the pane's state; the columns button opens
    # both again, the pane at the dragged height.
    down.click()
    page.locator(".activity-columns").click()
    expect(filters).to_have_class(re.compile(r"\bcollapsed\b"))
    page.locator(".activity-columns").click()
    expect(filters).not_to_have_class(re.compile(r"\bcollapsed\b"))
    assert abs(pane_height(filters) - dragged) <= 1
    up.click()
    expect(filters).to_have_class(re.compile(r"\bmaximized\b"))
    page.wait_for_function(SETTLED)
    plot = page.locator("#plot").bounding_box()

    # Dragging down from maximized brings the pane back to open.
    drag_filter_edge(page, 200)
    expect(filters).not_to_have_class(re.compile(r"\bmaximized\b"))
    expect(columns).to_be_visible()
    assert pane_height(filters) <= left_height - 160 + 2

    # A shorter window fits the height in; a taller one gives it back.
    drag_filter_edge(page, -2000)
    full = pane_height(filters)
    page.set_viewport_size({"width": 1280, "height": 600})
    shorter = left.evaluate("e => e.clientHeight")
    assert abs(pane_height(filters) - (shorter - 160)) <= 2
    page.set_viewport_size({"width": 1280, "height": 800})
    assert abs(pane_height(filters) - full) <= 2
    page.wait_for_function(SETTLED)
    requests_before_resize = len(requests)

    # Nothing of it changed the condition, the card, or the plot area. Only
    # the left pane's folding and the window's size (which change the plot
    # area) sent requests.
    expect(status).to_contain_text(" (filtered)")
    assert [lo.input_value(), hi.input_value()] == values
    assert page.locator("#plot").bounding_box() == plot
    drag_filter_edge(page, 100)
    page.locator(".filter-down").click()
    page.locator(".filter-up").click()
    page.locator(".filter-up").click()
    page.wait_for_timeout(500)
    assert len(requests) == requests_before_resize
    assert page.locator("#plot").bounding_box() == plot
    expect(status).to_contain_text(" (filtered)")
    assert errors == []


def test_the_maximized_filter_pane_scrolls_to_its_end_and_keeps_its_state_on_a_drop(
    app_page: Page,
) -> None:
    """A maximized pane scrolls to the bottom of its last card; a chip dropped on it adds a card and keeps it maximized, a known column changes nothing."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 1280, "height": 520})
    expect(page.locator("#columns .column").filter(has_text="label")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "color", "color")
    filters = page.locator("#filters")
    # Each drop waits for its card: the cards make the column list shorter,
    # and facet, last in it, moves under the pane's top edge.
    for count, role in enumerate(["x", "y"], 1):
        drop_on_filters(page, page.locator(f'.zone[data-role="{role}"] .chip'), count)
    drop_on_filters(
        page,
        page.locator("#columns .column").filter(has=page.get_by_text("facet", exact=True)),
        3,
    )
    expect(page.locator(".filter-level")).not_to_have_count(0)

    page.locator(".filter-up").click()
    expect(filters).to_have_class(re.compile(r"\bmaximized\b"))
    drop_on_filters(page, page.locator('.zone[data-role="color"] .chip'), 4)
    expect(filters).to_have_class(re.compile(r"\bmaximized\b"))
    expect(page.locator(".filter-card").nth(3).locator(".filter-level")).not_to_have_count(0)
    # A short window makes the overflow certain whatever the font metrics of the platform.
    page.set_viewport_size({"width": 1280, "height": 360})
    body = page.locator(".filter-body")
    assert body.evaluate("e => e.scrollHeight > e.clientHeight")
    body.evaluate("e => { e.scrollTop = e.scrollHeight; }")
    # No drop zone with cards: the bottom of the last card shows, 8px above the end.
    expect(page.locator(".filter-drop")).to_be_hidden()
    gap = body.evaluate(
        """(body) => {
          const c = body.querySelector('.filter-list > .filter-card:last-child').getBoundingClientRect();
          const b = body.getBoundingClientRect();
          return b.top < c.bottom && b.bottom <= innerHeight ? b.bottom - c.bottom : null;
        }"""
    )
    assert gap is not None and abs(gap - 8) <= 1
    assert body.evaluate("e => e.scrollTop + e.clientHeight >= e.scrollHeight - 1")

    # A known column changes nothing.
    page.locator('.zone[data-role="x"] .chip').drag_to(filters)
    expect(page.locator(".filter-card")).to_have_count(4)
    expect(filters).to_have_class(re.compile(r"\bmaximized\b"))
    assert errors == []
