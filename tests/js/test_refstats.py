"""JS: refstats.js tells the statistics the reference lines need, whether a result has them and whether another n moves the range shown; axiscontrols.js aggregates again only for those."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def line(kind: str, value: float | list[float]) -> dict:
    """Return a reference line of `kind` and `value`."""
    return {"type": kind, "value": value, "color": "#000000", "dash": "dash"}


# A result of the numeric x "a", the numeric y "b", the temporal y "t", the
# log y "l" and the categorical y "g".
META = {
    "panels": [{"xaxis": "x", "yaxis": "y", "x": 0, "y": 0}],
    "x_columns": ["a"],
    "y_columns": ["b", "t", "l", "g", "a"],
    "x_axes": ["x"],
    "y_axes": ["y", "y", "y", "y", "y"],
    "x_numeric": [True],
    "y_numeric": [True, False, False, False, True],
    "x_log": [False],
    "y_log": [False, False, True, False, False],
    "temporal": {"t": "datetime"},
    "axis_levels": {"g": ["p", "q"]},
    "one_band": False,
    "x_auto": [[0, 10]],
    "y_auto": [[0, 10]] * 5,
    "x_shown_auto": [[0, 10]],
    "y_shown_auto": [[0, 10]] * 5,
}

NEEDED = """async ([meta, settings]) => {
  const m = await import("/static/js/refstats.js");
  const columns = m.numericColumns(meta);
  const needed = m.neededStats((column) => settings[column], columns);
  return { columns, needed: { ...needed } };
}"""

COVERS = """async ([asked, settings]) => {
  const m = await import("/static/js/refstats.js");
  return m.coversStats(asked, m.neededStats((column) => settings[column], Object.keys(settings)));
}"""


def test_the_needed_statistics_of_each_numeric_axis_column(js_page: Page) -> None:
    """Each numeric axis column with lines of the statistics needs its moments and its percentiles, ascending once each; others are left out."""
    settings = {
        "a": {"lines": [line("quantile", 95), line("value", 1), line("quantile", 5), line("quantile", 95)]},
        "b": {"lines": [line("sigma", 3), line("sigma", 0)]},
        "t": {"lines": [line("sigma", 3)]},
        "l": {"lines": [line("quantile", 50)]},
        "g": {"lines": [line("sigma", 1)]},
    }
    got = js_page.evaluate(NEEDED, [META, settings])
    assert got["columns"] == ["a", "b"]
    assert got["needed"] == {
        "a": {"moments": False, "quantiles": [5, 95], "sigma": 0},
        "b": {"moments": True, "quantiles": [], "sigma": 3},
    }
    values_only = js_page.evaluate(NEEDED, [META, {"a": {"lines": [line("value", 1)]}}])
    assert values_only["needed"] == {}


def test_the_bands_need_their_statistics(js_page: Page) -> None:
    """A band of σ needs the moments, a band of quantiles both its percentiles, merged with the lines' (Issue #463); a range needs none."""
    settings = {
        "a": {"lines": [line("quantile_band", [5, 95]), line("quantile", 50), line("quantile_band", [50, 99])]},
        "b": {"lines": [line("sigma_band", 3), line("range", [1, 2])]},
    }
    got = js_page.evaluate(NEEDED, [META, settings])
    assert got["needed"] == {
        "a": {"moments": False, "quantiles": [5, 50, 95, 99], "sigma": 0},
        "b": {"moments": True, "quantiles": [], "sigma": 3},
    }
    ranges = js_page.evaluate(NEEDED, [META, {"a": {"lines": [line("range", [1, 2])]}}])
    assert ranges["needed"] == {}


@pytest.mark.parametrize(
    ("lines", "covered"),
    [
        # As aggregated: nothing more.
        ([line("sigma", 2), line("quantile", 95)], True),
        # Another n, a line removed, or none left: the same statistics.
        ([line("sigma", 3), line("quantile", 95)], True),
        ([line("quantile", 95)], True),
        ([line("value", 1)], True),
        ([], True),
        # A new percentile.
        ([line("sigma", 2), line("quantile", 95), line("quantile", 5)], False),
    ],
)
def test_more_statistics_are_not_covered(js_page: Page, lines: list, covered: bool) -> None:
    """A result aggregated for some lines covers fewer of them and another n; a new percentile is not covered."""
    asked = {"b": {"moments": True, "quantiles": [95]}}
    assert js_page.evaluate(COVERS, [asked, {"b": {"lines": lines}}]) is covered


