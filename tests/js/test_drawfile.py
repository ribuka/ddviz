"""JS: the columns of the drawing settings and their check against the data loaded (`static/js/drawfile.js`, Issue #287)."""

from __future__ import annotations

import copy

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# A dialog's settings with a line of a statistic (Issue #313), kept as they are.
STAT_DIALOG = {"ticks": None, "format": None, "lines": [{"kind": "stat", "stat": "mean", "label": ""}]}

SETTINGS = {
    "zones": {
        "encoding": {
            "x": ["a"],
            "y": ["b", "e"],
            "color": "c",
            "symbol": "s",
            "row": None,
            "col": None,
            "wrap": "w",
            "elements": ["points", "smooth"],
        },
        "numeric": [["a", True], ["b", True], ["c", False], ["e", True], ["s", False], ["w", False]],
        "temporal": [["a", None], ["b", None], ["c", None], ["e", None], ["s", None], ["w", None]],
        "stashed": ["symbol", "wrap"],
    },
    "elements": {"chosen": ["points", "smooth"], "blocked": ["bar", "box"]},
    "options": {
        "colorBins": [10, 20],
        "smoothing": {"method": "ols_fixed", "intercept": 1.5, "coef": "pearson", "band": "confidence"},
        "histogram": {"axis": "x", "bins": 10, "stat": "ratio", "front": "hist", "kind": "hist", "multiple": "layer"},
        "bar": {"stat": "sum", "position": "stack", "error": "none", "labels": True},
        "shapeSize": 9,
        "lineWidth": 2,
        "lineAggregation": "mean",
        "showNullRows": {"color": True, "symbol": True, "row": True, "col": True, "wrap": True},
        "keepLevels": {"color": False, "symbol": True},
        "wrapCols": 3,
        "levelSizes": [["s", {"x": 12}], ["w", {"y": 4}]],
        "levelShapes": {"column": "s", "shapes": {"x": "square"}},
    },
    "axes": {
        "dialog": [["b", {"ticks": 5}], ["d", STAT_DIALOG]],
        "angles": [["x:a", 45], ["y:b", 30]],
        "logs": {"x": ["a"], "y": ["b"]},
        "reversed": {"x": [], "y": ["b", "e"]},
        "keepLevels": ["b", "w"],
    },
    "filters": [
        {"name": "a", "numeric": True, "range": [1, 2], "levels": [], "contains": "", "nulls": {}, "mode": "", "query": "", "order": "name", "stashed": False},
        {"name": "f", "numeric": False, "range": None, "levels": ["gone"], "contains": "", "nulls": {}, "mode": "", "query": "", "order": "name", "stashed": False},
    ],
}
COLUMNS = {
    "a": "numeric",
    "b": "numeric",
    "c": "categorical",
    "d": "numeric",
    "e": "numeric",
    "f": "categorical",
    "s": "categorical",
    "w": "categorical",
}


def run(page: Page, settings: dict, columns: dict, kinds: dict) -> dict:
    """Return `reconcile(settings, columns, kinds)` and the settings passed, after it."""
    return page.evaluate(
        """async ([settings, columns, kinds]) => {
          const m = await import("/static/js/drawfile.js");
          const result = m.reconcile(settings, columns, kinds);
          return { ...result, given: settings };
        }""",
        [settings, columns, kinds],
    )


def test_referenced_columns_are_every_place_of_the_settings(js_page: Page) -> None:
    """The zones (stashed too), filters, axes and legend settings name the columns, sorted once each."""
    names = js_page.evaluate(
        """async (settings) => (await import("/static/js/drawfile.js")).referencedColumns(settings)""",
        SETTINGS,
    )
    assert names == sorted(COLUMNS)


