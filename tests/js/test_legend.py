"""JS: legend.js starts every level active again for other series and keeps their state for the same ones, and warns of fewer intervals than asked for."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def test_other_series_start_active_and_the_same_keep_their_state(js_page: Page) -> None:
    """`Legend.set` with other color levels empties the inactive levels and series; the same levels keep them."""
    result = js_page.evaluate(
        """async () => {
          const { Legend } = await import("/static/js/legend.js");
          const element = document.createElement("div");
          document.body.append(element);
          const meta = (series) => ({
            series,
            symbol: null,
            colors: series.map(() => "#123456"),
            color: { column: "g", kind: "levels", shapes: 1 },
            images: series.map(() => ({})),
            line_images: [],
            panels: [],
            grid: { n_series: series.length },
          });
          const legend = new Legend(element, () => {}, () => {}, () => {});
          legend.set(meta(["a", "b", "c"]));
          legend.toggle("color", 1);
          const off = () => ({ levels: [...legend.off.color], series: [...legend.inactive] });
          const before = off();
          legend.set(meta(["a", "b", "c"]));
          const same = off();
          legend.set(meta(["b", "c"]));
          const other = off();
          element.remove();
          return { before, same, other };
        }"""
    )
    assert result["before"] == {"levels": [1], "series": [1]}
    assert result["same"] == result["before"]
    assert result["other"] == {"levels": [], "series": []}


def test_point_order_puts_the_missing_level_behind_the_series_of_the_same_activity(js_page: Page) -> None:
    """`Legend.pointOrder` and `Legend.lineOrder` list, from the top down, the active non-missing, active missing, inactive non-missing and inactive missing series; a line is inactive by its color level alone."""
    result = js_page.evaluate(
        """async () => {
          const { Legend } = await import("/static/js/legend.js");
          const { MISSING } = await import("/static/js/names.js");
          const element = document.createElement("div");
          document.body.append(element);
          const meta = (series, kind, shapes = 1) => ({
            series,
            symbol: shapes > 1 ? { column: "s", levels: [...Array(shapes).keys()].map(String), kernels: Array(shapes).fill([[1]]) } : null,
            colors: series.map(() => "#123456"),
            color: { column: "g", kind, shapes, range: [0, 1], bins: { n: 2, by: "rows" }, scale: { breaks: [0, 1, 2], values: false } },
            images: Array(series.length * shapes).fill({}),
            line_images: [],
            panels: [],
            grid: { n_series: series.length * shapes },
          });
          const legend = new Legend(element, () => {}, () => {}, () => {});
          const run = (m, off = [], offShapes = []) => {
            legend.clear();
            legend.set(m);
            for (const i of off) legend.toggle("color", i);
            for (const i of offShapes) legend.toggle("shape", i);
            const n = m.grid.n_series;
            // The lines lie at each color level's first series.
            const lines = legend.lineOrder(n).filter((s) => s % m.color.shapes === 0);
            return { points: legend.pointOrder(n), lines, order: legend.order(n) };
          };
          const out = {
            levels: run(meta(["a", MISSING, "b"], "levels")),
            gradient: run(meta(["", MISSING], "gradient")),
            bothOff: run(meta(["", MISSING], "gradient"), [0, 1]),
            valueOff: run(meta(["", MISSING], "gradient"), [0]),
            bins: run(meta(["[0, 1)", "[1, 2]", MISSING], "bins"), [1]),
            symbol: run(meta(["a", MISSING], "levels", 2)),
            symbolOff: run(meta(["a", MISSING], "levels", 2), [0], [0]),
            text: run(meta(["a", "(null)"], "levels")),
            none: run(meta(["a", "b", "c"], "levels"), [2]),
          };
          element.remove();
          return out;
        }"""
    )
    assert result["levels"]["points"] == [2, 0, 1]
    assert result["gradient"]["points"] == [0, 1]
    assert result["bothOff"]["points"] == [0, 1]
    # Only the non-missing series is inactive: the active missing one is on top.
    assert result["valueOff"]["points"] == [1, 0]
    assert result["bins"]["points"] == [0, 2, 1]
    # Series s is of color level s // 2: the missing level's series 2 and 3 sit behind.
    assert result["symbol"]["points"] == [1, 0, 3, 2]
    assert result["symbol"]["lines"] == [0, 2]
    # The first symbol level and "a" inactive: of the points, only the
    # missing level's of the second symbol level is active. The lines are
    # inactive by their color level alone: the missing level's is on top.
    assert result["symbolOff"]["points"] == [3, 1, 0, 2]
    assert result["symbolOff"]["lines"] == [2, 0]
    assert result["levels"]["lines"] == result["levels"]["points"]
    assert result["valueOff"]["lines"] == [1, 0]
    # A real "(null)" string is an ordinary level.
    assert result["text"]["points"] == result["text"]["order"] == [1, 0]
    assert result["none"]["points"] == result["none"]["order"] == [1, 0, 2]


def test_the_marks_of_the_levels_without_rows_are_the_overviews_or_found_for_another_filter(js_page: Page) -> None:
    """`emptyLevels` takes the levels the overview of the filter draws nothing of, whatever a view of its levels draws, or else the levels the server found; an item marked has its name alone and the reason in its tooltip."""
    result = js_page.evaluate(
        """async () => {
          const { emptyLevels, Legend } = await import("/static/js/legend.js");
          const meta = (images, found = null) => ({
            series: ["a", "b", "c"],
            symbol: { column: "s", levels: ["p", "q"], kernels: [[[1]], [[1]]] },
            colors: Array(3).fill("#123456"),
            color: { column: "g", kind: "levels", shapes: 2 },
            images,
            line_images: [],
            panels: [],
            grid: { n_series: 6 },
            empty_levels: found,
          });
          // The overview draws a with p and b with p: c and q have no rows.
          const overview = meta([{}, null, {}, null, null, null]);
          // A view draws a with p alone.
          const view = meta([{}, null, null, null, null, null]);
          const sets = (empty) => ({ color: [...empty.color], shape: [...empty.shape] });
          const element = document.createElement("div");
          document.body.append(element);
          const legend = new Legend(element, () => {}, () => {}, () => {});
          legend.set(view, emptyLevels(view, overview));
          const items = [...element.querySelectorAll(".legend-item")].map((item) => ({
            empty: item.classList.contains("empty"),
            text: item.textContent,
            title: item.title,
          }));
          element.remove();
          return {
            overview: sets(emptyLevels(overview, overview)),
            view: sets(emptyLevels(view, overview)),
            other: sets(emptyLevels(meta(view.images, { color: [1], symbol: [0] }), null)),
            none: sets(emptyLevels(view, null)),
            // Intervals of another scale (kept by the lock): the same indexes are other levels.
            rescaled: sets(emptyLevels({ ...view, color: { ...view.color, scale: { breaks: [0, 1] } } }, overview)),
            items,
          };
        }"""
    )
    assert result["overview"] == {"color": [2], "shape": [1]}
    assert result["view"] == result["overview"]
    assert result["other"] == {"color": [1], "shape": [0]}
    assert result["none"] == {"color": [], "shape": []}
    assert result["rescaled"] == {"color": [], "shape": []}
    assert [i["empty"] for i in result["items"]] == [False, False, True, False, True]
    assert [i["text"] for i in result["items"]] == ["a", "b", "c", "p", "q"]
    assert result["items"][2]["title"] == "c\nNo rows to draw in the whole range"


def test_fewer_intervals_than_asked_for_have_a_warning_text(js_page: Page) -> None:
    """`fewerIntervals` tells k of n and why for 1 <= k < n intervals, and is null for n intervals, no interval, a gradient and levels (Issue #720)."""
    result = js_page.evaluate(
        """async () => {
          const { fewerIntervals } = await import("/static/js/legend.js");
          const bins = (breaks, n, by = "rows") => ({ kind: "bins", bins: { n, by }, scale: { breaks, values: false } });
          return {
            tied: fewerIntervals(bins([0, 1, 12], 5)),
            equal: fewerIntervals(bins([3, 3], 4, "values")),
            tiedOne: fewerIntervals(bins([3, 3], 5)),
            all: fewerIntervals(bins([0, 1, 2, 3, 4, 5], 5)),
            none: fewerIntervals(bins([], 5)),
            gradient: fewerIntervals({ kind: "gradient", bins: null, scale: { range: [0, 1] } }),
            levels: fewerIntervals({ kind: "levels", bins: null, scale: null }),
          };
        }"""
    )
    assert result["tied"] == "Only 2 of 5 intervals: tied values"
    assert result["equal"] == "Only 1 of 4 intervals: all values are equal"
    assert result["tiedOne"] == "Only 1 of 5 intervals: tied values"
    assert result["all"] is None
    assert result["none"] is None
    assert result["gradient"] is None
    assert result["levels"] is None


def test_the_color_title_shows_the_warning_mark_of_fewer_intervals(js_page: Page) -> None:
    """With fewer intervals, the color legend's title holds a mark whose tooltip and label tell k of n, the missing level not counted; the title keeps its tooltip, a right click on the mark opens the scale's menu, and the symbol's title and n intervals have no mark."""
    result = js_page.evaluate(
        """async () => {
          const { Legend } = await import("/static/js/legend.js");
          const { MISSING } = await import("/static/js/names.js");
          const meta = (series, breaks) => ({
            series,
            symbol: { column: "s", levels: ["p", "q"], kernels: [[[1]], [[1]]] },
            colors: series.map(() => "#123456"),
            color: { column: "c", kind: "bins", shapes: 2, bins: { n: 5, by: "rows" }, scale: { breaks, values: false } },
            images: Array(series.length * 2).fill({}),
            line_images: [],
            panels: [],
            grid: { n_series: series.length * 2 },
          });
          const element = document.createElement("div");
          document.body.append(element);
          let menus = 0;
          const legend = new Legend(element, () => {}, () => { menus += 1; }, () => {});
          legend.set(meta(["[0, 1)", "[1, 12]", MISSING], [0, 1, 12]));
          const titles = [...element.querySelectorAll(".legend-title")];
          const marks = titles.map((title) => title.querySelectorAll(".legend-warning").length);
          const mark = titles[0].querySelector(".legend-warning");
          mark.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
          const fewer = {
            marks,
            tip: mark.title,
            label: mark.getAttribute("aria-label"),
            role: mark.getAttribute("role"),
            name: titles[0].querySelector(".legend-title-name").textContent,
            titleTip: titles[0].title,
            menus,
          };
          legend.set(meta(["[0, 1)", "[1, 2)", "[2, 3)", "[3, 4)", "[4, 5]", MISSING], [0, 1, 2, 3, 4, 5]));
          const all = element.querySelectorAll(".legend-warning").length;
          element.remove();
          return { fewer, all };
        }"""
    )
    fewer = result["fewer"]
    assert fewer["marks"] == [1, 0]
    assert fewer["tip"] == fewer["label"] == "Only 2 of 5 intervals: tied values"
    assert fewer["role"] == "img"
    assert fewer["name"] == "c"
    assert fewer["titleTip"] == "c\nRight-click to change the coloring"
    assert fewer["menus"] == 1
    assert result["all"] == 0
