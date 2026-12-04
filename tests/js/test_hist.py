"""JS: hist.js draws each panel's histogram behind the points, at a scale shared by every panel (Issue #459)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Draws fixed histograms with hist.js on a canvas of 200 × 100 CSS px at
# ratio 2: panel 0 spans x 10..90 and panel 1 x 110..190, both y 10..90, a
# position p at x offset + p along x and at y 90 − p along y. Returns the
# pixels asked for as [r, g, b, a].
DRAW = """async ({ hists, stat, inactive, samples }) => {
  const { drawHists } = await import("/static/js/hist.js");
  const dpr = 2;
  const canvas = document.createElement("canvas");
  canvas.width = 200 * dpr;
  canvas.height = 100 * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const xaxis = (offset) => ({ _offset: offset, _length: 80, l2p: (v) => v });
  const yaxis = { _offset: 10, _length: 80, l2p: (v) => 80 - v };
  const full = { xaxis: xaxis(10), xaxis2: xaxis(110), yaxis, yaxis2: yaxis };
  const meta = {
    panels: [
      { xaxis: "x", yaxis: "y", hist: hists[0] },
      { xaxis: "x2", yaxis: "y2", hist: hists[1] },
    ],
  };
  const alpha = (level) => (inactive.includes(level) ? 0.15 : 1);
  drawHists(ctx, full, meta, ["#ff0000", "#0000ff"], alpha, [0, 1], stat);
  const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);
  return samples.map(([x, y]) => {
    const i = (Math.floor(y * dpr) * canvas.width + Math.floor(x * dpr)) * 4;
    return Array.from(data.slice(i, i + 4));
  });
}"""

EDGES = [0, 20, 40, 60, 80]
# Panel 1 has ten times the rows of panel 0, in the same shape; level 1
# alone fills the last bin of panel 1.
SMALL = {"axis": "x", "edges": EDGES, "counts": [[0, [10, 20, 40, 0]], [1, [5, 5, 5, 5]]]}
LARGE = {"axis": "x", "edges": EDGES, "counts": [[0, [100, 200, 400, 0]], [1, [50, 50, 50, 50]]]}
CLEAR = [0, 0, 0, 0]
# The longest bar, a third of the panel's 80 px.
LONGEST = 80 / 3


def draw(page: Page, hists: list[dict], samples: list, stat: str = "count", inactive: list[int] = ()) -> list:
    """Return the pixels at `samples` after drawing `hists` on the two panels."""
    return page.evaluate(DRAW, {"hists": hists, "stat": stat, "inactive": list(inactive), "samples": samples})


def alpha(pixel: list[int]) -> float:
    """Return a pixel's opacity from 0 to 1."""
    return pixel[3] / 255


def test_count_scales_the_longest_bar_of_every_panel_to_a_third(js_page: Page) -> None:
    """In counts, the longest bar (panel 1) is a third of the panel high, ±1 CSS px, and panel 0's are ten times shorter."""
    top = 90 - LONGEST
    # Down the middle of bin 2 of panel 1 (x 150..170), and of panel 0.
    # Its bottom lies above level 1's bar (3.3 px high).
    samples = [[160.25, top - 1], [160.25, top + 1], [160.25, 85.25]]
    samples += [[60.25, 90 - LONGEST / 10 - 1], [60.25, 90 - LONGEST / 10 + 1]]
    above, inside, bottom, small_above, small_inside = draw(js_page, [SMALL, LARGE], samples)
    assert above == CLEAR
    assert inside[:3] == [255, 0, 0]
    assert alpha(inside) == pytest.approx(0.3, abs=0.01)
    assert bottom == inside
    assert small_above == CLEAR
    assert alpha(small_inside) == pytest.approx(0.3, abs=0.01)


