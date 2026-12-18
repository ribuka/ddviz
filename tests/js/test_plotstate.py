"""JS: plotstate.js makes the state of the figure drawn and tells what a graph tab keeps of it (Issue #777)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def _call(page: Page, body: str) -> object:
    """Return what `body` (the body of a function of `m`, the module) returns."""
    return page.evaluate(
        f"""async () => {{
          const m = await import("/static/js/plotstate.js");
          {body}
        }}"""
    )


# A settled figure: an overview drawn, nothing in flight, and a history on its
# second step; `settled` sets the state and history that `keptOf` reads.
_SETTLED = """
const overview = { figure: { data: [1] }, meta: { task: 3 }, size: { width: 400, height: 300 }, bitmaps: ["b"] };
const settled = () => {
  const state = m.newPlotState();
  state.overview = overview;
  const history = { index: 1, steps: [{ settings: "a" }, { settings: "b" }] };
  return { state, history };
};
"""


def test_a_new_state_has_no_figure_and_nothing_in_flight(js_page: Page) -> None:
    """A new state has no result, no plot or view in flight and no request made yet."""
    result = _call(js_page, "return m.newPlotState();")
    assert result == {
        "overview": None,
        "current": None,
        "autoMeta": None,
        "drawnKey": None,
        "plottedEncoding": None,
        "plotting": 0,
        "plottingRestore": False,
        "drawing": 0,
        "applying": None,
        "serverAhead": False,
        "movedWhilePlotting": False,
        "keptToDraw": None,
        "requested": {"x": [], "y": []},
        "requestedSize": None,
        "shownSize": None,
        "waiting": False,
    }


def test_each_new_state_is_its_own(js_page: Page) -> None:
    """Each call returns another object: changing one, its requested ranges too, leaves the next as new."""
    result = _call(
        js_page,
        """const a = m.newPlotState();
        a.plotting = 4;
        a.requested.x.push([0, 1]);
        const b = m.newPlotState();
        return [a === b, a.requested === b.requested, b.plotting, b.requested];""",
    )
    assert result == [False, False, 0, {"x": [], "y": []}]


def test_a_settled_figure_is_kept_with_its_step(js_page: Page) -> None:
    """A settled figure is kept as the step shown, the rows left out, and the overview's figure, meta and size (not its images)."""
    result = _call(
        js_page,
        _SETTLED
        + """const { state, history } = settled();
        const kept = m.keptOf(state, history, true);
        return [Object.keys(kept).sort(), kept.step === history.steps[1], kept.rangeExclude,
                kept.figure === overview.figure, kept.meta === overview.meta, kept.size === overview.size];""",
    )
    assert result == [["figure", "meta", "rangeExclude", "size", "step"], True, True, True, True, True]


@pytest.mark.parametrize(
    "unsettle",
    [
        "state.overview = null;",
        "state.plotting = 5;",
        "state.waiting = true;",
        "state.serverAhead = true;",
        "history.index = -1;",
    ],
    ids=["no-figure", "plot-in-flight", "view-in-flight", "server-ahead", "no-step"],
)
def test_an_unsettled_figure_is_not_kept(js_page: Page, unsettle: str) -> None:
    """Nothing is kept without a figure, while a plot or a view is in flight, when the server holds a result not drawn, or before the first step."""
    result = _call(
        js_page,
        _SETTLED
        + f"""const {{ state, history }} = settled();
        {unsettle}
        return m.keptOf(state, history, false);""",
    )
    assert result is None