def test_sigma_is_the_largest_n_of_the_lines_and_bands(js_page: Page) -> None:
    """The largest n of the lines and the bands of the standard deviations is sent; the mean alone is 0 (Issue #492)."""
    settings = {
        "a": {"lines": [line("sigma", 2), line("sigma_band", 3), line("quantile", 50)]},
        "b": {"lines": [line("sigma", 0)]},
    }
    got = js_page.evaluate(NEEDED, [META, settings])
    assert got["needed"]["a"]["sigma"] == 3
    assert got["needed"]["b"] == {"moments": True, "quantiles": [], "sigma": 0}


# A result of the numeric x "a" and y "b" over the automatic ranges [0, 10],
# whose panel has a mean 5 and a deviation 1 of "b", aggregated with the
# lines of `sigma` deviations of "b" and shown over `shown`; whether the
# lines of `lines` need a plot (`needsPlot`).
NEEDS_PLOT = """async ([sigma, shown, lines]) => {
  const m = await import("/static/js/refstats.js");
  const meta = {
    panels: [{ xaxis: "x", yaxis: "y", x: 0, y: 0, ref_stats: { x: null, y: { n: 9, mean: 5, std: 1, quantiles: [] } } }],
    x_columns: ["a"], y_columns: ["b"], x_axes: ["x"], y_axes: ["y"],
    x_numeric: [true], y_numeric: [true], x_log: [false], y_log: [false],
    temporal: {}, axis_levels: {}, one_band: false,
    x_auto: [[0, 10]], y_auto: [[0, 10]], x_shown_auto: [[0, 10]], y_shown_auto: [shown],
    ref_stats_asked: { b: { moments: true, quantiles: [], sigma } },
  };
  return m.needsPlot(meta, (column) => (column === "b" ? { lines } : undefined));
}"""

WIDE = [-1.24, 11.24]


@pytest.mark.parametrize(
    ("sigma", "shown", "lines", "plots"),
    [
        # Lines leaving the range of the data at the new n.
        (2, [0, 10], [line("sigma", 6)], True),
        (2, [0, 10], [line("sigma_band", 6)], True),
        # Lines that left it, back inside, or removed.
        (6, WIDE, [line("sigma", 3)], True),
        (6, WIDE, [], True),
        # Inside to inside, the same n, or the same n of a band.
        (2, [0, 10], [line("sigma", 3)], False),
        (2, [0, 10], [line("sigma", 4.5)], False),
        (2, [0, 10], [], False),
        (6, WIDE, [line("sigma", 6)], False),
        (6, WIDE, [line("sigma", 1), line("sigma_band", 6)], False),
    ],
)
def test_another_n_plots_only_when_the_range_shown_moves(
    js_page: Page, sigma: float, shown: list, lines: list, plots: bool
) -> None:
    """Another n plots again when the range shown holds lines leaving the data's or the new lines leave it; within the range it draws at once (Issue #492)."""
    assert js_page.evaluate(NEEDS_PLOT, [sigma, shown, lines]) is plots


def test_the_first_lines_of_a_column_are_not_covered(js_page: Page) -> None:
    """The first sigma line of a column aggregated without moments, or without its column, is not covered."""
    assert js_page.evaluate(COVERS, [{"b": {"moments": False, "quantiles": [5]}}, {"b": {"lines": [line("sigma", 1)]}}]) is False
    assert js_page.evaluate(COVERS, [{}, {"b": {"lines": [line("quantile", 5)]}}]) is False


