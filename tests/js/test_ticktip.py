"""JS: ticktip.js finds the whole text of a cut tick label of a categorical axis."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Returns `wholeText` of each `[text, value]` of `cases` over `levels`.
WHOLE_TEXT = """async ({ cases, levels }) => {
  const { wholeText } = await import("/static/js/ticktip.js");
  return cases.map(([text, value]) => wholeText(text, value, levels));
}"""


def whole_texts(
    page: Page, cases: list[list[object]], levels: list[str]
) -> list[str | None]:
    """Return the whole text of each label of `cases` over `levels`, or None."""
    return page.evaluate(WHOLE_TEXT, {"cases": cases, "levels": levels})


def test_a_cut_label_has_its_whole_text_and_a_whole_label_none(js_page: Page) -> None:
    """A label cut to "…" gives its level's whole text; a label showing it whole gives none."""
    levels = ["abcdefghij", "a"]
    assert whole_texts(
        js_page, [["abcdef…", 0], ["a", 1], ["abcdefghij", 0]], levels
    ) == [
        "abcdefghij",
        None,
        None,
    ]


def test_an_empty_level_has_its_placeholder(js_page: Page) -> None:
    """An empty level cut gives its placeholder; shown whole, it gives none."""
    assert whole_texts(js_page, [["(empt…", 0], ["(empty string)", 0]], [""]) == [
        "(empty string)",
        None,
    ]


def test_markup_compares_escaped_and_comes_back_as_the_data(js_page: Page) -> None:
    """A level with "<" and "&" shown whole (escaped for plotly) gives none; cut, it gives the raw text."""
    level = "a<b&c>d" + "x" * 40
    assert whole_texts(
        js_page,
        [["a&lt;b&amp;c&gt;d" + "x" * 40, 0], ["a&lt;b&amp;c…", 0]],
        [level],
    ) == [None, level]


def test_a_thinned_tick_names_the_level_of_its_value(js_page: Page) -> None:
    """With every 3rd level ticked, the 3rd tick (level 6) gives level 6's whole text."""
    result = js_page.evaluate(
        """async (levels) => {
          const { bandTicks } = await import("/static/js/bandticks.js");
          const { wholeText } = await import("/static/js/ticktip.js");
          const ticks = bandTicks(levels, [-0.5, levels.length - 0.5], 180, true, 44);
          return { ticks, whole: wholeText(ticks.ticktext[2], ticks.tickvals[2], levels) };
        }""",
        [f"level_{i:02d}_" + "x" * 60 for i in range(30)],
    )
    assert result["ticks"]["tickvals"][:3] == [0, 3, 6]
    assert result["whole"] == "level_06_" + "x" * 60


def test_a_value_outside_the_levels_has_none(js_page: Page) -> None:
    """A tick value that is no level's (not an integer, or out of range) gives none."""
    assert whole_texts(
        js_page, [["a…", 2], ["a…", -1], ["a…", 0.5]], ["ab", "abc"]
    ) == [
        None,
        None,
        None,
    ]


def test_attaching_to_a_new_figure_hides_the_tooltip(js_page: Page) -> None:
    """A tooltip shown over the figure drawn before is hidden when attached to the new one (after `Plotly.newPlot`), and on its later draws."""
    result = js_page.evaluate(
        """async () => {
          const { TickTip } = await import("/static/js/ticktip.js");
          const stage = document.createElement("div");
          const gd = document.createElement("div");
          const handlers = {};
          gd.on = (event, handler) => { handlers[event] = handler; };
          document.body.append(stage, gd);
          const tickTip = new TickTip(stage, gd, { scroller: document.createElement("div") }, () => null);
          tickTip.tip.hidden = false;
          tickTip.attach();
          const attached = tickTip.tip.hidden;
          tickTip.tip.hidden = false;
          handlers.plotly_afterplot();
          const afterplot = tickTip.tip.hidden;
          tickTip.tip.hidden = false;
          handlers.plotly_relayout();
          return { attached, afterplot, relayout: tickTip.tip.hidden };
        }"""
    )
    assert result == {"attached": True, "afterplot": True, "relayout": True}


