"""JS: graph.js judges whether a graph can be drawn and with which elements, as `ddviz.server.plan` does."""

from __future__ import annotations

import itertools

import pytest
from playwright.sync_api import Page

from ddviz.server import plan
from ddviz.server.encoding import Encoding
from ddviz.server.plotoptions import PlotOptions
from ddviz.shared.scatter import Histogram
from tests.server.test_plan import (
    BAR_NUMERIC,
    BAR_PLACEMENTS,
    BAR_TEMPORAL,
    BARS_ONLY_NUMERIC,
    BARS_ONLY_PLACEMENTS,
)

pytestmark = pytest.mark.js

# `n` is numeric, `c` categorical, and `u` a column the map does not hold
# (numeric, as on the server).
XS = [[], ["n"], ["c"], ["u"]]
YS = [[], ["n"], ["c"], ["n", "c"]]
NUMERIC = {"n": True, "c": False}


def test_the_judgements_match_the_server(js_page: Page) -> None:
    """For 16 placements of x and y, oneBand, histOnly, drawable, hasBoxPair, hasSmoothPair and hasHistPair give what the server's functions give.

    X alone (numeric, categorical or not in the map) is drawn as histograms
    (Issue #460).
    """
    pairs = list(itertools.product(XS, YS))
    result = js_page.evaluate(
        """async ({ pairs, numeric }) => {
          const m = await import("/static/js/graph.js");
          const map = new Map(Object.entries(numeric));
          return pairs.map(([x, y]) => {
            const encoding = { x, y };
            return [
              m.oneBand(encoding, map),
              m.histOnly(encoding),
              m.drawable(encoding, map),
              m.hasBoxPair(encoding, map),
              m.hasSmoothPair(encoding, map),
              m.hasHistPair(encoding),
            ];
          });
        }""",
        {"pairs": pairs, "numeric": NUMERIC},
    )
    expected = []
    for x, y in pairs:
        encoding = Encoding(x=tuple(x), y=tuple(y))
        expected.append(
            [
                plan.one_band(encoding, NUMERIC),
                plan.hist_only(encoding),
                plan.drawable(encoding, NUMERIC),
                plan.has_box_pair(encoding, NUMERIC),
                plan.has_smooth_pair(encoding, NUMERIC),
                plan.has_hist_pair(encoding),
            ]
        )
    assert dict(zip(map(str, pairs), result, strict=True)) == dict(
        zip(map(str, pairs), expected, strict=True)
    )
    # X alone, of any kind, is drawn as the histograms; X and Y and Y alone are not.
    only = {str(p): r[1:3] for p, r in zip(pairs, result, strict=True) if p[0]}
    assert only == {str(p): [not p[1], True] for p in pairs if p[0]}


def test_the_ecdf_needs_a_numeric_x_as_on_the_server(js_page: Page) -> None:
    """The ECDF of X alone needs a numeric x column: `hasNumericX` tells the figures of X alone whose ECDF the server counts (`plan.scatter_spec`), with a numeric x column, beside a categorical one too (Issue #476)."""
    xs = [["n"], ["c"], ["u"], ["c", "n"]]
    found = js_page.evaluate(
        """async ({ xs, numeric }) => {
          const { hasNumericX } = await import("/static/js/graph.js");
          const map = new Map(Object.entries(numeric));
          return xs.map((x) => hasNumericX({ x, y: [] }, map));
        }""",
        {"xs": xs, "numeric": NUMERIC},
    )
    files = {c: [f"{c}.parquet"] for c in ("n", "c", "u")}
    options = PlotOptions(histogram=Histogram("x", 10, "ecdf"))
    expected = [
        plan.scatter_spec(
            Encoding(x=tuple(x)), files, 400, 300, ["#000000"], numeric=NUMERIC, options=options
        ).hist.kind
        == "ecdf"
        for x in xs
    ]
    assert found == expected == [True, False, True, True]


def test_drawn_roles_change_with_any_role(js_page: Page) -> None:
    """The same roles give the same text; another value of any role gives another."""
    result = js_page.evaluate(
        """async () => {
          const { drawnRoles } = await import("/static/js/graph.js");
          const base = {
            x: ["a"], y: ["b"], color: null, row: null, col: null, wrap: null,
            elements: ["points"], symbol: null,
          };
          const changes = [
            { x: ["c"] }, { y: ["c"] }, { color: "c" }, { row: "c" }, { col: "c" },
            { wrap: "c" }, { elements: ["points", "line"] }, { symbol: "c" },
          ];
          return {
            same: drawnRoles(base) === drawnRoles({ ...base }),
            changed: changes.map((change) => drawnRoles(base) !== drawnRoles({ ...base, ...change })),
          };
        }"""
    )
    assert result == {"same": True, "changed": [True] * 8}


def test_the_bar_charts_are_judged_as_on_the_server(js_page: Page) -> None:
    """For the placements of `tests/server/test_plan.py` (a categorical X, the one band, a numeric X, a categorical Y, a date, a datetime, a time and a duration Y, a log Y, the n-th axes), `hasBarPair` gives what `has_bar_pair` gives: only a duration of the temporal kinds, never a log Y, and one pair of the n-th axes is enough (Issue #652)."""
    placements = [[list(x), list(y), list(logs)] for x, y, logs, _ in BAR_PLACEMENTS]
    found = js_page.evaluate(
        """async ({ placements, numeric, temporal }) => {
          const { hasBarPair } = await import("/static/js/graph.js");
          const { AxisScales } = await import("/static/js/axisscale.js");
          const kinds = new Map(Object.entries(numeric));
          const temporals = new Map(Object.entries(temporal));
          return placements.map(([x, y, logs]) => {
            const scales = new AxisScales();
            for (const column of logs) scales.set("y", column, true);
            return hasBarPair({ x, y }, kinds, temporals, scales);
          });
        }""",
        {"placements": placements, "numeric": BAR_NUMERIC, "temporal": BAR_TEMPORAL},
    )
    expected = [
        plan.has_bar_pair(Encoding(x=x, y=y), BAR_NUMERIC, BAR_TEMPORAL, logs) for x, y, logs, _ in BAR_PLACEMENTS
    ]
    assert found == expected == [drawn for *_, drawn in BAR_PLACEMENTS]


def test_the_figure_of_bar_charts_alone_is_judged_as_on_the_server(js_page: Page) -> None:
    """For the placements of `tests/server/test_plan.py`, `barsOnly` gives what `bars_only` gives: the element alone, every pair drawing bars (Issue #653)."""
    placements = [[list(x), list(y), list(logs), list(elements)] for x, y, logs, elements, _ in BARS_ONLY_PLACEMENTS]
    found = js_page.evaluate(
        """async ({ placements, numeric, temporal }) => {
          const { barsOnly } = await import("/static/js/graph.js");
          const { AxisScales } = await import("/static/js/axisscale.js");
          const kinds = new Map(Object.entries(numeric));
          const temporals = new Map(Object.entries(temporal));
          return placements.map(([x, y, logs, elements]) => {
            const scales = new AxisScales();
            for (const column of logs) scales.set("y", column, true);
            return barsOnly({ x, y }, elements, kinds, temporals, scales);
          });
        }""",
        {"placements": placements, "numeric": BARS_ONLY_NUMERIC, "temporal": BAR_TEMPORAL},
    )
    expected = [
        plan.bars_only(Encoding(x=x, y=y, elements=elements), BARS_ONLY_NUMERIC, BAR_TEMPORAL, logs)
        for x, y, logs, elements, _ in BARS_ONLY_PLACEMENTS
    ]
    assert found == expected == [only for *_, only in BARS_ONLY_PLACEMENTS]