def test_ratio_draws_the_same_shape_at_the_same_height(js_page: Page) -> None:
    """In ratios of the level's rows, a panel of ten times the rows draws the same bars; the longest is a third of the panel."""
    columns = [[x, 90 - LONGEST + d] for x in (60.25, 160.25) for d in (-1, 1)]
    small_above, small_inside, large_above, large_inside = draw(js_page, [SMALL, LARGE], columns, stat="ratio")
    assert small_above == large_above == CLEAR
    assert small_inside == large_inside
    assert alpha(small_inside) == pytest.approx(0.3, abs=0.01)


def test_levels_overlap_unstacked_and_an_inactive_one_fades(js_page: Page) -> None:
    """Both levels' bars rise from the bottom, the later over the earlier; an inactive level takes the legend's opacity too."""
    # Near the bottom of bin 0 of panel 1, where both levels have bars, and of
    # bin 3, where level 1 alone has one.
    samples = [[120.25, 89.75], [180.25, 89.75]]
    both, alone = draw(js_page, [SMALL, LARGE], samples)
    assert alpha(both) == pytest.approx(1 - 0.7 * 0.7, abs=0.01)
    assert alone[:3] == [0, 0, 255]
    assert alpha(alone) == pytest.approx(0.3, abs=0.01)
    _, faded = draw(js_page, [SMALL, LARGE], samples, inactive=[1])
    assert alpha(faded) == pytest.approx(0.3 * 0.15, abs=0.01)


def test_the_y_axis_draws_from_the_left_edge_rightwards(js_page: Page) -> None:
    """Along Y, a bar spans its bin's rows and rises from the panel's left edge, a third of its width at the longest."""
    hist = {**LARGE, "axis": "y"}
    right = 110 + LONGEST
    # Bin 2 spans y positions 40..60: CSS y 30..50.
    # Past level 1's bar (3.3 px long), level 0's alone.
    samples = [[115.25, 40.25], [right - 1, 40.25], [right + 1, 40.25], [110.25, 29]]
    edge, inside, beyond, other_bin = draw(js_page, [None, hist], samples)
    assert alpha(edge) == pytest.approx(0.3, abs=0.01)
    assert inside == edge
    assert beyond == CLEAR
    # Bin 3 (CSS y 10..30) has only level 1's bar, a quarter as long.
    assert other_bin[:3] == [0, 0, 255]


def test_nothing_is_drawn_outside_the_panel(js_page: Page) -> None:
    """Bins past the panel's ends are clipped to it."""
    hist = {"axis": "x", "edges": [-40, 0, 40, 80, 120], "counts": [[0, [5, 5, 5, 5]]]}
    samples = [[5.25, 89.75], [95.25, 89.75], [10.25, 89.75], [89.75, 89.75], [50.25, 95.25]]
    left, right, first, last, below = draw(js_page, [hist, None], samples)
    assert left == right == below == CLEAR
    assert alpha(first) == pytest.approx(0.3, abs=0.01)
    assert alpha(last) == pytest.approx(0.3, abs=0.01)


def test_a_categorical_axis_draws_a_bar_per_band(js_page: Page) -> None:
    """A categorical column's level i spans the band i ± 0.4."""
    hist = {"axis": "x", "levels": 2, "counts": [[0, [1, 2]]]}
    # The page's axis maps a band's position to CSS px: here 1 px a unit
    # would make bands too thin, so scale positions by 40.
    pixels = js_page.evaluate(
        """async (hist) => {
          const { drawHists } = await import("/static/js/hist.js");
          const canvas = document.createElement("canvas");
          canvas.width = 100;
          canvas.height = 100;
          const ctx = canvas.getContext("2d");
          const full = {
            xaxis: { _offset: 10, _length: 80, l2p: (v) => (v + 0.5) * 40 },
            yaxis: { _offset: 10, _length: 80, l2p: (v) => 80 - v },
          };
          const meta = { panels: [{ xaxis: "x", yaxis: "y", hist }] };
          drawHists(ctx, full, meta, ["#ff0000"], () => 1, [0], "count");
          const { data } = ctx.getImageData(0, 0, 100, 100);
          // Band 0 spans x 14..46, band 1 x 54..86; between them, none.
          return [[30, 89], [50, 89], [70, 89], [70, 64]].map(([x, y]) => data[(y * 100 + x) * 4 + 3]);
        }""",
        hist,
    )
    band0, gap, band1, band1_top = pixels
    assert band0 > 0
    assert gap == 0
    assert band1 > 0
    assert band1_top > 0