# Calls `TickTip.textAt` at `point` (client coordinates) over a fake grid of
# `count` panels in `ncol` columns, x and y categorical (levels "first level"
# and "second level", ticked "first…" and "second…"). Panel `p` sits in
# column p % ncol and row p // ncol, its plot area 90 px square from (100 +
# 100 * column, 10 + 100 * row); `gd` sits at the page's top left. `labels`
# maps a selector to the boxes of the labels it finds, each bound to the
# tick `value`. Returns the selectors looked in, in order, and the text.
TEXT_AT = """async ({ count, ncol, labels, point }) => {
  const { TickTip } = await import("/static/js/ticktip.js");
  const stage = document.createElement("div");
  const gd = document.createElement("div");
  document.body.append(stage, gd);
  try {
    const levels = ["first level", "second level"];
    const ticks = { tickvals: [0, 1], ticktext: ["first…", "second…"] };
    const full = {};
    const panels = [];
    for (let p = 0; p < count; p++) {
      const s = p === 0 ? "" : String(p + 1);
      full[`xaxis${s}`] = { _offset: 100 + 100 * (p % ncol), _length: 90, ...ticks };
      full[`yaxis${s}`] = { _offset: 10 + 100 * Math.floor(p / ncol), _length: 90, ...ticks };
      panels.push({ xaxis: `x${s}`, yaxis: `y${s}`, x: 0, y: 0 });
    }
    gd._fullLayout = full;
    gd.getBoundingClientRect = () => ({ left: 0, top: 0, right: 1000, bottom: 1000 });
    const looked = [];
    gd.querySelectorAll = (selector) => {
      looked.push(selector);
      return (labels[selector] ?? []).map(({ box, value }) => ({ __data__: { x: value }, getBoundingClientRect: () => box }));
    };
    const meta = { panels, ncol, axis_levels: { a: levels, b: levels }, x_columns: ["a"], y_columns: ["b"] };
    const tip = new TickTip(stage, gd, { shown: false, scroller: document.createElement("div") }, () => meta);
    return { looked, text: tip.textAt(...point) };
  } finally {
    stage.remove();
    gd.remove();
  }
}"""


def test_off_the_labels_only_the_outer_axes_are_looked_in(js_page: Page) -> None:
    """On a 3 x 3 grid, a point off every plot area and label looks in the x axes of the bottom row and the y axes of the left column only (plotly draws no other label), and gives none."""
    result = js_page.evaluate(
        TEXT_AT, {"count": 9, "ncol": 3, "labels": {}, "point": [5, 5]}
    )
    assert result == {
        "looked": [
            ".ytick text",
            ".y4tick text",
            ".x7tick text",
            ".y7tick text",
            ".x8tick text",
            ".x9tick text",
        ],
        "text": None,
    }


def test_a_wrapped_grid_looks_in_the_x_axes_above_its_empty_cells(
    js_page: Page,
) -> None:
    """On 7 panels in 3 columns, the x axes looked in are those of panels 4, 5 and 6 (0-based): the bottom panel of each column, above the empty cells."""
    result = js_page.evaluate(
        TEXT_AT, {"count": 7, "ncol": 3, "labels": {}, "point": [5, 5]}
    )
    assert [s for s in result["looked"] if s.startswith(".x")] == [
        ".x5tick text",
        ".x6tick text",
        ".x7tick text",
    ]
    assert [s for s in result["looked"] if s.startswith(".y")] == [
        ".ytick text",
        ".y4tick text",
        ".y7tick text",
    ]


def test_a_cut_label_of_the_bottom_row_gives_its_whole_text(js_page: Page) -> None:
    """Over a cut x label of the bottom row's middle panel, outside the plot areas, the tooltip's text is its level's whole text."""
    labels = {
        ".x8tick text": [
            {"box": {"left": 200, "top": 305, "right": 290, "bottom": 320}, "value": 1}
        ]
    }
    result = js_page.evaluate(
        TEXT_AT, {"count": 9, "ncol": 3, "labels": labels, "point": [250, 310]}
    )
    assert result["text"] == "second level"


def test_a_point_in_a_plot_area_looks_in_no_axis(js_page: Page) -> None:
    """A point in a panel's plot area is the panel's: no axis is looked in, and the text is none."""
    result = js_page.evaluate(
        TEXT_AT, {"count": 9, "ncol": 3, "labels": {}, "point": [150, 150]}
    )
    assert result == {"looked": [], "text": None}