# An `AxisControls` whose result `meta` draws "b" on y, aggregated with the
# statistics `asked`; it applies `lines` to "b" and returns how many times it
# plotted the graph again and relayouted it.
APPLY = """async ([meta, asked, steps]) => {
  const m = await import("/static/js/axiscontrols.js");
  const { emptySettings } = await import("/static/js/axisdialog.js");
  let drawn = { ...meta, ref_stats_asked: asked };
  const calls = { replot: 0, relayout: 0 };
  const a = new m.AxisControls({
    gd: { _fullLayout: {} },
    current: () => drawn,
    hideHover: () => {},
    relayoutOwn: async () => calls.relayout++,
    plotted: () => true,
    // A new result, aggregated with what the lines need (`refStats`).
    replot: async () => {
      calls.replot++;
      const numeric = new Map([["a", true], ["b", true]]);
      drawn = { ...drawn, ref_stats_asked: a.refStats({ x: ["a"], y: ["b"] }, numeric, new Map()) };
      return drawn;
    },
    followMargin: () => {},
    openPlotMenu: () => {},
  });
  const out = [];
  for (const lines of steps) {
    await a.apply("y", "b", { ...emptySettings(), lines }, null, undefined);
    out.push({ ...calls });
  }
  return out;
}"""


def test_apply_plots_again_only_for_more_statistics(js_page: Page) -> None:
    """The first sigma line plots the graph again; another n, a removal and a color are drawn as they are; a new percentile plots again."""
    sigma = line("sigma", 2)
    steps = [
        [sigma],
        [line("sigma", 3)],
        [],
        [line("value", 1)],
        [line("quantile", 95)],
    ]
    calls = js_page.evaluate(APPLY, [META, {}, steps])
    assert [c["replot"] for c in calls] == [1, 1, 1, 1, 2]
    assert [c["relayout"] for c in calls] == [0, 1, 2, 3, 3]
    covered = js_page.evaluate(APPLY, [META, {"b": {"moments": True, "quantiles": [95]}}, [[sigma, line("quantile", 95)]]])
    assert covered == [{"replot": 0, "relayout": 1}]


def ranged(sigma: float, shown: list) -> dict:
    """Return `META` whose panel has a mean 5 and a deviation 1 of "b" over the automatic range [0, 10], shown over `shown`, aggregated with the lines of `sigma` deviations of "b"."""
    stats = {"n": 9, "mean": 5, "std": 1, "quantiles": []}
    return {
        **META,
        "panels": [{**META["panels"][0], "ref_stats": {"x": None, "y": stats}}],
        "y_shown_auto": [shown] + META["y_shown_auto"][1:],
        "ref_stats_asked": {"b": {"moments": True, "quantiles": [], "sigma": sigma}},
    }


# As `APPLY`, over a result whose range shown the server widens past n = 5
# (`ranged`).
APPLY_RANGED = """async ([meta, wide, steps]) => {
  const m = await import("/static/js/axiscontrols.js");
  const { emptySettings } = await import("/static/js/axisdialog.js");
  let drawn = meta;
  const calls = { replot: 0, relayout: 0 };
  const a = new m.AxisControls({
    gd: { _fullLayout: {} },
    current: () => drawn,
    hideHover: () => {},
    relayoutOwn: async () => calls.relayout++,
    plotted: () => true,
    replot: async () => {
      calls.replot++;
      const numeric = new Map([["a", true], ["b", true]]);
      const asked = a.refStats({ x: ["a"], y: ["b"] }, numeric, new Map());
      const shown = (asked.b?.sigma ?? 0) > 5 ? wide : [0, 10];
      drawn = { ...drawn, ref_stats_asked: asked, y_shown_auto: [shown, ...drawn.y_shown_auto.slice(1)] };
      return drawn;
    },
    followMargin: () => {},
    openPlotMenu: () => {},
  });
  const out = [];
  for (const lines of steps) {
    await a.apply("y", "b", { ...emptySettings(), lines }, null, undefined);
    out.push(calls.replot);
  }
  return out;
}"""


def test_apply_plots_again_when_another_n_moves_the_range_shown(js_page: Page) -> None:
    """An n whose lines leave the range plots again, and so does one back inside; another n inside draws at once (Issue #492)."""
    steps = [
        [line("sigma", 6)],
        [line("sigma", 5.5)],
        [line("sigma", 3)],
        [line("sigma", 4)],
        [line("sigma", 4), line("sigma_band", 4)],
    ]
    replots = js_page.evaluate(APPLY_RANGED, [ranged(2, [0, 10]), WIDE, steps])
    assert replots == [1, 2, 3, 3, 3]


