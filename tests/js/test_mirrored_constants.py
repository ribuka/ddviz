"""JS: the constants the JS mirrors from Python hold Python's values.

Each case imports one module and returns one constant (or the part of it the
Python value mirrors); a change on one side only fails the case named
`<file>:<name>` after the JS constant.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

from ddviz.compute import boxes, joinsummary, levelindex
from ddviz.server import encoding, figure, plotoptions, tabheader
from ddviz.server import flags as server_flags
from ddviz.shared import flags, missing, palette, scatter

pytestmark = pytest.mark.js

# The values mirrored: a number, a string, or a list of either.
type Value = float | str | list[float] | list[str]

# (JS file, JS expression over the module `m`, Python value), keyed by the case id.
PAIRS: dict[str, tuple[str, str, Value]] = {
    "boxes.js:BAND": ("boxes.js", "m.BAND", scatter.BAND),
    "boxes.js:BOX": ("boxes.js", "m.BOX", boxes.BOX),
    "colorpanel.js:HUES": ("colorpanel.js", "m.HUES", list(palette.DEFAULT_COLORS)),
    "filters.js:LISTED": ("filters.js", "m.LISTED", levelindex.LISTED),
    "flagtexts.js:THRESHOLD_OPS": (
        "flagtexts.js",
        "m.THRESHOLD_OPS.map((row) => row.join(':')).sort()",
        sorted(f"{op}:{held}:{other}" for op, (held, other) in flags.THRESHOLD_OPS.items()),
    ),
    "flagtexts.js:RANGE_OP": ("flagtexts.js", "m.RANGE_OP", flags.RANGE_OP),
    "flagtexts.js:TEXT_OPS": (
        "flagtexts.js",
        "m.TEXT_OPS.map((row) => row.join(':')).sort()",
        sorted(f"{op}:{held}:{other}" for op, (held, other) in flags.TEXT_OPS.items()),
    ),
    "flagdialog.js:SAME_FLAGS": (
        "flagdialog.js",
        "m.SAME_FLAGS",
        [server_flags.SAME_FLAG, server_flags.SAME_EXPRESSION],
    ),
    "selectionflagdialog.js:SELECTION_LABELS": (
        "selectionflagdialog.js",
        "m.SELECTION_LABELS",
        list(server_flags.SELECTION_LABELS),
    ),
    "selectionflagdialog.js:SELECTION_NAME": ("selectionflagdialog.js", "m.SELECTION_NAME", server_flags.SELECTION_NAME),
    "duplicateflagdialog.js:DUPLICATE_LABELS": (
        "duplicateflagdialog.js",
        "m.DUPLICATE_LABELS",
        list(server_flags.DUPLICATE_LABELS),
    ),
    "duplicateflagdialog.js:DUPLICATE_NAME": ("duplicateflagdialog.js", "m.DUPLICATE_NAME", server_flags.DUPLICATE_NAME),
    "tabrequest.js:TAB_HEADER": ("tabrequest.js", "m.TAB_HEADER", tabheader.TAB_HEADER),
    "rangeexclude.js:RANGE_EXCLUDED": ("rangeexclude.js", "m.RANGE_EXCLUDED", scatter.RANGE_EXCLUDED),
    "rangeexclude.js:RANGE_EXCLUDED_LABEL": ("rangeexclude.js", "m.RANGE_EXCLUDED_LABEL", scatter.RANGE_EXCLUDED_LABEL),
    "rangeexclude.js:RANGE_INCLUDED_LABEL": ("rangeexclude.js", "m.RANGE_INCLUDED_LABEL", scatter.RANGE_INCLUDED_LABEL),
    "joindialog.js:UNMATCHED_EXAMPLES": ("joindialog.js", "m.UNMATCHED_EXAMPLES", joinsummary.UNMATCHED_EXAMPLES),
    "plotimage.js:HIDDEN": (
        "plotimage.js",
        "m.HIDDEN",
        figure.HIDDEN_LABELS["tickfont"]["color"],
    ),
    "scalemenu.js:COLOR_BINS_MIN": (
        "scalemenu.js",
        "m.COLOR_BINS_MIN",
        plotoptions.COLOR_BINS_MIN,
    ),
    "shapemenu.js:SIZES": ("shapemenu.js", "m.SIZES", list(plotoptions.SHAPE_SIZES)),
    "shapemenu.js:LINE_WIDTHS": (
        "shapemenu.js",
        "m.LINE_WIDTHS",
        list(plotoptions.LINE_WIDTHS),
    ),
    "shapemenu.js:LINE_AGGREGATIONS": (
        "shapemenu.js",
        "m.LINE_AGGREGATIONS.map((a) => a.value)",
        list(scatter.LINE_AGGREGATIONS),
    ),
    "smoothmenu.js:METHODS": (
        "smoothmenu.js",
        "m.METHODS.map((method) => method[0])",
        list(plotoptions.SMOOTH_METHODS),
    ),
    "smoothmenu.js:LINE_METHODS": ("smoothmenu.js", "m.LINE_METHODS", list(scatter.LINE_METHODS)),
    "smoothmenu.js:COEFS": ("smoothmenu.js", "m.COEFS.map((coef) => coef[0])", list(scatter.COEFS)),
    "smoothmenu.js:DEFAULT_SMOOTHING": (
        "smoothmenu.js",
        "[m.DEFAULT_SMOOTHING.intercept, m.DEFAULT_SMOOTHING.coef]",
        [scatter.Smoothing.intercept, scatter.Smoothing.coef],
    ),
    "histmenu.js:HIST_BINS_MIN": ("histmenu.js", "m.HIST_BINS_MIN", scatter.HIST_BINS_MIN),
    "histmenu.js:HIST_BINS_MAX": ("histmenu.js", "m.HIST_BINS_MAX", scatter.HIST_BINS_MAX),
    "histmenu.js:DEFAULT_HISTOGRAM": ("histmenu.js", "m.DEFAULT_HISTOGRAM.bins", scatter.HIST_BINS),
    "histmenu.js:AXES": ("histmenu.js", "m.AXES.map((axis) => axis[0])", list(scatter.HIST_AXES)),
    "histmenu.js:KINDS": ("histmenu.js", "m.KINDS.map((kind) => kind[0])", list(scatter.HIST_KINDS)),
    "countaxis.js:HIST_HEADROOM": ("countaxis.js", "m.HIST_HEADROOM", figure.HIST_HEADROOM),
    "barmenu.js:STATS": ("barmenu.js", "m.STATS.map((stat) => stat[0])", list(scatter.BAR_STATS)),
    "barmenu.js:DEFAULT_BAR": ("barmenu.js", "m.DEFAULT_BAR.stat", scatter.BarSpec().stat),
    "barmenu.js:POSITIONS": ("barmenu.js", "m.POSITIONS.map((position) => position[0])", list(scatter.BAR_POSITIONS)),
    "barmenu.js:STACKABLE": ("barmenu.js", "[...m.STACKABLE]", list(scatter.BAR_STACKABLE)),
    "barmenu.js:DEFAULT_BAR.position": ("barmenu.js", "m.DEFAULT_BAR.position", scatter.BarSpec().position),
    "barmenu.js:ERRORS": ("barmenu.js", "m.ERRORS.map((error) => error[0])", list(scatter.BAR_ERRORS)),
    "barmenu.js:DEFAULT_BAR.error": ("barmenu.js", "m.DEFAULT_BAR.error", scatter.BarSpec().error),
    "elements.js:ELEMENTS": (
        "elements.js",
        "m.ELEMENTS.map((element) => element.name)",
        list(encoding.ELEMENTS),
    ),
    "names.js:MISSING": ("names.js", "m.MISSING", missing.MISSING),
    "names.js:MISSING_TEXT": ("names.js", "m.MISSING_TEXT", missing.MISSING_TEXT),
    "names.js:TEXT_NOTE": ("names.js", "m.TEXT_NOTE", missing.TEXT_NOTE),
    "names.js:MISSING_COLOR": ("names.js", "m.MISSING_COLOR", missing.MISSING_COLOR),
}

def _js_value(page: Page, path: str, expression: str) -> Value:
    """Return `expression` over the module at `path`."""
    return page.evaluate(
        f"""async () => {{
          const m = await import("{path}");
          return {expression};
        }}"""
    )


@pytest.mark.parametrize(
    ("file", "expression", "expected"), PAIRS.values(), ids=PAIRS.keys()
)
def test_the_js_constant_holds_the_python_value(
    js_page: Page, file: str, expression: str, expected: Value
) -> None:
    """The JS constant (or the part of it Python's value mirrors) equals Python's value."""
    assert _js_value(js_page, f"/static/js/{file}", expression) == expected