def test_histogram_values_and_the_largest(js_page: Page) -> None:
    """Ratios are each level's percentages of its rows in the panel; the largest value is over every panel and level."""
    result = js_page.evaluate(
        """async ([small, large]) => {
          const m = await import("/static/js/hist.js");
          const meta = { panels: [{ hist: small }, { hist: large }, { hist: null }] };
          return [m.histValues(small, "ratio"), m.largestValue(meta, "count"), m.largestValue(meta, "ratio")];
        }""",
        [SMALL, LARGE],
    )
    ratios, count, ratio = result
    assert ratios[0][0] == 0
    assert ratios[0][1] == pytest.approx([100 / 7, 200 / 7, 400 / 7, 0])
    assert ratios[1] == [1, [25, 25, 25, 25]]
    assert (count, ratio) == (400, pytest.approx(400 / 7))


def test_a_figure_of_x_alone_draws_each_bar_up_to_its_value(js_page: Page) -> None:
    """In a figure of X alone (Issue #460), a bar reaches its value on the counts' axis, not a third of the panel."""
    pixels = js_page.evaluate(
        """async (hist) => {
          const { drawHists } = await import("/static/js/hist.js");
          const canvas = document.createElement("canvas");
          canvas.width = 100;
          canvas.height = 100;
          const ctx = canvas.getContext("2d");
          // The counts' axis spans 0..80 over the panel's 80 px.
          const full = {
            xaxis: { _offset: 10, _length: 80, l2p: (v) => v },
            yaxis: { _offset: 10, _length: 80, l2p: (v) => 80 - v },
          };
          const meta = { hist_only: true, panels: [{ xaxis: "x", yaxis: "y", hist }] };
          drawHists(ctx, full, meta, ["#ff0000"], () => 1, [0], "count");
          const { data } = ctx.getImageData(0, 0, 100, 100);
          // Bin 2 (x 50..70) holds 40 rows: its bar's top at y 90 - 40.
          return [[60, 48], [60, 52], [20, 78], [20, 82]].map(([x, y]) => data[(y * 100 + x) * 4 + 3]);
        }""",
        {"axis": "x", "edges": EDGES, "counts": [[0, [10, 20, 40, 0]]]},
    )
    above, inside, above_small, inside_small = pixels
    assert above == above_small == 0
    assert inside > 0
    assert inside_small > 0


def test_the_counts_axis_runs_to_the_largest_bar_of_the_height(js_page: Page) -> None:
    """The counts' axis runs from 0 to the largest bar times 1.05, of the count or the ratio, and to 1 without bars; its name follows the height."""
    found = js_page.evaluate(
        """async () => {
          const { countAxisName, countRange } = await import("/static/js/hist.js");
          const meta = { hist_max: { count: 40, ratio: 60 } };
          const empty = { hist_max: { count: 0, ratio: 0 } };
          return [
            countRange(meta, "count"), countRange(meta, "ratio"), countRange(empty, "ratio"),
            countAxisName("count"), countAxisName("ratio"),
          ];
        }"""
    )
    assert found[0] == pytest.approx([0, 42])
    assert found[1] == pytest.approx([0, 63])
    assert found[2] == [0, 1]
    assert found[3:] == ["Count", "Ratio (%)"]


# Two levels of a panel along x: level 1 drawn over level 0.
HOVERED = {"axis": "x", "edges": EDGES, "counts": [[0, [10, 20, 40, 0]], [1, [5, 30, 5, 5]]]}


