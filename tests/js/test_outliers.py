"""JS: layers.js draws the outliers of box plots over points at the points' opacity, not faded with the rest (Issue #604)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Paints the layers (layers.js) of two panels of points under a box plot each
# on a canvas of 200 × 100 CSS px. Each panel's tile is 80 × 80 bins over x
# positions -0.5..1.5 (levels 0 and 1) and y positions 0..80, 1 bin a CSS px:
# panel 0 spans x 10..90, panel 1 x 110..190, both y 10..90, so bin (x, y)
# of panel 0 lies at canvas (10 + x, 89 - y). Every bin holds an opaque point
# of each series (`colors`, one per series). `outliers` gives per series the
# rects [x, y, width, height] of its mask of outliers in the images' space
# (panel 1's tile at x 80..160, row 0 the bottom bin), or null for none.
# `hist` puts bars in panel 0 at level 1, drawn in front with `front` "hist";
# `inactive` gives the legend's opacity of series 1. Returns the [r, g, b,
# a] of the pixels at the CSS px `samples`.
PAINT = """async ({ samples, outliers, colors = ["#0000ff"], front = "points", hist = false, selection = null, inactive = 1 }) => {
  const { paintLayers } = await import("/static/js/layers.js");
  const { Composites } = await import("/static/js/composite.js");
  const canvas = document.createElement("canvas");
  canvas.width = 200;
  canvas.height = 100;
  const ctx = canvas.getContext("2d");
  const xaxis = (offset) => ({ _offset: offset, _length: 80, l2p: (v) => (v + 0.5) * 40 });
  const yaxis = { _offset: 10, _length: 80, l2p: (v) => 80 - v };
  const full = { xaxis: xaxis(10), xaxis2: xaxis(110), yaxis, yaxis2: yaxis };
  const image = (fill) => {
    const made = new OffscreenCanvas(160, 80);
    fill(made.getContext("2d"));
    return made;
  };
  const bitmaps = colors.map((color) =>
    image((ic) => {
      ic.fillStyle = color;
      ic.fillRect(0, 0, 160, 80);
    }),
  );
  bitmaps.outliers = outliers.map((rects) => rects && image((ic) => rects.forEach((rect) => ic.fillRect(...rect))));
  const nSeries = colors.length;
  // Boxes at level 0, away from the samples (x position 0 ± 0.32 is canvas
  // x 17..43 of panel 0).
  const box = (s) => [0, s, 100, 20, 30, 40, 50, 60];
  const panel = (xa, ya) => ({ x: 0, y: 0, xaxis: xa, yaxis: ya, points: true, smooths: [], boxes: colors.map((_, s) => box(s)) });
  const bars = { axis: "x", edges: [-0.5, 0.5, 1.5], counts: [[0, [0, 5]]] };
  const meta = {
    hist_only: false,
    color: { kind: "levels", shapes: 1, column: "c" },
    series: colors.map((_, s) => `s${s}`),
    colors,
    marker_size: 5,
    grid: { n_series: nSeries, width: 80, height: 80 },
    ncol: 2,
    x_ranges: [[-0.5, 1.5]],
    y_ranges: [[0, 80]],
    y_log: [false],
    panels: [
      { ...panel("x", "y"), hist: hist ? bars : null },
      { ...panel("x2", "y2"), hist: null },
    ],
  };
  const all = (n) => [...Array(n).keys()];
  const legend = {
    opacity: (s) => (s === 1 ? inactive : 1),
    colorOpacity: () => 1,
    order: all,
    lineOrder: all,
    pointOrder: all,
    inactive: new Set(),
  };
  const state = {
    meta,
    bitmaps,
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
}"""

FADED = 0.3 * 255
FULL = 255
# A mask of series 0 over bins x 0..10, y 0..10 of panel 0 and of panel 1.
CORNERS = [[[0, 0, 10, 10], [80, 0, 10, 10]]]
# Bin (5, 5) and (5, 15) of panel 0, and (5, 5) of panel 1.
SAMPLES = [[15, 84], [15, 74], [115, 84]]


def paint(
    page: Page, samples: list, outliers: list, **kwargs: object
) -> list[list[int]]:
    """Return the pixels of `samples` after painting the layers with `PAINT`."""
    return page.evaluate(PAINT, {"samples": samples, "outliers": outliers, **kwargs})


def alphas(pixels: list[list[int]]) -> list[int]:
    """Return the alpha of each pixel."""
    return [pixel[3] for pixel in pixels]


def test_the_outliers_keep_the_points_opacity_and_the_rest_fades(js_page: Page) -> None:
    """Under box plots the pixels of the outliers' mask stay at full opacity, the other points fade to 0.3."""
    found = alphas(paint(js_page, SAMPLES, CORNERS))
    assert found == pytest.approx([FULL, FADED, FULL], abs=2)


def test_without_outliers_every_point_fades(js_page: Page) -> None:
    """A series without a mask of outliers fades all its points under the boxes."""
    found = alphas(paint(js_page, SAMPLES, [None]))
    assert found == pytest.approx([FADED, FADED, FADED], abs=2)


@pytest.mark.parametrize(
    ("selection", "inactive", "expected"),
    [({}, 1, 0.25), (None, 0.1, 0.1)],
    ids=["selection", "inactive"],
)
def test_the_outliers_take_the_opacity_of_their_points(
    js_page: Page, selection: dict | None, inactive: float, expected: float
) -> None:
    """Under a selection (0.25) or at the legend's inactive opacity (0.1), the outliers take the points' opacity, not that over their faded selves; the rest fades by 0.3 more."""
    outliers = [None, CORNERS[0]]
    found = paint(
        js_page,
        SAMPLES[:2],
        outliers,
        colors=["#ffffff00", "#0000ff"],
        selection=selection,
        inactive=inactive,
    )
    assert alphas(found) == pytest.approx([expected * 255, 0.3 * expected * 255], abs=2)


@pytest.mark.parametrize(("front", "expected"), [("points", FULL), ("hist", FADED)])
def test_the_outliers_under_bars_in_front_stay_faded(
    js_page: Page, front: str, expected: float
) -> None:
    """In a panel with bars, the outliers keep their opacity with the points in front, but with the bars in front they stay faded (0.3 once) with every point, as without the boxes; panel 1, without bars, keeps them either way."""
    found = alphas(
        paint(js_page, [SAMPLES[0], SAMPLES[2]], CORNERS, hist=True, front=front)
    )
    assert found == pytest.approx([expected, FULL], abs=2)


def test_a_series_faded_point_over_another_series_outlier_stays_over_it(
    js_page: Page,
) -> None:
    """The series keep the legend's order: series 0, drawn over series 1, lies faded in blue over series 1's red outlier at full opacity."""
    found = paint(
        js_page, SAMPLES[:1], [None, CORNERS[0]], colors=["#0000ff", "#ff0000"]
    )
    # Blue at 0.3 over opaque red.
    assert found[0] == pytest.approx([0.7 * 255, 0, 0.3 * 255, 255], abs=2)