def test_columns_missing_or_of_another_kind_leave_every_place(js_page: Page) -> None:
    """A column the data lacks (c, f, s) or holds with another kind (b) leaves the zones, filters, axes and legend; the others stay."""
    kinds = {**COLUMNS, "b": "categorical", "c": None, "f": None, "s": None}
    result = run(js_page, SETTINGS, COLUMNS, kinds)
    assert result["given"] == SETTINGS
    assert result["dropped"] == ["b", "c", "f", "s"]
    got = result["settings"]
    zones = got["zones"]
    assert zones["encoding"] == {
        **SETTINGS["zones"]["encoding"],
        "y": ["e"],
        "color": None,
        "symbol": None,
    }
    assert zones["numeric"] == [["a", True], ["e", True], ["w", False]]
    assert zones["temporal"] == [["a", None], ["e", None], ["w", None]]
    # The stashed Symbol has no column left; the stashed Wrap keeps its own.
    assert zones["stashed"] == ["wrap"]
    assert [card["name"] for card in got["filters"]] == ["a"]
    assert got["axes"] == {
        "dialog": [["d", STAT_DIALOG]],
        "angles": [["x:a", 45]],
        "logs": {"x": ["a"], "y": []},
        "reversed": {"x": [], "y": ["e"]},
        "keepLevels": ["w"],
    }
    assert got["options"]["levelSizes"] == [["w", {"y": 4}]]
    assert got["options"]["levelShapes"] is None
    # The color column gone drops its bins; the wrap's number stays with its column.
    assert got["options"]["colorBins"] is None
    assert got["options"]["wrapCols"] == 3
    assert got["elements"] == SETTINGS["elements"]


def test_matching_columns_stay_as_they_are(js_page: Page) -> None:
    """With every column there with its kind, the settings come back unchanged, the statistic's line too."""
    result = run(js_page, SETTINGS, COLUMNS, COLUMNS)
    assert result == {"settings": SETTINGS, "dropped": [], "given": SETTINGS}


def test_the_bands_of_a_dialog_stay_as_they_are(js_page: Page) -> None:
    """A dialog's range, band of σ and band of quantiles (Issue #463) come back unchanged with their column."""
    bands = {
        "dtick": None,
        "lines": [
            {"type": "range", "value": [1.5, 2.5], "color": "#c00", "dash": "dash"},
            {"type": "sigma_band", "value": 3, "color": "#0c0", "dash": "dash"},
            {"type": "quantile_band", "value": [5, 95], "color": "#00c", "dash": "dash"},
        ],
    }
    settings = copy.deepcopy(SETTINGS)
    settings["axes"]["dialog"] = [["b", bands]]
    result = run(js_page, settings, COLUMNS, COLUMNS)
    assert result["settings"]["axes"]["dialog"] == [["b", bands]]
    assert result["dropped"] == []


def test_a_wrap_column_taken_out_drops_its_number_and_its_stash(js_page: Page) -> None:
    """The wrap's number to a row goes with its column, as removing the chip by hand does."""
    result = run(js_page, SETTINGS, COLUMNS, {**COLUMNS, "w": "numeric"})
    got = result["settings"]
    assert result["dropped"] == ["w"]
    assert got["zones"]["encoding"]["wrap"] is None
    assert got["zones"]["stashed"] == ["symbol"]
    assert got["options"]["wrapCols"] is None
    assert got["options"]["colorBins"] == [10, 20]


def test_the_elements_follow_the_axis_columns_left(js_page: Page) -> None:
    """Without a numeric y left, the smoothing lines are turned off and the points drawn, as the icons do."""
    settings = copy.deepcopy(SETTINGS)
    settings["zones"]["encoding"]["y"] = ["b", "c"]
    result = run(js_page, settings, COLUMNS, {**COLUMNS, "b": None})
    got = result["settings"]
    assert got["zones"]["encoding"]["y"] == ["c"]
    assert got["zones"]["encoding"]["elements"] == ["points"]
    assert got["elements"] == {"chosen": ["points"], "blocked": ["bar", "box", "line", "smooth"]}


def test_x_alone_draws_the_histograms_and_keeps_the_elements_chosen(js_page: Page) -> None:
    """With no y column left, the figure of X alone draws the histograms alone and keeps the elements chosen, as the icons do (Issue #460)."""
    settings = copy.deepcopy(SETTINGS)
    settings["zones"]["encoding"]["y"] = ["b"]
    result = run(js_page, settings, COLUMNS, {**COLUMNS, "b": None})
    got = result["settings"]
    assert got["zones"]["encoding"]["y"] == []
    assert got["zones"]["encoding"]["elements"] == ["hist"]
    assert got["elements"] == {"chosen": ["points", "smooth"], "blocked": ["bar", "box", "line", "smooth"]}


