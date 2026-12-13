"""JS: axiscontrols.js keeps the settings of the axis columns and draws them."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Makes `a`, an `AxisControls` over plain functions that record their calls
# in `calls`; `current()` returns `drawn`, null until a test sets it, and
# `replot()` and `replotScales()` return `replotted`. `meta` draws the column
# "a" on x of one panel.
SETUP = """
  const m = await import("/static/js/axiscontrols.js");
  const { emptySettings } = await import("/static/js/axisdialog.js");
  const calls = { relayoutOwn: [], replot: 0, seen: [], restored: [], followMargin: [], openPlotMenu: 0, hideHover: 0 };
  let drawn = null;
  let replotted = "drawn";
  const meta = {
    panels: [{ x: 0, y: 0, xaxis: "x", yaxis: "y" }],
    x_columns: ["a"],
    y_columns: ["b"],
  };
  const a = new m.AxisControls({
    gd: { _fullLayout: {} },
    builderRoot: null,
    yZone: null,
    sticky: null,
    marginTargets: [],
    current: () => drawn,
    hideHover: () => calls.hideHover++,
    relayoutOwn: async (update) => calls.relayoutOwn.push(update),
    plotted: () => true,
    replot: async () => {
      calls.replot++;
      return replotted;
    },
    // The plot after a scale changed, and the judgement after it went back,
    // record whether "a" is on a log x axis then.
    replotScales: async () => {
      calls.replot++;
      calls.seen.push(a.scales.isLog("x", "a"));
      return replotted;
    },
    scalesRestored: () => calls.restored.push(a.scales.isLog("x", "a")),
    followMargin: (grow) => calls.followMargin.push(grow),
    openPlotMenu: () => calls.openPlotMenu++,
  });
"""


def _call(page: Page, body: str) -> object:
    """Return what `body` returns, run after `SETUP`."""
    return page.evaluate(f"async () => {{ {SETUP} {body} }}")


def test_apply_keeps_the_settings_and_the_angle(js_page: Page) -> None:
    """`apply` keeps the column's settings and angle; with nothing drawn it relayouts nothing."""
    result = _call(
        js_page,
        """const settings = { ...emptySettings(), lines: [{ type: "value", value: 1, color: "#000000", dash: "dash" }] };
        await a.apply("x", "a", settings, null, 30);
        return {
          same: a.settingsOf("a") === settings,
          angle: a.angleOf("x", "a"),
          other: a.angleOf("y", "a"),
          relayouts: calls.relayoutOwn.length,
        };""",
    )
    assert result == {"same": True, "angle": 30, "other": None, "relayouts": 0}


def test_apply_drops_empty_settings_and_a_null_angle(js_page: Page) -> None:
    """Empty settings drop the column's; a null angle drops it, an undefined one keeps it."""
    result = _call(
        js_page,
        """await a.apply("x", "a", { ...emptySettings(), lines: [{ type: "value", value: 1, color: "#000000", dash: "dash" }] }, null, 30);
        await a.apply("x", "a", emptySettings(), null, undefined);
        const kept = { settings: a.settingsOf("a") ?? "undefined", angle: a.angleOf("x", "a") };
        await a.apply("x", "a", null, null, null);
        return { kept, angle: a.angleOf("x", "a") };""",
    )
    assert result == {"kept": {"settings": "undefined", "angle": 30}, "angle": None}


def test_set_log_plots_only_the_drawn_result_and_undoes_a_refusal(js_page: Page) -> None:
    """`setLog` of a result not drawn plots nothing; the plot sees the new scale, and a refused plot puts the scale back and judges the elements again for it (Issue #652)."""
    result = _call(
        js_page,
        """await a.setLog(meta, "x", "a", true);
        const notDrawn = { replot: calls.replot, log: a.scales.isLog("x", "a") };
        drawn = meta;
        replotted = "refused";
        await a.setLog(meta, "x", "a", true);
        const refused = { replot: calls.replot, log: a.scales.isLog("x", "a") };
        replotted = "drawn";
        await a.setLog(meta, "x", "a", true);
        return { notDrawn, refused, log: a.scales.isLog("x", "a"), seen: calls.seen, restored: calls.restored };""",
    )
    assert result == {
        "notDrawn": {"replot": 0, "log": False},
        "refused": {"replot": 1, "log": False},
        "log": True,
        "seen": [True, True],
        "restored": [False],
    }


def test_oriented_layout_reverses_the_column_s_axis(js_page: Page) -> None:
    """After `directions.set("x", "a", true)`, `orientedLayout` reverses the range of a's x axis."""
    result = _call(
        js_page,
        """const layout = { xaxis: { range: [0, 1] }, yaxis: { range: [2, 3] } };
        const before = a.orientedLayout(layout, meta);
        a.directions.set("x", "a", true);
        const after = a.orientedLayout(layout, meta);
        return { before: [before.xaxis.range, before.yaxis.range], after: [after.xaxis.range, after.yaxis.range] };""",
    )
    assert result == {"before": [[0, 1], [2, 3]], "after": [[1, 0], [2, 3]]}


def test_a_range_left_as_the_dialog_holds_it_is_no_range_picked(js_page: Page) -> None:
    """The range of the fields left as the dialog opened, or as applied last, is applied as none, even once a plot moved the axis; a range typed is applied (Issue #492); the dialog is gone at the end."""
    result = _call(
        js_page,
        """const axis = { range: [0, 10], r2l: (v) => v };
        a.gd._fullLayout.xaxis = axis;
        drawn = { ...meta, x_axes: ["x"], y_axes: ["y"], x_numeric: [true], y_numeric: [true], x_log: [false], y_log: [false] };
        const picked = [];
        a.apply = async (_axis, _column, _settings, range) => picked.push(range);
        a.open({ axis: "x", index: 0 });
        const dialog = document.querySelector("dialog.axis-dialog");
        const button = (name) => [...dialog.querySelectorAll("button")].find((b) => b.textContent === name);
        button("Apply").click();
        // A plot of the lines moved the axis under the dialog.
        axis.range = [-1, 11];
        button("Apply").click();
        dialog.querySelector("input[name=min]").value = "2";
        button("Apply").click();
        button("Apply").click();
        // Removed at once: its "close" event, which removes it, may come after
        // the next test opens a dialog (Issue #503).
        dialog.close();
        dialog.remove();
        return { picked, left: document.querySelectorAll("dialog.axis-dialog").length };""",
    )
    assert result == {"picked": [None, None, [2, 10], None], "left": 0}
