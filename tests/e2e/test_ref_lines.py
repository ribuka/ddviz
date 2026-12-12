"""E2E: the axis dialog's reference lines of each panel's mean plus or minus n standard deviations and quantiles (Issue #313)."""

from __future__ import annotations

import base64
import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.test_app_menu import in_window
from tests.e2e.test_axis_format import open_dialog
from tests.e2e.test_axis_freeze import add_filter, set_range
from tests.e2e.test_kept_ranges import settle, zoom
from tests.e2e.test_scatter import place, watch_errors

pytestmark = pytest.mark.e2e

ROWS = 2_000
PLOT = re.compile(r"/api/plot$")
UNDO = "Undo (Ctrl+Z)"
REDO = "Redo (Ctrl+Y)"
# The lines of the statistics drawn: each one's y axis, place and label.
SHAPES = """() => (document.getElementById('plot').layout.shapes ?? [])
  .filter((s) => s.label)
  .map((s) => [s.yref, s.y0, s.label.text])"""


@pytest.fixture
def scatter_frame() -> pl.DataFrame:
    """Return x, a y whose two Facet column levels differ in mean and spread, and a column to filter by."""
    rng = np.random.default_rng(313)
    g = np.where(np.arange(ROWS) % 2 == 0, "g0", "g1")
    y = np.where(g == "g0", rng.normal(10, 2, ROWS), rng.normal(-5, 5, ROWS))
    return pl.DataFrame(
        {"x": rng.random(ROWS) * 10, "y": y, "g": g, "k": rng.random(ROWS)}
    )


@pytest.fixture
def scatter_path(tmp_path: Path, scatter_frame: pl.DataFrame) -> Path:
    """Write `scatter_frame` (overrides the shared data)."""
    path = tmp_path / "ref.parquet"
    scatter_frame.write_parquet(path)
    return path


def expected(frame: pl.DataFrame, n: float, p: float | None = None) -> list:
    """Return the lines of μ ± nσ (and of the percentile p) of each Facet column level's y, as `SHAPES` lists them."""
    out = []
    for axis, level in (("y", "g0"), ("y2", "g1")):
        values = frame.filter(pl.col("g") == level)["y"].to_numpy()
        mean, std = values.mean(), values.std(ddof=1)
        out += [
            [axis, pytest.approx(mean + n * std, rel=1e-6), f"+{n}σ"],
            [axis, pytest.approx(mean - n * std, rel=1e-6), f"−{n}σ"],
        ]
        if p is not None:
            out.append([axis, pytest.approx(np.percentile(values, p), rel=1e-6), f"P{p}"])
    return sorted(out, key=lambda line: line[0])


def drawn(page: Page) -> list:
    """Return the lines of the statistics drawn, by their y axis."""
    return sorted(page.evaluate(SHAPES), key=lambda line: line[0])


def add(dialog: Locator, kind: str, text: str) -> None:
    """Add a reference line of a kind in the dialog."""
    dialog.locator("select[name=line-type]").select_option(kind)
    dialog.locator("input[name=line]").fill(text)
    dialog.get_by_role("button", name="Add").click()


@pytest.mark.parametrize("desktop", [True])
def test_lines_of_each_panels_statistics(app_page: Page, scatter_frame: pl.DataFrame) -> None:
    """μ ± 2σ plots once and lies at each panel's own values; another n within the range of the data (Issue #492) moves it without a plot; a percentile plots once; undo and redo of them plot none; a zoom keeps the lines; a filter moves them to its rows."""
    page = app_page
    # The buttons of undo, redo and the favorites are the window's (Issue #521).
    in_window(page)
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "g", "col")
    plots: list[str] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.url))

    dialog = open_dialog(page, "y")
    add(dialog, "sigma", "2")
    dialog.get_by_role("button", name="Apply").click()
    settle(page)
    assert len(plots) == 1
    assert drawn(page) == expected(scatter_frame, 2)

    # Another n is drawn from the statistics the result has: μ ± 2.5σ of
    # both panels lies within the range of the data (μ − 3σ of g1 does not).
    dialog.locator(".axis-dialog-line").get_by_role("button", name="Delete").click()
    add(dialog, "sigma", "2.5")
    dialog.get_by_role("button", name="Apply").click()
    page.wait_for_function(f"() => ({SHAPES})().some((s) => s[2] === '+2.5σ')")
    settle(page)
    assert len(plots) == 1
    assert drawn(page) == expected(scatter_frame, 2.5)

    # A new percentile plots once more.
    add(dialog, "quantile", "95")
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_have_count(0)
    settle(page)
    assert len(plots) == 2
    assert drawn(page) == expected(scatter_frame, 2.5, 95)

    # Undo and redo of the dialog's settings draw from the statistics the
    # result has, without a plot.
    for button, n, p in [(UNDO, 2.5, None), (UNDO, 2, None), (REDO, 2.5, None), (REDO, 2.5, 95)]:
        want = expected(scatter_frame, n, p)
        page.get_by_role("button", name=button).click()
        page.wait_for_function(
            f"(labels) => JSON.stringify(({SHAPES})().map((s) => s[2]).sort()) === JSON.stringify(labels)",
            arg=sorted(line[2] for line in want),
        )
        settle(page)
        assert drawn(page) == want
    assert len(plots) == 2

    # A zoom keeps the lines at their values.
    zoom(page, {"yaxis.range": [0, 12]})
    assert len(plots) == 2
    assert drawn(page) == expected(scatter_frame, 2.5, 95)

    # A filter moves them to the values of its rows.
    add_filter(page, "k")
    set_range(page, "k", "0", "0.5")
    narrowed = scatter_frame.filter(pl.col("k") <= 0.5)
    assert drawn(page) == expected(narrowed, 2.5, 95)
    assert len(plots) == 2
    assert errors == []