def test_the_histograms_follow_the_axis_columns_left(js_page: Page) -> None:
    """The histograms stay with an x column, a y column of any kind beside it or none."""
    settings = copy.deepcopy(SETTINGS)
    settings["zones"]["encoding"]["elements"] = ["hist"]
    settings["elements"] = {"chosen": ["hist"], "blocked": ["box"]}
    # A categorical y left: the histograms stay.
    settings["zones"]["encoding"]["y"] = ["b", "c"]
    got = run(js_page, settings, COLUMNS, {**COLUMNS, "b": None})["settings"]
    assert got["zones"]["encoding"]["y"] == ["c"]
    assert got["zones"]["encoding"]["elements"] == ["hist"]
    assert "hist" not in got["elements"]["blocked"]
    # No y left: the figure of X alone draws them.
    settings["zones"]["encoding"]["y"] = ["b"]
    got = run(js_page, settings, COLUMNS, {**COLUMNS, "b": None})["settings"]
    assert got["zones"]["encoding"]["elements"] == ["hist"]
    assert got["elements"]["chosen"] == ["hist"]
    assert "hist" not in got["elements"]["blocked"]
    # No x left: they are turned off and blocked, and the points drawn.
    settings["zones"]["encoding"]["y"] = ["b"]
    got = run(js_page, settings, COLUMNS, {**COLUMNS, "a": None})["settings"]
    assert got["zones"]["encoding"]["x"] == []
    assert got["zones"]["encoding"]["elements"] == ["points"]
    assert got["elements"]["chosen"] == ["points"]
    assert "hist" in got["elements"]["blocked"]


@pytest.mark.parametrize(
    ("logs", "kind", "allowed"),
    [
        (["b"], None, True),
        (["b", "e"], None, False),
        (["b"], "duration", True),
        (["b"], "date", False),
        (["b"], "datetime", False),
        (["b"], "time", False),
    ],
    ids=["one-linear", "all-log", "duration", "date", "datetime", "time"],
)
def test_the_bar_charts_follow_the_logs_and_kinds_of_y(js_page: Page, logs: list, kind: str | None, allowed: bool) -> None:
    """The bar charts stay with a y column of numbers or durations on a linear axis beside a categorical x, as the icons let them (Issue #652)."""
    settings = copy.deepcopy(SETTINGS)
    settings["zones"]["encoding"]["x"] = ["w"]
    settings["zones"]["encoding"]["elements"] = ["bar"]
    settings["zones"]["temporal"] = [[name, kind if name == "e" else None] for name, _ in settings["zones"]["temporal"]]
    settings["elements"] = {"chosen": ["bar"], "blocked": []}
    settings["axes"]["logs"] = {"x": [], "y": logs}
    # The column d, of the axis dialog alone, taken out lets the elements be judged.
    got = run(js_page, settings, COLUMNS, {**COLUMNS, "d": None})["settings"]
    assert got["zones"]["encoding"]["elements"] == (["bar"] if allowed else ["points"])
    assert ("bar" in got["elements"]["blocked"]) is not allowed


@pytest.mark.parametrize("position", ["dodge", "stack", "fill"])
def test_the_bars_placement_is_kept_while_the_graph_draws_bars_alone(js_page: Page, position: str) -> None:
    """A placement of the bars stays as the file has it while the graph left draws bar charts alone (Issue #653)."""
    settings = copy.deepcopy(SETTINGS)
    settings["zones"]["encoding"].update({"x": ["w"], "y": ["b"], "elements": ["bar"]})
    settings["elements"] = {"chosen": ["bar"], "blocked": []}
    settings["axes"]["logs"] = {"x": [], "y": []}
    settings["options"]["bar"] = {"stat": "count", "position": position, "error": "none", "labels": False}
    # The column d, of the axis dialog alone, taken out lets the settings be judged.
    got = run(js_page, settings, COLUMNS, {**COLUMNS, "d": None})["settings"]
    assert got["options"]["bar"] == {"stat": "count", "position": position, "error": "none", "labels": False}


@pytest.mark.parametrize("error", ["se", "sd", "ci95"])
def test_the_error_bars_are_kept_as_the_file_has_them(js_page: Page, error: str) -> None:
    """The error bars of the bars of the mean stay as the file has them (Issue #657)."""
    settings = copy.deepcopy(SETTINGS)
    settings["zones"]["encoding"].update({"x": ["w"], "y": ["b"], "elements": ["points", "bar"]})
    settings["elements"] = {"chosen": ["points", "bar"], "blocked": []}
    settings["axes"]["logs"] = {"x": [], "y": []}
    settings["options"]["bar"] = {"stat": "mean", "position": "dodge", "error": error, "labels": False}
    got = run(js_page, settings, COLUMNS, {**COLUMNS, "d": None})["settings"]
    assert got["options"]["bar"] == {"stat": "mean", "position": "dodge", "error": error, "labels": False}