def hist_at(page: Page, hist: dict, points: list, stat: str = "count", hidden: list[int] = ()) -> list:
    """Return `histAt` of a figure of X alone at each `[x, y]` of `points`, levels 0 then 1 drawn."""
    return page.evaluate(
        """async ({ hist, points, stat, hidden }) => {
          const { histAt } = await import("/static/js/hist.js");
          const meta = { hist_only: true, panels: [{ hist }] };
          const opacity = (level) => (hidden.includes(level) ? 0 : 1);
          return points.map(([x, y]) => histAt(meta, 0, x, y, stat, [0, 1], opacity));
        }""",
        {"hist": hist, "points": points, "stat": stat, "hidden": list(hidden)},
    )


def test_the_hover_finds_the_frontmost_bar_that_holds_the_cursor(js_page: Page) -> None:
    """Of the bars of the bin under the cursor that reach its height, the last drawn answers, with its rows and their percentage; none above them."""
    points = [[30, 25], [30, 10], [50, 30], [50, 41], [80, 1], [90, 1]]
    front, front_low, under, above, last_edge, outside = hist_at(js_page, HOVERED, points)
    assert front == {"level": 1, "bin": 1, "count": 30, "ratio": pytest.approx(30 / 45 * 100)}
    assert front_low["level"] == 1
    assert under == {"level": 0, "bin": 2, "count": 40, "ratio": pytest.approx(40 / 70 * 100)}
    assert above is None
    # The last bin holds its right edge too.
    assert last_edge["bin"] == 3
    assert outside is None


def test_the_hover_follows_the_height_and_skips_the_hidden_levels(js_page: Page) -> None:
    """In ratios the cursor's height is a percentage; a level of opacity 0 has no hover."""
    ratio, hidden = hist_at(js_page, HOVERED, [[50, 50]], stat="ratio") + hist_at(
        js_page, HOVERED, [[30, 10]], hidden=[1]
    )
    assert ratio["level"] == 0
    assert hidden == {"level": 0, "bin": 1, "count": 20, "ratio": pytest.approx(20 / 70 * 100)}


def test_the_hover_of_a_categorical_x_finds_the_band_of_a_level(js_page: Page) -> None:
    """A categorical x's bins are its levels' bands, i ± 0.4."""
    hist = {"axis": "x", "levels": 2, "counts": [[0, [3, 7]]]}
    inside, gap = hist_at(js_page, hist, [[1.3, 5], [0.5, 1]])
    assert inside == {"level": 0, "bin": 1, "count": 7, "ratio": pytest.approx(70)}
    assert gap is None


# Paints the layers (layers.js) of a figure of X alone of one panel and one
# level on a canvas of 100 × 100 CSS px: the panel spans x and y 10..90, a
# position p at x 10 + p, and the counts' axis 0..80 at y 90 − p. `selection`
# is that of `ImageLayers` without its meta, which is the result's. Returns
# the opacity of the pixels asked for.
PAINT = """async ({ hist, selection, stat, samples }) => {
  const { paintLayers } = await import("/static/js/layers.js");
  const { Composites } = await import("/static/js/composite.js");
  const canvas = document.createElement("canvas");
  canvas.width = 100;
  canvas.height = 100;
  const ctx = canvas.getContext("2d");
  const full = {
    xaxis: { _offset: 10, _length: 80, l2p: (v) => v },
    yaxis: { _offset: 10, _length: 80, l2p: (v) => 80 - v },
  };
  const meta = {
    hist_only: true,
    color: { kind: "levels", shapes: 1, column: "c" },
    series: ["a"],
    colors: ["#ff0000"],
    grid: { n_series: 1, width: 80, height: 80 },
    ncol: 1,
    x_ranges: [[0, 80]],
    y_ranges: [[0, 80]],
    panels: [{ xaxis: "x", yaxis: "y", x: 0, y: 0, points: false, boxes: [], smooths: [], hist }],
  };
  const all = (n) => [...Array(n).keys()];
  const legend = {
    opacity: () => 1,
    colorOpacity: () => 1,
    order: all,
    lineOrder: all,
    pointOrder: all,
    inactive: new Set(),
  };
  const state = {
    meta,
    bitmaps: [null],
    selection: selection && { ...selection, ...(selection.hists ? { meta } : {}) },
    legend,
    composites: new Composites(),
    histogram: () => ({ stat, front: "points" }),
    smoothBand: () => "none",
  };
  paintLayers(ctx, full, new DOMMatrix([1, 0, 0, 1, 0, 0]), state);
  const { data } = ctx.getImageData(0, 0, 100, 100);
  return samples.map(([x, y]) => data[(y * 100 + x) * 4 + 3] / 255);
}"""

