"""JS: the plotly bundle the page loads has every part of plotly the page uses."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# The page's figure (`ddviz.server.figure.build_figure`): an empty scatter
# trace for each panel, with the kinds of axes, notes, shapes and selections
# the page sets.
FIGURE = """{
  data: [
    { type: "scatter", mode: "markers", x: [], y: [], xaxis: "x", yaxis: "y", showlegend: false },
    { type: "scatter", mode: "markers", x: [], y: [], xaxis: "x2", yaxis: "y2", showlegend: false },
  ],
  layout: {
    width: 600,
    height: 400,
    dragmode: "select",
    xaxis: { type: "date", domain: [0, 0.45], range: ["2026-01-01", "2026-01-03"] },
    yaxis: { type: "log", range: [0, 2] },
    xaxis2: { type: "category", domain: [0.55, 1], anchor: "y2" },
    yaxis2: { anchor: "x2" },
    annotations: [{ text: "note", xref: "paper", yref: "paper", x: 0.5, y: 1, showarrow: false }],
    shapes: [
      { type: "rect", xref: "paper", yref: "paper", x0: 0, x1: 0.2, y0: 0, y1: 0.2 },
      { type: "line", xref: "paper", yref: "paper", x0: 0, x1: 1, y0: 0.5, y1: 0.5 },
    ],
    selections: [{ type: "rect", xref: "x", yref: "y", x0: "2026-01-01", x1: "2026-01-02", y0: 1, y1: 10 }],
  },
}"""


@pytest.fixture
def plotly_page(js_page: Page) -> Page:
    """`js_page` with the plotly bundle that `index.html` loads, read from the page's own `<script>` (loaded once a session)."""
    js_page.evaluate(
        """async () => {
          const html = await (await fetch("/static/index.html")).text();
          const page = new DOMParser().parseFromString(html, "text/html");
          const [src, ...others] = [...page.querySelectorAll("script[src^='/static/vendor/plotly']")]
            .map((script) => script.getAttribute("src"));
          if (!src || others.length) {
            throw new Error(`index.html does not load one plotly bundle: ${[src, ...others]}`);
          }
          if (document.querySelector(`script[src="${src}"]`)) return;
          await new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = src;
            script.onload = resolve;
            script.onerror = reject;
            document.head.append(script);
          });
        }"""
    )
    return js_page


def test_the_bundle_has_the_scatter_trace(plotly_page: Page) -> None:
    """The page's figure is a scatter trace, so the bundle must register it."""
    traces = plotly_page.evaluate("() => Object.keys(Plotly.PlotSchema.get().traces)")
    assert "scatter" in traces


def test_the_bundle_has_the_icons_of_the_plot_bar(plotly_page: Page) -> None:
    """The plot bar (`plotbar.js`) draws plotly's zoom, pan, select and save icons."""
    icons = plotly_page.evaluate("() => Object.keys(Plotly.Icons)")
    assert {"zoombox", "pan", "selectbox", "disk"} <= set(icons)


def test_the_bundle_draws_the_axes_shapes_and_selections_of_the_page(plotly_page: Page) -> None:
    """A figure with date, log and category axes, notes, shapes and selections draws with all of them kept."""
    drawn = plotly_page.evaluate(
        f"""async () => {{
          const figure = {FIGURE};
          const div = document.createElement("div");
          document.body.append(div);
          await Plotly.newPlot(div, figure.data, figure.layout);
          const full = div._fullLayout;
          const out = {{
            axes: [full.xaxis.type, full.yaxis.type, full.xaxis2.type],
            annotations: full.annotations.length,
            shapes: full.shapes.length,
            selections: full.selections.length,
          }};
          Plotly.purge(div);
          div.remove();
          return out;
        }}"""
    )
    assert drawn == {"axes": ["date", "log", "category"], "annotations": 1, "shapes": 2, "selections": 1}


def test_the_bundle_makes_an_svg_image_of_the_figure(plotly_page: Page) -> None:
    """The copy of the graph's image and the thumbnails of favorites (`plotimage.js`) take the axes as an SVG from `Plotly.toImage`."""
    image = plotly_page.evaluate(
        f"""async () => {{
          const figure = {FIGURE};
          const div = document.createElement("div");
          document.body.append(div);
          await Plotly.newPlot(div, figure.data, figure.layout);
          const url = await Plotly.toImage(div, {{ format: "svg", width: 600, height: 400 }});
          Plotly.purge(div);
          div.remove();
          return url;
        }}"""
    )
    assert image.startswith("data:image/svg+xml")
