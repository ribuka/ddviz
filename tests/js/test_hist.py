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
