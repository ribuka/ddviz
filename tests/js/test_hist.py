"""JS: hist.js draws each panel's histogram behind the points, at a scale shared by every panel (Issue #459)."""

from __future__ import annotations

from collections.abc import Sequence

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
  drawHists(ctx, full, meta, ["#ff0000", "#0000ff"], alpha, [0, 1], { stat, multiple: "layer" });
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


def draw(page: Page, hists: list[dict], samples: list, stat: str = "count", inactive: Sequence[int] = ()) -> list:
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
          drawHists(ctx, full, meta, ["#ff0000"], () => 1, [0], { stat: "count", multiple: "layer" });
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
          return [
            m.histValues(small, "ratio"), m.largestValue(meta, "count"), m.largestValue(meta, "ratio"),
            m.histValues(small, "ratio_panel"), m.largestValue(meta, "ratio_panel"),
          ];
        }""",
        [SMALL, LARGE],
    )
    ratios, count, ratio, panel_ratios, panel_ratio = result
    assert ratios[0][0] == 0
    assert ratios[0][1] == pytest.approx([100 / 7, 200 / 7, 400 / 7, 0])
    assert ratios[1] == [1, [25, 25, 25, 25]]
    assert (count, ratio) == (400, pytest.approx(400 / 7))
    # The panel's 90 rows of both levels (Issue #476).
    assert panel_ratios[0][1] == pytest.approx([100 / 9, 200 / 9, 400 / 9, 0])
    assert panel_ratios[1][1] == pytest.approx([50 / 9] * 4)
    assert panel_ratio == pytest.approx(400 / 9)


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
          drawHists(ctx, full, meta, ["#ff0000"], () => 1, [0], { stat: "count", multiple: "layer" });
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
    """The counts' axis of layered bars runs from 0 to the largest bar of the height times 1.05, the meta's, and to 1 without bars."""
    found = js_page.evaluate(
        """async () => {
          const { countRange } = await import("/static/js/countaxis.js");
          const meta = { hist_kind: "hist", hist_max: { count: 40, ratio: 60, ratio_panel: 20 }, panels: [] };
          const empty = { hist_kind: "hist", hist_max: { count: 0, ratio: 0, ratio_panel: 0 }, panels: [] };
          const layer = (stat) => ({ stat, multiple: "layer" });
          return [
            countRange(meta, layer("count")), countRange(meta, layer("ratio")),
            countRange(meta, layer("ratio_panel")), countRange(empty, layer("ratio")),
          ];
        }"""
    )
    assert found[0] == pytest.approx([0, 42])
    assert found[1] == pytest.approx([0, 63])
    assert found[2] == pytest.approx([0, 21])
    assert found[3] == [0, 1]


# Two levels of a panel along x: level 1 drawn over level 0.
HOVERED = {"axis": "x", "edges": EDGES, "counts": [[0, [10, 20, 40, 0]], [1, [5, 30, 5, 5]]]}


def hist_at(page: Page, hist: dict, points: list, stat: str = "count", hidden: Sequence[int] = ()) -> list:
    """Return `histAt` of a figure of X alone at each `[x, y]` of `points`, levels 0 then 1 drawn."""
    return page.evaluate(
        """async ({ hist, points, stat, hidden }) => {
          const { histAt } = await import("/static/js/hist.js");
          const meta = { hist_only: true, panels: [{ hist }] };
          const opacity = (level) => (hidden.includes(level) ? 0 : 1);
          const xa = { _offset: 0, l2p: (v) => v };
          const histogram = { stat, multiple: "layer" };
          return points.map(([x, y]) => histAt(meta, 0, x, y, histogram, [0, 1], opacity, xa));
        }""",
        {"hist": hist, "points": points, "stat": stat, "hidden": list(hidden)},
    )


def test_the_hover_finds_the_frontmost_bar_that_holds_the_cursor(js_page: Page) -> None:
    """Of the bars of the bin under the cursor that reach its height, the last drawn answers, with its rows and their percentage; none above them."""
    points = [[30, 25], [30, 10], [50, 30], [50, 41], [80, 1], [90, 1]]
    front, front_low, under, above, last_edge, outside = hist_at(js_page, HOVERED, points)
    assert front == {"level": 1, "bin": 1, "count": 30, "ratio": pytest.approx(30 / 45 * 100), "ratioPanel": pytest.approx(30 / 115 * 100)}
    assert front_low["level"] == 1
    assert under == {"level": 0, "bin": 2, "count": 40, "ratio": pytest.approx(40 / 70 * 100), "ratioPanel": pytest.approx(40 / 115 * 100)}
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
    assert hidden == {"level": 0, "bin": 1, "count": 20, "ratio": pytest.approx(20 / 70 * 100), "ratioPanel": pytest.approx(20 / 115 * 100)}


def test_the_hover_of_a_categorical_x_finds_the_band_of_a_level(js_page: Page) -> None:
    """A categorical x's bins are its levels' bands, i ± 0.4."""
    hist = {"axis": "x", "levels": 2, "counts": [[0, [3, 7]]]}
    inside, gap = hist_at(js_page, hist, [[1.3, 5], [0.5, 1]])
    assert inside == {"level": 0, "bin": 1, "count": 7, "ratio": pytest.approx(70), "ratioPanel": pytest.approx(70)}
    assert gap is None


# Paints the layers (layers.js) of a figure of X alone of one panel and one
# level on a canvas of 100 × 100 CSS px: the panel spans x and y 10..90, a
# position p at x 10 + p, and the counts' axis 0..80 at y 90 − p. `selection`
# is that of `ImageLayers` without its meta, which is the result's. Returns
# the opacity of the pixels asked for.
PAINT = """async ({ hist, selection, stat, multiple, kind, samples }) => {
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
    hist_kind: kind,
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
    histogram: () => ({ stat, multiple, front: "points" }),
    smoothBand: () => "none",
    barLabels: () => false,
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


def paint(
    page: Page,
    samples: list,
    selection: dict | None = None,
    stat: str = "count",
    multiple: str = "layer",
    kind: str = "hist",
) -> list[float]:
    """Return the opacity at `samples` after painting the layers of `WHOLE` with `selection`, its bars put together as `multiple` or its ECDF drawn (`kind`)."""
    args = {"hist": WHOLE, "selection": selection, "stat": stat, "multiple": multiple, "kind": kind}
    return page.evaluate(PAINT, {**args, "samples": samples})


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
    hidden: Sequence[int] = (),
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
    assert both == {"level": 1, "bin": 1, "count": 30, "ratio": pytest.approx(30 / 45 * 100), "ratioPanel": pytest.approx(30 / 115 * 100)}
    assert front_only["level"] == 1
    assert above is None
    # Bin 2: level 1's 5 rows reach y 86.7 only, level 0's 40 rows y 63.3.
    assert other == {"level": 0, "bin": 2, "count": 40, "ratio": pytest.approx(40 / 70 * 100), "ratioPanel": pytest.approx(40 / 115 * 100)}
    assert outside is None
    assert left is None


def test_the_bar_in_front_follows_the_height_and_skips_the_hidden_levels(js_page: Page) -> None:
    """In ratios level 1's 66.7 % of bin 1 is the longest bar and reaches y 63.3; a level of opacity 0 has no bar."""
    ratio, count, hidden = bar_at(js_page, HOVERED, [[40, 68]], stat="ratio") + bar_at(
        js_page, HOVERED, [[40, 68], [40, 85]], hidden=[1]
    )
    assert ratio["level"] == 1
    assert count is None
    assert hidden == {"level": 0, "bin": 1, "count": 20, "ratio": pytest.approx(20 / 70 * 100), "ratioPanel": pytest.approx(20 / 115 * 100)}


def test_the_bar_in_front_along_y_and_of_a_categorical_x(js_page: Page) -> None:
    """Along y the bars rise from the left edge in the bins' rows; a categorical x's bins are its levels' bands, i ± 0.4."""
    along_y = {"axis": "y", "edges": EDGES, "counts": [[0, [10, 20, 40, 0]]]}
    # Bin 1 spans y 70..50 and reaches x 23.3; bin 2 spans y 50..30 and reaches x 36.7.
    inside, beyond, longest = bar_at(js_page, along_y, [[15, 60], [30, 60], [30, 40]])
    assert inside == {"level": 0, "bin": 1, "count": 20, "ratio": pytest.approx(20 / 70 * 100), "ratioPanel": pytest.approx(20 / 70 * 100)}
    assert beyond is None
    assert longest["bin"] == 2
    # Level 0's band spans x 14..46 (3 rows, to y 78.6), level 1's x 54..86 (7 rows, to y 63.3).
    categorical = {"axis": "x", "levels": 2, "counts": [[0, [3, 7]]]}
    second, gap, first = bar_at(js_page, categorical, [[70, 70], [50, 88], [30, 88]], categorical=True)
    assert second == {"level": 0, "bin": 1, "count": 7, "ratio": pytest.approx(70), "ratioPanel": pytest.approx(70)}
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
    assert on_x == {"level": 0, "bin": 1, "count": 10, "ratio": pytest.approx(100), "ratioPanel": pytest.approx(100)}
    assert on_y == {"level": 0, "bin": 1, "count": 10, "ratio": pytest.approx(100), "ratioPanel": pytest.approx(100)}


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
    barLabels: () => false,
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


# A fixed meta of two panels, three levels and five bins (Issue #476): the
# bins span positions 0..80 at 16 a bin. Level 2 has no rows in panel 0;
# bin 4 has no rows at all.
FIVE = [0, 16, 32, 48, 64, 80]
PANEL_0 = {"axis": "x", "edges": FIVE, "counts": [[0, [4, 0, 2, 2, 0]], [1, [2, 2, 0, 4, 0]]]}
PANEL_1 = {
    "axis": "x",
    "edges": FIVE,
    "counts": [[0, [1, 1, 0, 0, 0]], [1, [0, 3, 3, 0, 0]], [2, [4, 0, 4, 4, 0]]],
}
LEVELS = [0, 1, 2]


def bars(page: Page, hist: dict, stat: str, multiple: str) -> list:
    """Return `histBars` of `hist`, levels 0, 1 and 2 drawn in that order."""
    return page.evaluate(
        """async ([hist, stat, multiple, order]) => {
          const { histBars } = await import("/static/js/hist.js");
          return histBars(hist, stat, multiple, order);
        }""",
        [hist, stat, multiple, LEVELS],
    )


def test_ratio_panel_is_of_every_level_of_the_panel(js_page: Page) -> None:
    """`ratio_panel` divides each bin's rows by the rows of every level of its panel: 16 in panel 0, 20 in panel 1; a selection's by its result's (`totals`)."""
    found = js_page.evaluate(
        """async ([p0, p1]) => {
          const { histValues } = await import("/static/js/hist.js");
          const selected = { ...p0, counts: [[0, [2, 0, 0, 0, 0]]], totals: [[0, 8], [1, 8]] };
          return [histValues(p0, "ratio_panel"), histValues(p1, "ratio_panel"), histValues(selected, "ratio_panel")];
        }""",
        [PANEL_0, PANEL_1],
    )
    panel_0, panel_1, selected = found
    assert panel_0 == [[0, [25, 0, 12.5, 12.5, 0]], [1, [12.5, 12.5, 0, 25, 0]]]
    assert panel_1 == [[0, [5, 5, 0, 0, 0]], [1, [0, 15, 15, 0, 0]], [2, [20, 0, 20, 20, 0]]]
    assert selected == [[0, [12.5, 0, 0, 0, 0]]]


def test_stacked_bars_lie_on_the_earlier_levels(js_page: Page) -> None:
    """`stack` puts each level's bar of a bin on the earlier levels' bars, in the legend's order, over the whole width."""
    panel_0, panel_1 = (bars(js_page, hist, "count", "stack") for hist in (PANEL_0, PANEL_1))
    assert panel_0 == [
        {"level": 0, "spans": [[0, 4], None, [0, 2], [0, 2], None], "part": [0, 1]},
        {"level": 1, "spans": [[4, 6], [0, 2], None, [2, 6], None], "part": [0, 1]},
    ]
    assert [b["spans"] for b in panel_1] == [
        [[0, 1], [0, 1], None, None, None],
        [None, [1, 4], [0, 3], None, None],
        [[1, 5], None, [3, 7], [0, 4], None],
    ]
    ratios = bars(js_page, PANEL_0, "ratio_panel", "stack")
    assert ratios[1]["spans"][0] == pytest.approx([25, 37.5])


def test_dodged_bars_split_the_bin_between_every_level(js_page: Page) -> None:
    """`dodge` gives each of the figure's three levels a third of the bin, left to right; panel 0 keeps level 2's third empty."""
    panel_0 = bars(js_page, PANEL_0, "count", "dodge")
    assert [b["part"] for b in panel_0] == [pytest.approx([0, 1 / 3]), pytest.approx([1 / 3, 2 / 3])]
    assert panel_0[0]["spans"] == [[0, 4], None, [0, 2], [0, 2], None]
    assert panel_0[1]["spans"] == [[0, 2], [0, 2], None, [0, 4], None]
    assert bars(js_page, PANEL_1, "count", "dodge")[2]["part"] == pytest.approx([2 / 3, 1])


def test_filled_bars_share_each_bin_to_100(js_page: Page) -> None:
    """`fill` stacks each level's share of the bin's rows, whatever the height: the shares of a bin sum to 100, a bin without rows has none."""
    for hist in (PANEL_0, PANEL_1):
        found = bars(js_page, hist, "count", "fill")
        assert found == bars(js_page, hist, "ratio", "fill")
        for i in range(4):
            spans = [b["spans"][i] for b in found if b["spans"][i]]
            assert spans[0][0] == 0
            assert spans[-1][1] == pytest.approx(100)
        assert all(b["spans"][4] is None for b in found)
    panel_0 = bars(js_page, PANEL_0, "count", "fill")
    assert panel_0[0]["spans"][0] == pytest.approx([0, 400 / 6])
    assert panel_0[1]["spans"][0] == pytest.approx([400 / 6, 100])
    assert panel_0[1]["spans"][1] == pytest.approx([0, 100])


# Draws the meta of `PANEL_0` and `PANEL_1` as a figure of X alone on a
# canvas of 200 × 100 CSS px at ratio 2: panel 0 spans x 10..90 and panel 1 x
# 110..190, a position p at x offset + p, both y 10..90, the counts' axis
# at `scale` px a unit up from y 90. Levels 0, 1, 2 are red, green and blue.
# Returns the pixels asked for as [r, g, b, a].
DRAW_ALONE = """async ({ histogram, kind, scale, inactive, samples, hists }) => {
  const { drawHists } = await import("/static/js/hist.js");
  const { drawEcdfs } = await import("/static/js/ecdf.js");
  const dpr = 2;
  const canvas = document.createElement("canvas");
  canvas.width = 200 * dpr;
  canvas.height = 100 * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const xaxis = (offset) => ({ _offset: offset, _length: 80, l2p: (v) => v });
  const yaxis = { _offset: 10, _length: 80, l2p: (v) => 80 - v * scale };
  const full = { xaxis: xaxis(10), xaxis2: xaxis(110), yaxis, yaxis2: yaxis };
  const meta = {
    hist_only: true,
    hist_kind: kind,
    panels: [
      { xaxis: "x", yaxis: "y", hist: hists[0] },
      { xaxis: "x2", yaxis: "y2", hist: hists[1] },
    ],
  };
  const colors = ["#ff0000", "#00ff00", "#0000ff"];
  const alpha = (level) => (inactive.includes(level) ? 0.15 : 1);
  drawHists(ctx, full, meta, colors, alpha, [0, 1, 2], histogram);
  drawEcdfs(ctx, full, meta, colors, alpha, [0, 1, 2], histogram.stat);
  const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);
  return samples.map(([x, y]) => {
    const i = (Math.floor(y * dpr) * canvas.width + Math.floor(x * dpr)) * 4;
    return Array.from(data.slice(i, i + 4));
  });
}"""
GREEN = (0, 255, 0)


def draw_alone(
    page: Page,
    samples: list,
    histogram: dict,
    kind: str = "hist",
    scale: float = 10,
    inactive: Sequence[int] = (),
) -> list:
    """Return the pixels at `samples` after drawing `PANEL_0` and `PANEL_1` as a figure of X alone."""
    args = {"histogram": histogram, "kind": kind, "scale": scale, "inactive": list(inactive)}
    return page.evaluate(DRAW_ALONE, {**args, "samples": samples, "hists": [PANEL_0, PANEL_1]})


def test_stacked_bars_are_drawn_on_each_other_at_0_8(js_page: Page) -> None:
    """Bin 0 of panel 0 (x 10..26): level 0's 4 rows up to y 50, level 1's 2 rows on them up to y 30, both at 0.8; an inactive level keeps its place."""
    samples = [[18.25, 70.25], [18.25, 40.25], [18.25, 25.25]]
    histogram = {"stat": "count", "multiple": "stack"}
    low, high, above = draw_alone(js_page, samples, histogram)
    assert_pixels([low, high], [[*RED, 204], [*GREEN, 204]])
    assert above == CLEAR
    faded, kept, _ = draw_alone(js_page, samples, histogram, inactive=[0])
    assert alpha(faded) == pytest.approx(0.8 * 0.15, abs=0.01)
    assert_pixels([kept], [[*GREEN, 204]])


def test_dodged_bars_are_drawn_side_by_side(js_page: Page) -> None:
    """Bin 0 of panel 0 split in thirds of 5.3 px: level 0's 4 rows (x 10..15.3), level 1's 2 rows (15.3..20.7), and level 2's third left empty."""
    samples = [[12.25, 80.25], [18.25, 80.25], [24.25, 80.25], [12.25, 55.25], [18.25, 55.25]]
    first, second, third, first_high, second_high = draw_alone(
        js_page, samples, {"stat": "count", "multiple": "dodge"}
    )
    assert_pixels([first, second, first_high], [[*RED, 204], [*GREEN, 204], [*RED, 204]])
    assert third == second_high == CLEAR


def test_filled_bars_are_drawn_to_100(js_page: Page) -> None:
    """On an axis of 0.8 px a percent, bin 0 of panel 0 fills level 0's 66.7 % up to y 36.7 and level 1's to the top; bin 4, without rows, has none."""
    samples = [[18.25, 60.25], [18.25, 20.25], [82.25, 80.25]]
    low, high, empty = draw_alone(js_page, samples, {"stat": "count", "multiple": "fill"}, scale=0.8)
    assert_pixels([low, high], [[*RED, 204], [*GREEN, 204]])
    assert empty == CLEAR


def hist_at_five(page: Page, points: list, multiple: str, hidden: Sequence[int] = ()) -> list:
    """Return `histAt` of panel 0 of `PANEL_0` in counts at each `[x, y]` of `points`, its bars put together as `multiple`, levels 0, 1, 2 drawn; the x axis puts position p at CSS px 10 + p."""
    return page.evaluate(
        """async ({ hist, points, multiple, hidden, order }) => {
          const { histAt } = await import("/static/js/hist.js");
          const meta = { hist_only: true, hist_kind: "hist", panels: [{ hist }] };
          const xa = { _offset: 10, l2p: (v) => v };
          const opacity = (level) => (hidden.includes(level) ? 0 : 1);
          const histogram = { stat: "count", multiple };
          return points.map(([x, y]) => histAt(meta, 0, x, y, histogram, order, opacity, xa));
        }""",
        {"hist": PANEL_0, "points": points, "multiple": multiple, "hidden": list(hidden), "order": LEVELS},
    )


def test_the_hover_finds_the_stacked_or_dodged_bar(js_page: Page) -> None:
    """Over stacked bars the hover finds the level of the span under the cursor; over dodged ones that of the third of the bin; a hidden level hides its bar and moves none."""
    low, high, above = hist_at_five(js_page, [[8, 3], [8, 5], [8, 6.5]], "stack")
    assert (low["level"], high["level"], above) == (0, 1, None)
    assert high == {"level": 1, "bin": 0, "count": 2, "ratio": 25, "ratioPanel": 12.5}
    assert hist_at_five(js_page, [[8, 5]], "stack", hidden=[1]) == [None]
    first, second, too_high, third = hist_at_five(js_page, [[2, 3], [8, 1], [8, 3], [14, 1]], "dodge")
    assert (first["level"], second["level"], too_high, third) == (0, 1, None, None)


def test_the_hover_of_filled_bars_shows_the_share_of_the_bin(js_page: Page) -> None:
    """Over filled bars the y is a percentage of the bin; the bar also tells its share of the bin's rows (4 of 6)."""
    low, high, empty = hist_at_five(js_page, [[8, 50], [8, 80], [72, 10]], "fill")
    assert low == {
        "level": 0,
        "bin": 0,
        "count": 4,
        "ratio": 50,
        "ratioPanel": 25,
        "share": pytest.approx(400 / 6),
    }
    assert high["level"] == 1
    assert high["share"] == pytest.approx(200 / 6)
    assert empty is None


# The selected bars over the whole bars at 0.8 × 0.25.
STACK_DIMMED = 0.8 * 0.25
STACK_OVER = 1 - (1 - STACK_DIMMED) * (1 - 0.8)


def test_a_selection_of_stacked_bars_lies_over_the_faded_ones(js_page: Page) -> None:
    """Stacked bars fade to 0.8 × 0.25 under a selection, and the selected rows' bars lie over them at 0.8, in the same bins on the same axis."""
    samples = [[20, 85], [40, 85], [40, 75]]
    found = paint(js_page, samples, {"hists": [CHOSEN]}, multiple="stack")
    assert found == pytest.approx([STACK_DIMMED, STACK_OVER, STACK_DIMMED], abs=0.01)


def test_a_selection_of_filled_bars_fills_its_share_of_the_whole_bin(js_page: Page) -> None:
    """Filled to 100 %, the selected rows of bin 1 (10 of its 20 rows) fill half of it (up to y 40), over the whole bar faded to 0.8 × 0.25; bin 0, with none selected, stays faded."""
    samples = [[40, 85], [40, 45], [40, 35], [20, 85]]
    found = paint(js_page, samples, {"hists": [CHOSEN]}, multiple="fill")
    assert found == pytest.approx([STACK_OVER, STACK_OVER, STACK_DIMMED, STACK_DIMMED], abs=0.01)


def test_until_the_layer_comes_the_box_shows_the_stacked_bars_in_it(js_page: Page) -> None:
    """Before the selected rows' layer comes, the whole stacked bars are drawn at 0.8 in the box (x 30..70) over the faded ones."""
    box = {"panel": 0, "x_range": [30, 70], "y_range": [0, 80]}
    found = paint(js_page, [[20, 85], [40, 85]], {"box": box}, multiple="stack")
    assert found == pytest.approx([STACK_DIMMED, STACK_OVER], abs=0.01)