# Bins 0..3 span x 10..30, 30..50, 50..70 and 70..90.
WHOLE = {"axis": "x", "edges": EDGES, "counts": [[0, [10, 20, 40, 0]]]}
# The selected rows: none of bin 0, half of bin 1, all of bin 2.
CHOSEN = {"axis": "x", "edges": EDGES, "counts": [[0, [0, 10, 40, 0]]], "totals": [[0, 70]]}
DIMMED = 0.3 * 0.25
# The selected bars (0.6) over the dimmed ones.
OVER = 1 - (1 - DIMMED) * (1 - 0.6)


def paint(page: Page, samples: list, selection: dict | None = None, stat: str = "count") -> list[float]:
    """Return the opacity at `samples` after painting the layers of `WHOLE` with `selection`."""
    return page.evaluate(PAINT, {"hist": WHOLE, "selection": selection, "stat": stat, "samples": samples})


def test_a_selection_of_x_alone_fades_the_bars_under_the_selected_ones(js_page: Page) -> None:
    """The bars of a figure of X alone fade to 0.3 × 0.25 under a selection, and those of the selected rows lie over them at 0.6, in the same bins on the same axis (Issue #461)."""
    # Bin 0 low, bin 1 at 15 and 5 rows high, bin 2 low.
    samples = [[20, 85], [40, 75], [40, 85], [60, 85]]
    assert paint(js_page, samples) == pytest.approx([0.3] * 4, abs=0.01)
    found = paint(js_page, samples, {"hists": [CHOSEN]})
    assert found == pytest.approx([DIMMED, DIMMED, OVER, OVER], abs=0.01)


def test_the_ratio_of_the_selected_bars_is_of_the_rows_of_the_whole_bars(js_page: Page) -> None:
    """In ratios the selected bars stand on the whole bars' scale: bin 2's 40 of 70 rows, as high as the whole bar, not 40 of the 50 selected rows."""
    # 40 / 70 = 57.1 %: the bar's top at y 90 − 57.1 = 32.9.
    above, inside = paint(js_page, [[60, 30], [60, 35]], {"hists": [CHOSEN]}, stat="ratio")
    assert above == 0
    assert inside == pytest.approx(OVER, abs=0.01)


def test_until_the_layer_comes_the_box_shows_the_bars_in_it(js_page: Page) -> None:
    """Before the selected rows' layer comes, the whole bars are drawn at 0.6 in the box (x 30..70 here) and fade outside it."""
    box = {"panel": 0, "x_range": [30, 70], "y_range": [0, 80]}
    found = paint(js_page, [[20, 85], [40, 75], [60, 85], [80, 85]], {"box": box})
    assert found == pytest.approx([DIMMED, OVER, OVER, 0], abs=0.01)