@pytest.mark.parametrize("labels", [True, False])
def test_the_value_labels_are_kept_as_the_file_has_them(js_page: Page, labels: bool) -> None:
    """The value labels of the bars stay as the file has them (Issue #658)."""
    settings = copy.deepcopy(SETTINGS)
    settings["zones"]["encoding"].update({"x": ["w"], "y": ["b"], "elements": ["bar"]})
    settings["elements"] = {"chosen": ["bar"], "blocked": []}
    settings["axes"]["logs"] = {"x": [], "y": []}
    settings["options"]["bar"] = {"stat": "sum", "position": "stack", "error": "none", "labels": labels}
    got = run(js_page, settings, COLUMNS, {**COLUMNS, "d": None})["settings"]
    assert got["options"]["bar"] == {"stat": "sum", "position": "stack", "error": "none", "labels": labels}


def test_bars_stacked_to_100_percent_are_stacked_when_the_graph_left_draws_other_elements(js_page: Page) -> None:
    """Bars stacked to 100 % are stacked when the graph left no longer draws bar charts alone, as an edit by hand does (Issue #653)."""
    settings = copy.deepcopy(SETTINGS)
    settings["zones"]["encoding"].update({"x": ["w"], "y": ["b"], "elements": ["bar"]})
    settings["elements"] = {"chosen": ["bar"], "blocked": []}
    settings["axes"]["logs"] = {"x": [], "y": []}
    settings["options"]["bar"] = {"stat": "sum", "position": "fill", "error": "none", "labels": False}
    # Without a y column, the figure of X alone draws its histograms.
    got = run(js_page, settings, COLUMNS, {**COLUMNS, "b": None})["settings"]
    assert got["zones"]["encoding"]["elements"] == ["hist"]
    assert got["options"]["bar"] == {"stat": "sum", "position": "stack", "error": "none", "labels": False}


def test_a_column_the_file_does_not_list_is_taken_out(js_page: Page) -> None:
    """A column the settings name but the file lists no kind of is taken as not matching."""
    columns = {name: kind for name, kind in COLUMNS.items() if name != "d"}
    result = run(js_page, SETTINGS, columns, COLUMNS)
    assert result["dropped"] == ["d"]
    assert result["settings"]["axes"]["dialog"] == [["b", {"ticks": 5}]]


def test_the_warning_lists_the_columns(js_page: Page) -> None:
    """The warning of the columns left out lists them."""
    result = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/drawfile.js");
          return [
            m.droppedText(["a", "b"]),
          ];
        }"""
    )
    assert result == [
        "Removed the columns of the drawing settings that the data lacks or holds as another kind: a, b",
    ]


# A card of a filter by an expression reading x and y (Issue #633).
EXPRESSION_CARD = {"id": "e1", "expr": 'pl.col("x") > pl.col("y")', "columns": ["x", "y"], "stashed": False}


def test_a_card_of_an_expression_refers_to_its_columns_and_leaves_with_one(js_page: Page) -> None:
    """The columns an expression reads are referred to; one of them missing or of another kind takes the card out, as a column card's own column does; with both there, it stays."""
    settings = copy.deepcopy(SETTINGS)
    settings["filters"].append(EXPRESSION_CARD)
    columns = {**COLUMNS, "x": "numeric", "y": "categorical"}
    names = js_page.evaluate(
        """async (settings) => (await import("/static/js/drawfile.js")).referencedColumns(settings)""",
        settings,
    )
    assert names == sorted(columns)
    kept = run(js_page, settings, columns, columns)
    assert kept["settings"]["filters"][-1] == EXPRESSION_CARD
    for kinds in ({**columns, "y": None}, {**columns, "x": "categorical"}):
        result = run(js_page, settings, columns, kinds)
        assert [card.get("name", card.get("id")) for card in result["settings"]["filters"]] == ["a", "f"]


def test_the_removal_of_a_flag_an_expression_reads_names_the_local_filter(js_page: Page) -> None:
    """A flag column read by an expression card is used by the local filter (the confirmation of its removal names it)."""
    settings = copy.deepcopy(SETTINGS)
    settings["filters"] = [EXPRESSION_CARD]
    places = js_page.evaluate(
        """async (settings) => (await import("/static/js/flagdialog.js")).flagPlaces(settings, "y")""",
        settings,
    )
    assert places == ["Local filter"]