# The panel of the first x and y axes as `[left, top, width, height]` in
# CSS pixels of the page, and the rows of the panel (from its top) between
# which a y band from `low` to `high` lies.
PANEL = """([low, high]) => {
  const gd = document.getElementById('plot');
  const { xaxis, yaxis } = gd._fullLayout;
  const box = gd.getBoundingClientRect();
  const rows = [yaxis.l2p(high), yaxis.l2p(low)];
  return { clip: [box.left + xaxis._offset, box.top + yaxis._offset, xaxis._length, yaxis._length], rows };
}"""

# Compares two screenshots of the panel (base64 PNGs of the same size): the
# most frequent color of the points before (neither white nor gray), the
# pixels in the band's rows (`[top, bottom]`, kept 2 pixels inside) that
# were white before and what they are after, and how many of the pixels of
# the points' color stayed the same.
COMPARE = """async ([before, after, [top, bottom]]) => {
  const load = async (b64) => {
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const bitmap = await createImageBitmap(new Blob([bytes], { type: 'image/png' }));
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
    const ctx = canvas.getContext('2d');
    ctx.drawImage(bitmap, 0, 0);
    return ctx.getImageData(0, 0, bitmap.width, bitmap.height);
  };
  const [a, b] = [await load(before), await load(after)];
  const at = (img, i) => [img.data[i], img.data[i + 1], img.data[i + 2]];
  const gray = ([r, g, bl]) => r === g && g === bl;
  const counts = new Map();
  for (let i = 0; i < a.data.length; i += 4) {
    const c = at(a, i);
    if (!gray(c)) counts.set(c.join(), (counts.get(c.join()) ?? 0) + 1);
  }
  const point = [...counts].sort((x, y) => y[1] - x[1])[0][0];
  const filled = new Map();
  let points = 0;
  let kept = 0;
  for (let y = 0; y < a.height; y += 1) {
    for (let x = 0; x < a.width; x += 1) {
      const i = (y * a.width + x) * 4;
      const was = at(a, i).join();
      if (was === point && y > top + 2 && y < bottom - 2) {
        points += 1;
        if (at(b, i).join() === was) kept += 1;
      }
      if (was === '255,255,255' && y > top + 2 && y < bottom - 2) {
        const now = at(b, i).join();
        filled.set(now, (filled.get(now) ?? 0) + 1);
      }
    }
  }
  return { point, points, kept, filled: [...filled] };
}"""