def bar_at(
    page: Page,
    hist: dict,
    points: list,
    stat: str = "count",
    hidden: list[int] = (),
    categorical: bool = False,
    reversed_: bool = False,
) -> list:
    """Return `barAt` of a scatter plot's panel at each CSS pixel `[x, y]` of `points`, levels 0 then 1 drawn: the panel spans x and y 10..90, a position p at x 10 + p (10 + 40 p + 20 with `categorical`) and at y 90 − p; both axes reversed with `reversed_`, p at x 90 − p and y 10 + p."""
    return page.evaluate(
        """async ({ hist, points, stat, hidden, categorical, reversed }) => {
          const { barAt } = await import("/static/js/hist.js");
          // An axis of the positions `l2p` maps to its pixels, and back.
          const axis = (l2p, p2l) => ({ _offset: 10, _length: 80, l2p, p2l });
          const flip = (v) => 80 - v;
          const same = (v) => v;
          const xaxis = categorical
            ? axis((v) => v * 40 + 20, (p) => (p - 20) / 40)
            : reversed ? axis(flip, flip) : axis(same, same);
          const full = { xaxis, yaxis: reversed ? axis(same, same) : axis(flip, flip) };
          const meta = { panels: [{ xaxis: "x", yaxis: "y", hist }] };
          const opacity = (level) => (hidden.includes(level) ? 0 : 1);
          return points.map(([x, y]) => barAt(meta, full, 0, x, y, stat, [0, 1], opacity));
        }""",
        {
            "hist": hist,
            "points": points,
            "stat": stat,
            "hidden": list(hidden),
            "categorical": categorical,
            "reversed": reversed_,
        },
    )


def test_the_bar_in_front_under_a_pixel_is_the_frontmost_that_holds_it(js_page: Page) -> None:
    """Along x the bars rise from the panel's bottom edge, the longest (40 rows) a third of its 80 px: of the bars of the bin under the pixel, the last drawn that reaches it answers (Issue #475)."""
    # Bin 1 (x 30..50): level 1's 30 rows reach y 70, level 0's 20 rows y 76.7.
    both, front_only, above, other, outside, left = bar_at(
        js_page, HOVERED, [[40, 85], [40, 72], [40, 65], [60, 85], [40, 95], [5, 85]]
    )
    assert both == {"level": 1, "bin": 1, "count": 30, "ratio": pytest.approx(30 / 45 * 100)}
    assert front_only["level"] == 1
    assert above is None
    # Bin 2: level 1's 5 rows reach y 86.7 only, level 0's 40 rows y 63.3.
    assert other == {"level": 0, "bin": 2, "count": 40, "ratio": pytest.approx(40 / 70 * 100)}
    assert outside is None
    assert left is None


def test_the_bar_in_front_follows_the_height_and_skips_the_hidden_levels(js_page: Page) -> None:
    """In ratios level 1's 66.7 % of bin 1 is the longest bar and reaches y 63.3; a level of opacity 0 has no bar."""
    ratio, count, hidden = bar_at(js_page, HOVERED, [[40, 68]], stat="ratio") + bar_at(
        js_page, HOVERED, [[40, 68], [40, 85]], hidden=[1]
    )
    assert ratio["level"] == 1
    assert count is None
    assert hidden == {"level": 0, "bin": 1, "count": 20, "ratio": pytest.approx(20 / 70 * 100)}


def test_the_bar_in_front_along_y_and_of_a_categorical_x(js_page: Page) -> None:
    """Along y the bars rise from the left edge in the bins' rows; a categorical x's bins are its levels' bands, i ± 0.4."""
    along_y = {"axis": "y", "edges": EDGES, "counts": [[0, [10, 20, 40, 0]]]}
    # Bin 1 spans y 70..50 and reaches x 23.3; bin 2 spans y 50..30 and reaches x 36.7.
    inside, beyond, longest = bar_at(js_page, along_y, [[15, 60], [30, 60], [30, 40]])
    assert inside == {"level": 0, "bin": 1, "count": 20, "ratio": pytest.approx(20 / 70 * 100)}
    assert beyond is None
    assert longest["bin"] == 2
    # Level 0's band spans x 14..46 (3 rows, to y 78.6), level 1's x 54..86 (7 rows, to y 63.3).
    categorical = {"axis": "x", "levels": 2, "counts": [[0, [3, 7]]]}
    second, gap, first = bar_at(js_page, categorical, [[70, 70], [50, 88], [30, 88]], categorical=True)
    assert second == {"level": 0, "bin": 1, "count": 7, "ratio": pytest.approx(70)}
    assert gap is None
    assert first["bin"] == 0


