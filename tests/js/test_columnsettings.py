"""JS: columnsettings.js takes the settings a zone keeps for its column and sets them again."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def _call(page: Page, body: str) -> object:
    """Return what `body` returns, given `o` (a new `PlotOptions`), `s` (columnsettings.js) and `c` (colorscale.js).

    The colors picked are the module's: each test starts with none, for a
    result of no color column.
    """
    return page.evaluate(
        f"""async () => {{
          const {{ PlotOptions }} = await import("/static/js/plotoptions.js");
          const s = await import("/static/js/columnsettings.js");
          const c = await import("/static/js/colorscale.js");
          const o = new PlotOptions();
          c.keepPicked(null);
          s.loadWaiting(o, null);
          const levels = (column) => ({{ color: {{ column, kind: "levels", shapes: 1 }}, series: ["a", "b"], colors: ["#111111", "#222222"] }});
          {body}
        }}"""
    )


def test_the_axes_and_the_facets_keep_no_settings(js_page: Page) -> None:
    """X, Y, Facet column and Facet row keep nothing for their column."""
    result = _call(js_page, 'return ["x", "y", "row", "col"].map((role) => s.columnSettings(o, role, "a"));')
    assert result == [None, None, None, None]


def test_color_keeps_its_intervals_and_the_colors_picked(js_page: Page) -> None:
    """Color keeps the intervals and the colors picked for its column's levels; another column's colors are not its."""
    result = _call(
        js_page,
        """o.colorBins = { n: 5, by: "quantile" };
        c.keepPicked("a");
        c.pickColor("a", "#ff0000");
        const kept = s.columnSettings(o, "color", "a");
        return [kept.colorBins, [...kept.colors], s.columnSettings(o, "color", "b").colors];""",
    )
    assert result == [{"n": 5, "by": "quantile"}, [["a", "#ff0000"]], None]


def test_colors_put_back_show_for_their_column_until_another_is_placed(js_page: Page) -> None:
    """Colors put back color a result of their column, before and after it is drawn; the intervals come back; another column placed starts from the defaults."""
    result = _call(
        js_page,
        """s.setColumnSettings(o, "color", "a", { colorBins: { n: 5, by: "quantile" }, colors: new Map([["b", "#00ff00"]]) });
        const waiting = [o.colorBins, c.levelColors(levels("a")), c.levelColors(levels("z"))];
        c.keepPicked("a");
        const drawn = c.levelColors(levels("a"));
        s.setColumnSettings(o, "color", "z", null);
        c.keepPicked("z");
        return [...waiting, drawn, o.colorBins, c.levelColors(levels("z"))];""",
    )
    assert result == [
        {"n": 5, "by": "quantile"},
        ["#111111", "#00ff00"],
        ["#111111", "#222222"],
        ["#111111", "#00ff00"],
        None,
        ["#111111", "#222222"],
    ]


def test_dropping_what_waits_keeps_the_colors_of_the_column_drawn(js_page: Page) -> None:
    """A rollback drops the colors waiting for another column's result; the drawn column keeps its own."""
    result = _call(
        js_page,
        """c.keepPicked("d");
        c.pickColor("a", "#0000ff");
        s.setColumnSettings(o, "color", "a", { colorBins: null, colors: new Map([["a", "#ff0000"]]) });
        s.loadWaiting(o, null);
        return [c.levelColors(levels("d")), c.levelColors(levels("a"))];""",
    )
    assert result == [["#0000ff", "#222222"], ["#111111", "#222222"]]


def test_what_waits_comes_back_as_saved(js_page: Page) -> None:
    """The colors and the shapes waiting when saved (a graph without a figure committed) come back after a later edit drops them."""
    result = _call(
        js_page,
        """c.keepPicked("d");
        s.setColumnSettings(o, "color", "a", { colorBins: null, colors: new Map([["b", "#00ff00"]]) });
        s.setColumnSettings(o, "symbol", "t", { shapes: { p: "x" } });
        const saved = s.savedWaiting(o);
        s.setColumnSettings(o, "color", "z", null);
        s.setColumnSettings(o, "symbol", "u", null);
        const dropped = [c.levelColors(levels("a")), o.request({ symbol: "t" }).level_shapes];
        s.loadWaiting(o, saved);
        return [...dropped, c.levelColors(levels("a")), o.request({ symbol: "t" }).level_shapes];""",
    )
    assert result == [
        ["#111111", "#222222"],
        None,
        ["#111111", "#00ff00"],
        {"p": "x"},
    ]


def test_symbol_and_wrap_keep_and_set_their_settings(js_page: Page) -> None:
    """Symbol keeps the shapes picked for its column; Wrap the number to a row and the result's; set again, they come back."""
    result = _call(
        js_page,
        """o.setLevelShape("s", "a", "square");
        o.wrapCols = 3;
        o.wrapAuto = 4;
        const kept = [s.columnSettings(o, "symbol", "s"), s.columnSettings(o, "wrap", "w")];
        s.setColumnSettings(o, "wrap", "v", null);
        const reset = [o.wrapCols, o.wrapAuto];
        s.setColumnSettings(o, "wrap", "w", kept[1]);
        s.setColumnSettings(o, "symbol", "s", kept[0]);
        return [...kept, reset, [o.wrapCols, o.wrapAuto], o.request({ symbol: "s" }).level_shapes];""",
    )
    assert result == [
        {"shapes": {"a": "square"}},
        {"wrapCols": 3, "wrapAuto": 4},
        [None, None],
        [3, 4],
        {"a": "square"},
    ]