def test_a_band_paints_its_range_under_the_points(app_page: Page) -> None:
    """A Y range band paints the panel's empty pixels between its ends in its color at 0.15 and leaves the pixels of the points in their color (Issue #463)."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    settle(page)
    panel = page.evaluate(PANEL, [-5, 5])
    left, top, width, height = panel["clip"]
    clip = {"x": left + 2, "y": top + 2, "width": width - 4, "height": height - 4}
    rows = [panel["rows"][0] - 2, panel["rows"][1] - 2]
    page.mouse.move(0, 0)
    before = page.screenshot(clip=clip, scale="css", animations="disabled")

    dialog = open_dialog(page, "y")
    dialog.locator("select[name=line-type]").select_option("range")
    dialog.locator("input[name=line]").fill("-5")
    dialog.locator("input[name=line-upper]").fill("5")
    dialog.get_by_role("button", name="Add").click()
    dialog.locator(".axis-dialog-line input[type=color]").evaluate(
        "(e) => { e.value = '#ff0000'; e.dispatchEvent(new Event('input')); }"
    )
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_have_count(0)
    page.wait_for_function("() => (document.getElementById('plot').layout.shapes ?? []).some((s) => s.type === 'rect')")
    settle(page)
    assert page.evaluate(PANEL, [-5, 5]) == panel
    page.mouse.move(0, 0)
    after = page.screenshot(clip=clip, scale="css", animations="disabled")

    got = page.evaluate(COMPARE, [base64.b64encode(before).decode(), base64.b64encode(after).decode(), rows])
    # White under a red band of 0.15: 255 * 0.85 on green and blue.
    filled = dict(got["filled"])
    tinted = sum(count for color, count in filled.items() if _near(color, (255, 217, 217)))
    assert tinted > 0.99 * sum(filled.values()), got["filled"][:5]
    assert got["points"] > 100
    assert got["kept"] == got["points"]
    assert errors == []


def _near(color: str, want: tuple[int, int, int]) -> bool:
    """Whether a color written as "r,g,b" is within 2 of `want` on each channel."""
    return all(abs(int(c) - w) <= 2 for c, w in zip(color.split(","), want, strict=True))


# The lines of the statistics drawn on the x axes, as `SHAPES` lists them.
X_SHAPES = SHAPES.replace("s.yref, s.y0", "s.xref, s.x0")


def x_range(page: Page) -> list[float]:
    """Return the range the x axes show (the panels share it)."""
    return page.evaluate("document.getElementById('plot')._fullLayout.xaxis.range")


def shown_auto(frame: pl.DataFrame, auto: list[float], n: float) -> list[float]:
    """Return the automatic range `auto` of x widened to hold μ ± nσ of x of each Facet column level, by the formula of Issue #492."""
    ends = []
    for level in ("g0", "g1"):
        values = frame.filter(pl.col("g") == level)["x"].to_numpy()
        mean, std = values.mean(), values.std(ddof=1)
        ends.append((mean - n * std, mean + n * std))
    low, high = min(e[0] for e in ends), max(e[1] for e in ends)
    a, b = auto
    lo, hi = min(a, low), max(b, high)
    pad = (hi - lo) * 0.02
    return [lo - pad if low < a else a, hi + pad if high > b else b]


def apply_sigma(dialog: Locator, n: str) -> None:
    """Put the one line of μ ± nσ in place of the dialog's lines, and apply it."""
    for remove in dialog.locator(".axis-dialog-line").get_by_role("button", name="Delete").all():
        remove.click()
    add(dialog, "sigma", n)
    dialog.get_by_role("button", name="Apply").click()


def test_the_automatic_range_holds_the_lines_of_the_deviations(
    app_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """μ ± 2σ of a uniform x plots once and the x axis spans the lines of both panels, Reset axes too; n = 1 plots back to the range of the data; n = 1.5 within it draws without a plot; a filter with another n than the result's plots (Issue #492)."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "g", "col")
    settle(page)
    plots: list[str] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.url))

    dialog = open_dialog(page, "x")
    with page.expect_response(PLOT) as response:
        apply_sigma(dialog, "2")
    settle(page)
    meta = response.value.json()["meta"]
    assert len(plots) == 1
    widened = shown_auto(scatter_frame, meta["x_auto"][0], 2)
    # The lines of a uniform column at n = 2 leave the range of the data.
    assert widened[0] < meta["x_auto"][0][0]
    assert widened[1] > meta["x_auto"][0][1]
    assert meta["x_shown_auto"][0] == pytest.approx(widened)
    # The range of the fields, left as the dialog opened, does not undo it.
    assert x_range(page) == pytest.approx(widened)
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_have_count(0)
    settle(page)
    assert x_range(page) == pytest.approx(widened)

    # Reset axes, a double click on the plot area, goes back to it.
    zoom(page, {"xaxis.range": [2, 3]})
    box = page.locator("#plot .nsewdrag").first.bounding_box()
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    settle(page)
    assert x_range(page) == pytest.approx(widened)
    assert len(plots) == 1

    # n = 1 lies within the range of the data: the range goes back to it.
    dialog = open_dialog(page, "x")
    with page.expect_response(PLOT) as response:
        apply_sigma(dialog, "1")
    settle(page)
    meta = response.value.json()["meta"]
    assert len(plots) == 2
    assert meta["x_shown_auto"] == meta["x_auto"]
    assert x_range(page) == pytest.approx(meta["x_auto"][0])

    # n = 1.5 is within it too: drawn from the statistics, without a plot.
    apply_sigma(dialog, "1.5")
    page.wait_for_function(f"() => ({X_SHAPES})().some((s) => s[2] === '+1.5σ')")
    settle(page)
    assert len(plots) == 2
    assert x_range(page) == pytest.approx(meta["x_auto"][0])
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_have_count(0)

    # A filter with n = 1.5 against the result's 1 plots the graph again.
    add_filter(page, "k")
    set_range(page, "k", "0", "0.5")
    assert len(plots) == 3
    assert errors == []
