"""JS: the constants the JS mirrors from Python hold Python's values.

Each case imports one module and returns one constant (or the part of it the
Python value mirrors); a change on one side only fails the case named
`<file>:<name>` after the JS constant. The Viewer's modules are checked on
the Viewer's page (`VIEWER_PAIRS`).
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

from ddviewer.server import duplicates as viewer_duplicates
from ddviewer.server import transforms as viewer_transforms
from ddviz.compute import boxes, joinsummary, levelindex
from ddviz.server import encoding, figure, plotoptions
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

# The same for the Viewer's modules, under its `/static/`.
VIEWER_PAIRS: dict[str, tuple[str, str, Value]] = {
    "duplicate_dialog.js:DEFAULT_LABELS": (
        "duplicate_dialog.js",
        "m.DEFAULT_LABELS",
        list(viewer_duplicates.DUPLICATE_LABELS),
    ),
    "duplicate_dialog.js:DEFAULT_NAME": ("duplicate_dialog.js", "m.DEFAULT_NAME", viewer_duplicates.DUPLICATE_NAME),
    "save_dialog.js:EXISTS": ("save_dialog.js", "m.EXISTS", viewer_transforms.EXISTS),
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


@pytest.mark.parametrize(
    ("file", "expression", "expected"), VIEWER_PAIRS.values(), ids=VIEWER_PAIRS.keys()
)
def test_the_viewer_s_js_constant_holds_the_python_value(
    viewer_js_page: Page, file: str, expression: str, expected: Value
) -> None:
    """The Viewer's JS constant equals Python's value."""
    assert _js_value(viewer_js_page, f"/static/{file}", expression) == expected
