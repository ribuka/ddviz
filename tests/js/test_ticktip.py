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
