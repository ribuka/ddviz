"""JS: ecdf.js, the ECDF of a figure of X alone: its values, its step lines, the selection over them and the hover (Issue #476)."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from playwright.sync_api import Page

from tests.js.test_hist import (
    CHOSEN,
    CLEAR,
    GREEN,
    PANEL_0,
    PANEL_1,
    RED,
    alpha,
    assert_pixels,
    draw_alone,
    paint,
)

pytestmark = pytest.mark.js


def ecdf_values(page: Page, hist: dict, stat: str) -> list:
    """Return `ecdfValues` of `hist` for the height `stat`."""
    return page.evaluate(
        """async ([hist, stat]) => {
          const { ecdfValues } = await import("/static/js/ecdf.js");
          return ecdfValues(hist, stat);
        }""",
        [hist, stat],
    )


def test_the_lines_count_the_rows_up_to_each_bin(js_page: Page) -> None:
    """In counts a level's line ends at its rows; in ratio at 100; in ratio of the panel at the level's share of the panel's rows (8 of 16, 12 of 20)."""
    assert ecdf_values(js_page, PANEL_0, "count") == [[0, [4, 4, 6, 8, 8]], [1, [2, 4, 4, 8, 8]]]
    assert ecdf_values(js_page, PANEL_0, "ratio") == [[0, [50, 50, 75, 100, 100]], [1, [25, 50, 50, 100, 100]]]
    assert ecdf_values(js_page, PANEL_0, "ratio_panel") == [
        [0, [25, 25, 37.5, 50, 50]],
        [1, [12.5, 25, 25, 50, 50]],
    ]
    ends = [values[-1] for _, values in ecdf_values(js_page, PANEL_1, "ratio")]
    assert ends == [100, 100, 100]
    shares = [values[-1] for _, values in ecdf_values(js_page, PANEL_1, "ratio_panel")]
    assert shares == [10, 30, 60]


def test_a_selections_lines_divide_by_its_results_rows(js_page: Page) -> None:
    """A selection's lines take the whole result's rows (`totals`) as their 100 %: its 50 of 70 rows end at 71.4 %."""
    (line,) = ecdf_values(js_page, CHOSEN, "ratio")
    assert line == [0, pytest.approx([0, 1000 / 70, 5000 / 70, 5000 / 70])]


def test_the_lines_step_up_at_the_right_edge_of_each_bin(js_page: Page) -> None:
    """On an axis of 0.8 px a percent, level 0 of panel 0 runs at 50 % (y 50) over bins 1 and 2 and rises at x 26, level 1 at 25 % (y 70) over bin 1; both 2 px wide at full opacity, the inactive at the legend's."""
    samples = [[34.25, 50.25], [34.25, 70.25], [34.25, 60.25], [26.25, 60.25], [34.25, 52.25]]
    histogram = {"stat": "ratio", "multiple": "layer"}
    found = draw_alone(js_page, samples, histogram, kind="ecdf", scale=0.8)
    level_0, level_1, between, rise, beside = found
    assert_pixels([level_0, level_1, rise], [[*RED, 255], [*GREEN, 255], [*RED, 255]])
    assert between == beside == CLEAR
    faded, *_ = draw_alone(js_page, samples, histogram, kind="ecdf", scale=0.8, inactive=[0])
    assert alpha(faded) == pytest.approx(0.15, abs=0.01)


def test_a_categorical_x_draws_bars_in_a_figure_of_its_ecdf(js_page: Page) -> None:
    """A panel without edges (a categorical x) draws its bars, not a line, though the figure draws its ECDF."""
    found = js_page.evaluate(
        """async () => {
          const { drawHists } = await import("/static/js/hist.js");
          const { drawEcdfs } = await import("/static/js/ecdf.js");
          const canvas = document.createElement("canvas");
          canvas.width = 100;
          canvas.height = 100;
          const ctx = canvas.getContext("2d");
          const full = {
            xaxis: { _offset: 10, _length: 80, l2p: (v) => (v + 0.5) * 40 },
            yaxis: { _offset: 10, _length: 80, l2p: (v) => 80 - v },
          };
          const hist = { axis: "x", levels: 2, counts: [[0, [10, 20]]] };
          const meta = { hist_only: true, hist_kind: "ecdf", panels: [{ xaxis: "x", yaxis: "y", hist }] };
          const histogram = { stat: "count", multiple: "layer" };
          drawHists(ctx, full, meta, ["#ff0000"], () => 1, [0], histogram);
          drawEcdfs(ctx, full, meta, ["#ff0000"], () => 1, [0], "count");
          return ctx.getImageData(70, 85, 1, 1).data[3];
        }"""
    )
    assert found / 255 == pytest.approx(0.3, abs=0.01)


def test_a_selection_draws_its_lines_over_the_faded_ones(js_page: Page) -> None:
    """Under a selection the whole line fades to 0.25 and the selected rows' line lies over it at full opacity, on the whole rows: in counts the whole line runs at y 80 over bin 1 and y 60 over bin 2, the selected one at y 90 then 80."""
    found = paint(js_page, [[40, 80], [60, 80], [60, 60]], {"hists": [CHOSEN]}, kind="ecdf")
    assert found == pytest.approx([0.25, 1, 0.25], abs=0.01)
    box = {"panel": 0, "x_range": [50, 70], "y_range": [0, 80]}
    assert paint(js_page, [[40, 80], [60, 60]], {"box": box}, kind="ecdf") == pytest.approx([0.25, 1], abs=0.01)


def ecdf_at(page: Page, points: list, hidden: Sequence[int] = ()) -> list:
    """Return `ecdfAt` of `PANEL_0` in ratio at each CSS pixel `[x, y]` of `points`, within 20 px: the panel spans x and y 10..90, a position p at x 10 + p, the counts' axis at 0.8 px a percent up from y 90; levels 0 then 1 drawn."""
    return page.evaluate(
        """async ({ hist, points, hidden }) => {
          const { ecdfAt } = await import("/static/js/ecdf.js");
          const full = {
            xaxis: { _offset: 10, _length: 80, l2p: (v) => v, p2l: (p) => p },
            yaxis: { _offset: 10, _length: 80, l2p: (v) => 80 - v * 0.8, p2l: (p) => (80 - p) / 0.8 },
          };
          const meta = { hist_only: true, hist_kind: "ecdf", panels: [{ xaxis: "x", yaxis: "y", hist }] };
          const opacity = (level) => (hidden.includes(level) ? 0 : 1);
          return points.map(([x, y]) => ecdfAt(meta, full, 0, x, y, "ratio", [0, 1], opacity, 20));
        }""",
        {"hist": PANEL_0, "points": points, "hidden": list(hidden)},
    )


def test_the_hover_finds_the_nearest_line_within_20_px(js_page: Page) -> None:
    """The nearest line answers with the rows up to the right edge of the bin at the cursor; on a tie the frontmost; none past 20 px; a hidden level has none."""
    near_1, near_0, tie, far = ecdf_at(js_page, [[38, 67], [66, 33], [34, 60], [34, 20]])
    assert near_1 == {"level": 1, "bin": 1, "count": 4, "ratio": 50, "ratioPanel": 25}
    assert near_0 == {"level": 0, "bin": 3, "count": 8, "ratio": 100, "ratioPanel": 50}
    assert tie["level"] == 1
    assert far is None
    (hidden,) = ecdf_at(js_page, [[38, 67]], hidden=[1])
    assert hidden["level"] == 0
    # Left of the first bin, the first bin's numbers.
    (outside,) = ecdf_at(js_page, [[5, 88]])
    assert outside["bin"] == 0