# Whether the step `target` is drawn on `META` aggregated with `asked`
# without a plot, from the step `shown`.
WITHOUT_PLOT = """async ([meta, asked, shown, target]) => {
  const m = await import("/static/js/refstats.js");
  return m.drawsWithoutPlot({ ...meta, ref_stats_asked: asked }, shown, target);
}"""


def step(lines: list, **changes: object) -> dict:
    """Return drawing settings whose dialog gives "b" `lines`, with other parts changed by `changes`."""
    axes = {"dialog": [["b", {"lines": lines}]], "angles": [], "logs": {"x": [], "y": []},
            "reversed": {"x": [], "y": []}, "keepLevels": []}
    out = {"zones": {"y": ["b"]}, "elements": [], "options": {}, "axes": axes, "filters": {}}
    for key, value in changes.items():
        if key in axes:
            axes[key] = value
        else:
            out[key] = value
    return out


@pytest.mark.parametrize(
    ("target", "without"),
    [
        # Another n, a line removed, none left: the statistics the result has.
        (step([line("sigma", 3), line("quantile", 95)]), True),
        (step([line("quantile", 95)]), True),
        (step([]), True),
        # A percentile, or the moments, the result was not aggregated with.
        (step([line("sigma", 2), line("quantile", 5)]), False),
        # Another part of the settings: the graph, an angle.
        (step([line("sigma", 2)], zones={"y": ["a"]}), False),
        (step([line("sigma", 2)], angles=[["y:b", 30]]), False),
    ],
)
def test_a_step_of_the_dialog_alone_draws_without_a_plot(js_page: Page, target: dict, without: bool) -> None:
    """A step of undo and redo that changes the dialog's settings alone, whose lines the result has the statistics of, is drawn without a plot."""
    shown = step([line("sigma", 2), line("quantile", 95)])
    asked = {"b": {"moments": True, "quantiles": [95]}}
    assert js_page.evaluate(WITHOUT_PLOT, [META, asked, shown, target]) is without
    lacking = {"b": {"moments": False, "quantiles": [95]}}
    needs_moments = step([line("sigma", 1)])
    assert js_page.evaluate(WITHOUT_PLOT, [META, lacking, shown, needs_moments]) is False


@pytest.mark.parametrize(
    ("sigma", "shown_range", "target", "without"),
    [
        # Inside to inside, and the same n: drawn at once.
        (2, [0, 10], step([line("sigma", 3)]), True),
        (6, WIDE, step([line("sigma_band", 6)]), True),
        # Lines leaving the range, or back inside it: a plot.
        (2, [0, 10], step([line("sigma", 6)]), False),
        (6, WIDE, step([line("sigma", 3)]), False),
    ],
)
def test_a_step_moving_the_range_shown_plots(
    js_page: Page, sigma: float, shown_range: list, target: dict, without: bool
) -> None:
    """A step of the dialog alone whose n moves the range shown is plotted, as from the dialog (Issue #492)."""
    meta = ranged(sigma, shown_range)
    shown = step([line("sigma", sigma)])
    assert js_page.evaluate(WITHOUT_PLOT, [meta, meta["ref_stats_asked"], shown, target]) is without


SIGMA_CHANGED = """async ([meta, lines]) => {
  const m = await import("/static/js/refstats.js");
  return m.sigmaChanged(meta, (column) => (column === "b" ? { lines } : undefined));
}"""


@pytest.mark.parametrize(
    ("lines", "changed"),
    [
        ([line("sigma", 2)], False),
        ([line("sigma", 1), line("sigma_band", 2)], False),
        ([line("sigma", 3)], True),
        ([], True),
    ],
)
def test_another_n_than_the_results_is_told(js_page: Page, lines: list, changed: bool) -> None:
    """Another largest n than the result's, inside the range or not, is told, for a new filter to plot again (Issue #492)."""
    assert js_page.evaluate(SIGMA_CHANGED, [ranged(2, [0, 10]), lines]) is changed
    assert js_page.evaluate(SIGMA_CHANGED, [META, []]) is False