@pytest.mark.parametrize("reversed_", [False, True], ids=["axes", "reversed-axes"])
def test_a_pixel_on_the_edge_of_two_bins_is_of_the_right_one(js_page: Page, reversed_: bool) -> None:
    """A numeric bin holds its left edge, as its values do: the pixel of position 40, between an empty bin and one of 10 rows, is of the second along x and along y, whatever the axes' direction (review of PR #481)."""
    along_x = {"axis": "x", "edges": [0, 40, 80], "counts": [[0, [0, 10]]]}
    along_y = {**along_x, "axis": "y"}
    # Position 40 is at x 50 and y 50 either way; the bars rise 26.7 px from
    # the bottom (left) edge on screen, whatever the direction.
    on_x, on_y = bar_at(js_page, along_x, [[50, 85]], reversed_=reversed_) + bar_at(
        js_page, along_y, [[15, 50]], reversed_=reversed_
    )
    assert on_x == {"level": 0, "bin": 1, "count": 10, "ratio": pytest.approx(100)}
    assert on_y == {"level": 0, "bin": 1, "count": 10, "ratio": pytest.approx(100)}


def test_a_figure_of_x_alone_has_no_bar_in_front(js_page: Page) -> None:
    """A figure of X alone finds its bars by `histAt`, on its counts' axis."""
    found = js_page.evaluate(
        """async () => {
          const { barAt } = await import("/static/js/hist.js");
          const full = {
            xaxis: { _offset: 10, _length: 80, l2p: (v) => v },
            yaxis: { _offset: 10, _length: 80, l2p: (v) => 80 - v },
          };
          const hist = { axis: "x", edges: [0, 40, 80], counts: [[0, [5, 5]]] };
          const meta = { hist_only: true, panels: [{ xaxis: "x", yaxis: "y", hist }] };
          return barAt(meta, full, 0, 30, 85, "count", [0], () => 1);
        }"""
    )
    assert found is None


# Paints the layers (layers.js) of a scatter plot of two panels and one red
# level on a canvas of 200 × 100 CSS px: panel 0 spans x 10..90 with the bars
# of `WHOLE` (bin 2, x 50..70, 40 rows up to y 63.3) and panel 1 x 110..190
# without bars, both y 10..90. The points cover both panels in blue at an
# opacity of 0.5. `boxes` puts a box plot in panel 0, away from the samples;
# `selection` is that of `ImageLayers`. Returns the pixels asked for as
# [r, g, b, a].
PAINT_FRONT = """async ({ front, boxes, selection, samples }) => {
  const { paintLayers } = await import("/static/js/layers.js");
  const { Composites } = await import("/static/js/composite.js");
  const canvas = document.createElement("canvas");
  canvas.width = 200;
  canvas.height = 100;
  const ctx = canvas.getContext("2d");
  const xaxis = (offset) => ({ _offset: offset, _length: 80, l2p: (v) => v });
  const yaxis = { _offset: 10, _length: 80, l2p: (v) => 80 - v };
  const full = { xaxis: xaxis(10), xaxis2: xaxis(110), yaxis, yaxis2: yaxis };
  const points = new OffscreenCanvas(160, 80);
  const pc = points.getContext("2d");
  pc.fillStyle = "rgba(0, 0, 255, 0.5)";
  pc.fillRect(0, 0, 160, 80);
  const panel = { x: 0, y: 0, points: true, smooths: [] };
  const meta = {
    hist_only: false,
    color: { kind: "levels", shapes: 1, column: "c" },
    series: ["a"],
    colors: ["#ff0000"],
    grid: { n_series: 1, width: 80, height: 80 },
    ncol: 2,
    x_ranges: [[0, 80]],
    y_ranges: [[0, 80]],
    panels: [
      { ...panel, xaxis: "x", yaxis: "y", hist: HIST, boxes: boxes ? [[1, 0, 10, 70, 72, 74, 76, 78]] : [] },
      { ...panel, xaxis: "x2", yaxis: "y2", hist: null, boxes: [] },
    ],
  };
  const all = (n) => [...Array(n).keys()];
  const legend = {
    opacity: () => 1,
    colorOpacity: () => 1,
    order: all,
    lineOrder: all,
    pointOrder: all,
    inactive: new Set(),
  };
  const state = {
    meta,
    bitmaps: [points],
    selection,
    legend,
    composites: new Composites(),
    histogram: () => ({ stat: "count", front }),
    smoothBand: () => "none",
  };
  paintLayers(ctx, full, new DOMMatrix([1, 0, 0, 1, 0, 0]), state);
  const { data } = ctx.getImageData(0, 0, 200, 100);
  return samples.map(([x, y]) => Array.from(data.slice((y * 200 + x) * 4, (y * 200 + x) * 4 + 4)));
}""".replace("HIST", str(WHOLE).replace("'", '"'))

