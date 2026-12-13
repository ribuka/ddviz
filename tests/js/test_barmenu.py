"""JS: barmenu.js, the menu of the bar charts: the statistic (Issue #652), the bars of the series side by side, stacked or stacked to 100 % (Issue #653), the error bars (Issue #657), and the value labels (Issue #658)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def items(page: Page, bar: dict, bars_only: bool) -> list:
    """Return the items of the menu of `bar` as ``[text, checked, disabled, title]``, headings as ``[text]``."""
    return page.evaluate(
        """async ([bar, barsOnly]) => {
          const { barMenu } = await import("/static/js/barmenu.js");
          return [...barMenu(bar, barsOnly, () => {}).children].map((row) =>
            row.classList.contains("scale-menu-item")
              ? [row.textContent, row.classList.contains("checked"), row.disabled, row.title]
              : [row.textContent],
          );
        }""",
        [bar, bars_only],
    )


def test_a_mean_or_a_median_cannot_be_stacked(js_page: Page) -> None:
    """With the mean or the median, Stacked and Proportion cannot be picked, and tell why."""
    for stat in ("mean", "median"):
        assert items(js_page, {"stat": stat, "position": "dodge", "error": "none"}, True)[5:9] == [
            ["Bars of the series"],
            ["Side by side", True, False, ""],
            ["Stacked", False, True, "Only with Sum or Count"],
            ["Proportion", False, True, "Only with Sum or Count"],
        ]


def test_proportion_needs_a_figure_of_bar_charts_alone(js_page: Page) -> None:
    """With a sum or a count, Stacked can be picked; Proportion only in a figure of bar charts alone."""
    assert items(js_page, {"stat": "sum", "position": "stack", "error": "none"}, False)[6:9] == [
        ["Side by side", False, False, ""],
        ["Stacked", True, False, ""],
        ["Proportion", False, True, "Only when the figure draws bar charts alone"],
    ]
    assert items(js_page, {"stat": "count", "position": "fill", "error": "none"}, True)[:6] == [
        ["Statistic"],
        ["Mean", False, False, ""],
        ["Median", False, False, ""],
        ["Sum", False, False, ""],
        ["Count", True, False, ""],
        ["Bars of the series"],
    ]
    assert items(js_page, {"stat": "count", "position": "fill", "error": "none"}, True)[6:9] == [
        ["Side by side", False, False, ""],
        ["Stacked", False, False, ""],
        ["Proportion", True, False, ""],
    ]


def test_a_mean_puts_stacked_bars_side_by_side_for_good(js_page: Page) -> None:
    """Picking the mean or the median of stacked bars puts them side by side, and a sum picked after keeps them so; between a sum and a count the placement stays."""
    picked = js_page.evaluate(
        """async () => {
          const { barMenu } = await import("/static/js/barmenu.js");
          const pick = (bar, text) => {
            let got = null;
            const menu = barMenu(bar, true, (p) => { got = p; });
            [...menu.children].find((row) => row.textContent === text).click();
            return got;
          };
          const mean = pick({ stat: "sum", position: "fill", error: "none" }, "Mean");
          const median = pick({ stat: "count", position: "stack", error: "none" }, "Median");
          return [
            mean, median, pick(mean, "Sum"), pick({ stat: "sum", position: "stack", error: "none" }, "Count"),
            pick({ stat: "count", position: "dodge", error: "none" }, "Proportion"), pick({ stat: "sum", position: "stack", error: "none" }, "Stacked"),
          ];
        }"""
    )
    assert picked == [
        {"stat": "mean", "position": "dodge", "error": "none"},
        {"stat": "median", "position": "dodge", "error": "none"},
        {"stat": "sum", "position": "dodge", "error": "none"},
        {"stat": "count", "position": "stack", "error": "none"},
        {"stat": "count", "position": "fill", "error": "none"},
        None,
    ]


def test_bars_stacked_to_100_percent_are_stacked_off_a_figure_of_bar_charts_alone(js_page: Page) -> None:
    """`followBarsOnly` stacks bars stacked to 100 % when the figure no longer draws bar charts alone, and keeps every other setting as it is."""
    found = js_page.evaluate(
        """async () => {
          const { followBarsOnly } = await import("/static/js/barmenu.js");
          const fill = { stat: "sum", position: "fill", error: "none" };
          const stack = { stat: "count", position: "stack", error: "none" };
          return [followBarsOnly(fill, false), followBarsOnly(fill, true) === fill, followBarsOnly(stack, false) === stack];
        }"""
    )
    assert found == [{"stat": "sum", "position": "stack", "error": "none"}, True, True]


def test_error_bars_can_be_picked_only_with_the_mean_side_by_side(js_page: Page) -> None:
    """Below the placements, the error bars: with the mean side by side every span can be picked; with another statistic only None, and the others tell why (Issue #657)."""
    assert items(js_page, {"stat": "mean", "position": "dodge", "error": "ci95"}, True)[9:14] == [
        ["Error bars"],
        ["None", False, False, ""],
        ["Standard error", False, False, ""],
        ["Standard deviation", False, False, ""],
        ["95% confidence interval", True, False, ""],
    ]
    for stat, position in (("median", "dodge"), ("sum", "dodge"), ("count", "stack"), ("sum", "fill")):
        assert items(js_page, {"stat": stat, "position": position, "error": "none"}, True)[9:14] == [
            ["Error bars"],
            ["None", True, False, ""],
            ["Standard error", False, True, "Only with Mean side by side"],
            ["Standard deviation", False, True, "Only with Mean side by side"],
            ["95% confidence interval", False, True, "Only with Mean side by side"],
        ]


def test_another_statistic_drops_the_error_bars_for_good(js_page: Page) -> None:
    """Picking a span sets the error bars; picking Sum or Median with error bars drops them to none, and the mean picked again keeps none (Issue #657)."""
    picked = js_page.evaluate(
        """async () => {
          const { barMenu, withPosition } = await import("/static/js/barmenu.js");
          const pick = (bar, text) => {
            let got = null;
            const menu = barMenu(bar, true, (p) => { got = p; });
            [...menu.children].find((row) => row.textContent === text).click();
            return got;
          };
          const sd = pick({ stat: "mean", position: "dodge", error: "none" }, "Standard deviation");
          const sum = pick(sd, "Sum");
          return [
            sd, sum, pick(sum, "Mean"), pick({ stat: "mean", position: "dodge", error: "se" }, "Median"),
            pick(sd, "Count"), withPosition({ stat: "mean", position: "dodge", error: "se" }, "stack"),
          ];
        }"""
    )
    assert picked == [
        {"stat": "mean", "position": "dodge", "error": "sd"},
        {"stat": "sum", "position": "dodge", "error": "none"},
        {"stat": "mean", "position": "dodge", "error": "none"},
        {"stat": "median", "position": "dodge", "error": "none"},
        {"stat": "count", "position": "dodge", "error": "none"},
        {"stat": "mean", "position": "stack", "error": "none"},
    ]


def test_the_value_labels_lie_last_and_can_always_be_picked(js_page: Page) -> None:
    """Below the error bars, the value labels: None and Show, the one set checked, both enabled whatever the statistic and the placement (Issue #658)."""
    for bar in (
        {"stat": "mean", "position": "dodge", "error": "sd", "labels": True},
        {"stat": "count", "position": "fill", "error": "none", "labels": True},
    ):
        assert items(js_page, bar, True)[14:] == [["Value labels"], ["None", False, False, ""], ["Show", True, False, ""]]
    assert items(js_page, {"stat": "sum", "position": "stack", "error": "none", "labels": False}, False)[14:] == [
        ["Value labels"],
        ["None", True, False, ""],
        ["Show", False, False, ""],
    ]


def test_picking_the_value_labels_keeps_the_rest_and_another_statistic_keeps_them(js_page: Page) -> None:
    """Show turns the value labels on and None off, the rest kept; the item checked sends nothing; another statistic or placement keeps the labels; `sameBars` tells the labels apart from what the server draws (Issue #658)."""
    picked = js_page.evaluate(
        """async () => {
          const { barMenu, sameBars } = await import("/static/js/barmenu.js");
          const pick = (bar, text) => {
            let got = null;
            const menu = barMenu(bar, true, (p) => { got = p; });
            // The last item of the text: the value labels' None, not the error bars'.
            [...menu.children].findLast((row) => row.textContent === text).click();
            return got;
          };
          const shown = pick({ stat: "mean", position: "dodge", error: "se", labels: false }, "Show");
          return [
            shown, pick(shown, "None"), pick(shown, "Show"), pick(shown, "Sum"), pick(pick(shown, "Count"), "Stacked"),
            sameBars(shown, { ...shown, labels: false }), sameBars(shown, { ...shown, error: "sd" }),
          ];
        }"""
    )
    assert picked == [
        {"stat": "mean", "position": "dodge", "error": "se", "labels": True},
        {"stat": "mean", "position": "dodge", "error": "se", "labels": False},
        None,
        {"stat": "sum", "position": "dodge", "error": "none", "labels": True},
        {"stat": "count", "position": "stack", "error": "none", "labels": True},
        True,
        False,
    ]