RED = (255, 0, 0)
BLUE = (0, 0, 255)
# Over the bars of bin 2, beside them in panel 0, and in panel 1.
FRONT_SAMPLES = [[60, 85], [60, 40], [160, 85]]


def over(*layers: tuple[tuple[int, int, int], float]) -> list[float]:
    """Return the pixel of `layers` (color, opacity) drawn bottom first on a clear canvas, as [r, g, b, a]."""
    color, alpha = (0.0, 0.0, 0.0), 0.0
    for top, opacity in layers:
        out = opacity + alpha * (1 - opacity)
        color = tuple((t * opacity + c * alpha * (1 - opacity)) / out for t, c in zip(top, color, strict=True))
        alpha = out
    return [*color, alpha * 255]


def paint_front(page: Page, front: str, boxes: bool = False, selection: dict | None = None) -> list:
    """Return the pixels of `FRONT_SAMPLES` after painting the layers with the bars or the points in front."""
    args = {"front": front, "boxes": boxes, "selection": selection, "samples": FRONT_SAMPLES}
    return page.evaluate(PAINT_FRONT, args)


def assert_pixels(found: list, expected: list) -> None:
    """Assert each pixel's channels within the rounding of 8 bits over a few layers."""
    for pixel, want in zip(found, expected, strict=True):
        assert pixel == pytest.approx(want, abs=4)


def test_the_points_in_front_lie_over_the_bars(js_page: Page) -> None:
    """With the points in front the bars (0.3) lie under the points, as before (Issue #459)."""
    assert_pixels(paint_front(js_page, "points"), [over((RED, 0.3), (BLUE, 0.5)), over((BLUE, 0.5)), over((BLUE, 0.5))])


@pytest.mark.parametrize("boxes", [False, True], ids=["bars", "bars-and-boxes"])
def test_the_bars_in_front_lie_over_the_faded_points(js_page: Page, boxes: bool) -> None:
    """With the bars in front they lie over the points at 0.6, and the points of their panel fade by 0.3, once under box plots too; a panel without bars keeps its points (Issue #475)."""
    found = paint_front(js_page, "hist", boxes=boxes)
    faded = (BLUE, 0.5 * 0.3)
    assert_pixels(found, [over(faded, (RED, 0.6)), over(faded), over((BLUE, 0.5))])


def test_the_selected_points_lie_over_the_bars_in_front(js_page: Page) -> None:
    """Under a selection every point fades by 0.25 more, the bars stay at 0.6, and the selected rows' points (the box's, x 40..80 of panel 0) lie over the bars at their opacity."""
    box = {"panel": 0, "x_range": [40, 80], "y_range": [0, 80]}
    found = paint_front(js_page, "hist", selection={"box": box})
    dimmed = (BLUE, 0.5 * 0.3 * 0.25)
    expected = [
        over(dimmed, (RED, 0.6), (BLUE, 0.5)),
        over(dimmed, (BLUE, 0.5)),
        over((BLUE, 0.5 * 0.25)),
    ]
    assert_pixels(found, expected)
