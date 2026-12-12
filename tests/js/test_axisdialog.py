"""JS: axisdialog.js checks the fields of an axis's dialog and turns its settings into plotly's attributes."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterator

import pytest
from playwright.sync_api import Locator, Page, expect

from tests.js.test_keys import press_conversion_enters, press_plain_enter

pytestmark = pytest.mark.js

DAY_MS = 86_400_000
UNITS = ["millisecond", "second", "minute", "hour", "day", "week"]
DIGITS_ERROR = "Enter an integer from 0 to 15"
ANGLE_ERROR = "Enter an integer from −90 to 90"
COUNT_ERROR = "Enter a positive integer"
LINE = {"type": "value", "color": "#000000", "dash": "dash"}

# Opens the dialog with `args` (the settings over empty ones) and records
# each apply in `window.applied` as {settings, range, angle}.
OPEN = """async (args) => {
  const m = await import("/static/js/axisdialog.js");
  window.applied = [];
  m.openAxisDialog({
    title: "X axis: c",
    ...args,
    settings: { ...m.emptySettings(), ...(args.settings ?? {}) },
    onApply: (settings, range, angle) => window.applied.push({ settings, range, angle }),
  });
}"""

# Calls the functions of axisdialog.js named in `calls`, `[name, ...args]`.
CALL = """async (calls) => {
  const m = await import("/static/js/axisdialog.js");
  return calls.map(([name, ...args]) => m[name](...args));
}"""


# Closes the dialogs and removes them at once (their "close" event, which
# removes them, comes later).
CLOSE = "() => document.querySelectorAll('dialog.axis-dialog').forEach((d) => { d.close(); d.remove(); })"


def at_ms(text: str) -> float:
    """Return a naive datetime written as text as milliseconds since the epoch."""
    at = dt.datetime.fromisoformat(text)
    return (at - dt.datetime(1970, 1, 1)) // dt.timedelta(microseconds=1) / 1000  # noqa: DTZ001


def meta(**axes: dict) -> dict:
    """Return a result of one panel (or of the panels given) with an x and a y column, numeric and linear unless `axes` says otherwise."""
    out = {
        "panels": [{"xaxis": "x", "yaxis": "y", "x": 0, "y": 0}],
        "x_columns": ["a"],
        "y_columns": ["b"],
        "x_numeric": [True],
        "y_numeric": [True],
        "x_log": [False],
        "y_log": [False],
        "temporal": {},
        "axis_levels": {},
        "one_band": False,
    }
    return {**out, **axes}


@pytest.fixture
def page(js_page: Page) -> Iterator[Page]:
    """Return the shared page, closing the dialog a test leaves open."""
    yield js_page
    js_page.evaluate(CLOSE)


def open_dialog(page: Page, **args: object) -> Locator:
    """Open the dialog with `args` and return it."""
    page.evaluate(OPEN, args)
    dialog = page.locator("dialog.axis-dialog")
    expect(dialog).to_be_visible()
    return dialog


def applied(page: Page) -> list[dict]:
    """Return what the dialog applied, in order."""
    return page.evaluate("window.applied")


def call(page: Page, *calls: list) -> list:
    """Return the results of the calls of axisdialog.js."""
    return page.evaluate(CALL, [list(c) for c in calls])


# ---- numeric axes: the fields, the format of the labels, the angle ----


def test_wrong_numeric_fields_tell_why(page: Page) -> None:
    """An end that is no number, a maximum not above the minimum, a wrong interval or split each have their reason; a line takes a number."""
    base = {"min": "0", "max": "1", "dtick": "", "minor": ""}
    cases = [
        ({"min": "3", "max": "2", "dtick": "-1", "minor": "5"},
         {"max": "Make it greater than the minimum", "dtick": "Make it greater than 0"}),
        ({"min": "", "max": "a"}, {"min": "Enter a number", "max": "Enter a number"}),
        ({"dtick": "abc"}, {"dtick": "Enter a number"}),
        ({"dtick": "0"}, {"dtick": "Make it greater than 0"}),
        ({"dtick": "1", "minor": "1"}, {"minor": "Enter an integer from 2 to 100"}),
        ({"dtick": "1", "minor": "101"}, {"minor": "Enter an integer from 2 to 100"}),
        ({"dtick": "1", "minor": "2.5"}, {"minor": "Enter an integer from 2 to 100"}),
        ({"minor": "2"}, {"minor": "Only with an interval set"}),
        (
            {"min": "3", "max": "2", "dtick": "abc", "minor": "1", "format": "fixed", "digits": "-1"},
            {
                "max": "Make it greater than the minimum",
                "dtick": "Enter a number",
                "minor": "Enter an integer from 2 to 100",
                "digits": DIGITS_ERROR,
            },
        ),
    ]
    results = call(page, *[["readFields", {**base, **fields}] for fields, _ in cases])
    assert results == [{"errors": errors} for _, errors in cases]
    (good,) = call(page, ["readFields", {**base, "min": "-1", "dtick": "0.5", "minor": "5"}])
    assert good == {
        "range": [-1, 1], "dtick": 0.5, "unit": None, "minor": 5,
        "format": "auto", "digits": None, "separators": False,
    }

    dialog = open_dialog(page, range=[0, 1])
    dialog.locator("input[name=line]").fill("a")
    dialog.get_by_role("button", name="Add").click()
    expect(dialog.locator("input[name=line] ~ .axis-dialog-error")).to_have_text(
        "Enter a number"
    )
    expect(dialog.locator(".axis-dialog-line")).to_have_count(0)


def test_each_format_uses_only_its_fields(page: Page) -> None:
    """Automatic uses the separators, decimal both, exponent the digits, percent both; a field not used is disabled but keeps what was typed."""
    dialog = open_dialog(page, range=[0, 1])
    form = dialog.locator("select[name=format]")
    digits = dialog.locator("input[name=digits]")
    separators = dialog.locator("input[name=separators]")
    expect(form).to_have_value("auto")
    expect(digits).to_have_value("2")
    expect(digits).to_be_disabled()
    expect(separators).not_to_be_checked()
    expect(separators).to_be_enabled()
    form.select_option("fixed")
    digits.fill("0")
    separators.check()
    form.select_option("exponent")
    expect(digits).to_be_enabled()
    expect(separators).to_be_disabled()
    form.select_option("percent")
    expect(separators).to_be_enabled()
    expect(separators).to_be_checked()
    expect(digits).to_have_value("0")


def test_wrong_digits_apply_nothing(page: Page) -> None:
    """Digits outside 0 to 15 are refused with the other fields; a format that does not use them does not check them."""
    base = {"min": "0", "max": "1", "dtick": "5000", "minor": ""}
    results = call(
        page,
        *[["readFields", {**base, "format": "exponent", "digits": d}]
          for d in ["16", "", "1.5", "-1", "a"]],
        ["readFields", {**base, "format": "auto", "digits": "a"}],
    )
    assert results[:-1] == [{"errors": {"digits": DIGITS_ERROR}}] * 5
    assert "errors" not in results[-1]

    dialog = open_dialog(page, range=[0, 1])
    dialog.locator("select[name=format]").select_option("exponent")
    dialog.locator("input[name=digits]").fill("16")
    dialog.locator("input[name=dtick]").fill("5000")
    dialog.get_by_role("button", name="OK").click()
    error = dialog.locator("input[name=digits] ~ .axis-dialog-error")
    expect(error).to_have_text(DIGITS_ERROR)
    expect(dialog).to_be_visible()
    assert applied(page) == []
    # A disabled field is not checked: its error goes.
    dialog.locator("select[name=format]").select_option("auto")
    expect(error).to_have_text("")


def test_the_formats_turn_into_plotly_attributes(page: Page) -> None:
    """Each format is a d3-format of its digits and separators; automatic keeps plotly's labels, with separators when asked."""
    results = call(
        page,
        ["formatAttributes", {"format": "fixed", "digits": 0, "separators": True}],
        ["formatAttributes", {"format": "exponent", "digits": 2, "separators": False}],
        ["formatAttributes", {"format": "percent", "digits": 2, "separators": True}],
        ["formatAttributes", {"format": "auto", "digits": None, "separators": True}],
        ["formatAttributes", {"format": "auto", "digits": None, "separators": False}],
        ["readFields", {"min": "0", "max": "1", "dtick": "", "minor": "",
                        "format": "fixed", "digits": " 0 ", "separators": True}],
        ["readFields", {"min": "0", "max": "1", "dtick": "", "minor": "",
                        "format": "exponent", "digits": "2", "separators": True}],
    )
    assert results[:5] == [
        {"tickformat": ",.0f", "separatethousands": None},
        {"tickformat": ".2e", "separatethousands": None},
        {"tickformat": ",.2%", "separatethousands": None},
        {"tickformat": None, "separatethousands": True},
        {"tickformat": None, "separatethousands": None},
    ]
    assert (results[5]["format"], results[5]["digits"], results[5]["separators"]) == ("fixed", 0, True)
    # Exponent has no separators.
    assert (results[6]["format"], results[6]["digits"], results[6]["separators"]) == ("exponent", 2, False)


def test_the_applied_format_opens_again(page: Page) -> None:
    """The dialog opens with the format, digits and separators applied."""
    dialog = open_dialog(
        page, range=[0, 1], settings={"format": "percent", "digits": 3, "separators": True}
    )
    expect(dialog.locator("select[name=format]")).to_have_value("percent")
    expect(dialog.locator("input[name=digits]")).to_have_value("3")
    expect(dialog.locator("input[name=separators]")).to_be_checked()


def test_wrong_angles_are_refused(page: Page) -> None:
    """−91, 91, a fraction, text, full-width digits, two signs and an exponent are refused; the bounds, a sign, spaces and an empty field are taken."""
    wrong = ["-91", "91", "22.5", "abc", "４５", "+-4", "1e1"]
    good = {" +90 ": 90, "-90": -90, "0": 0, "-0": 0, "": None, " ": None}
    results = call(page, *[["readAngle", text] for text in [*wrong, *good]])
    assert results[: len(wrong)] == [{"error": ANGLE_ERROR}] * len(wrong)
    assert results[len(wrong) :] == [{"value": v} for v in good.values()]


def test_a_log_axis_has_no_angle_until_linear(page: Page) -> None:
    """A numeric axis on a log scale opens no dialog and draws plotly's labels; linear again, its angle is drawn."""
    log = meta(y_numeric=[False], y_log=[True])
    linear = meta()
    angle = "(role) => (role === 'y' ? 45 : null)"
    kinds, layouts = page.evaluate(
        f"""async ([log, linear]) => {{
          const m = await import("/static/js/axisdialog.js");
          const none = () => undefined;
          return [
            [m.dialogKind(log, "y", 0), m.hasAngle(log, "y", 0),
             m.dialogKind(linear, "y", 0), m.hasAngle(linear, "y", 0)],
            [m.decorate({{}}, log, none, {angle}), m.decorate({{}}, linear, none, {angle})],
          ];
        }}""",
        [log, linear],
    )
    assert kinds == [None, False, "number", True]
    assert "tickangle" not in layouts[0].get("yaxis", {})
    assert layouts[1]["yaxis"] == {"tickangle": 45}


def test_temporal_axes_and_the_one_band_have_no_angle(page: Page) -> None:
    """A temporal axis's dialog has no angle; the one band of an empty X opens no dialog; a categorical axis takes the angle alone."""
    temporal = meta(x_numeric=[False], temporal={"a": "datetime"})
    band = meta(x_numeric=[False], one_band=True, axis_levels={"a": ["p", "q"]})
    category = meta(x_numeric=[False], axis_levels={"a": ["p", "q"]})
    results = page.evaluate(
        """async (metas) => {
          const m = await import("/static/js/axisdialog.js");
          return metas.map((meta) => [m.dialogKind(meta, "x", 0), m.hasAngle(meta, "x", 0)]);
        }""",
        [temporal, band, category],
    )
    assert results == [["datetime", False], [None, False], ["category", True]]
    dialog = open_dialog(page, kind="datetime", range=[0, DAY_MS])
    expect(dialog.locator("input[name=angle]")).to_have_count(0)


# ---- temporal axes ----

# For each kind of temporal axis: the ends and the reference line typed, the
# range and the line's position they stand for, the text of the line in the
# list, and the shape of the text of the ends written when the dialog opens.
CASES = {
    "datetime": (
        "2026-10-31 01:00:00.123456",
        "2026-10-31T02:00:00.5",
        "2026-10-31 01:30:00.25",
        [at_ms("2026-10-31 01:00:00.123456"), at_ms("2026-10-31 02:00:00.500000")],
        at_ms("2026-10-31 01:30:00.250000"),
        "2026-10-31 01:30:00.25",
        r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d{1,6})?",
    ),
    "date": (
        "2026-11-01 12:30",
        "2026-11-03",
        "2026-11-02",
        [at_ms("2026-11-01 12:30"), at_ms("2026-11-03 00:00")],
        at_ms("2026-11-02 00:00"),
        "2026-11-02",
        r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2}:\d{2}(\.\d{1,6})?)?",
    ),
    "time": (
        "-00:01:00",
        "24:01:00",
        "12:00",
        [-60_000, DAY_MS + 60_000],
        12 * 3_600_000,
        "12:00:00",
        r"-?\d{2,}:\d{2}:\d{2}(\.\d{1,6})?",
    ),
    "duration": (
        "-5",
        "100.5",
        "-0.25",
        [-5, 100.5],
        -0.25,
        "-0.25",
        r"-?\d+(\.\d+)?(e[+-]\d+)?",
    ),
}
# A range shown when the dialog opens, for each kind.
SHOWN = {
    "datetime": [at_ms("2026-10-31 00:00:00.000001"), at_ms("2026-10-31 16:39:00.000999")],
    "date": [at_ms("2026-10-31 00:00"), at_ms("2029-07-26 12:00")],
    "time": [-1_234.5, DAY_MS - 0.25],
    "duration": [-49.95, 1048.95],
}


@pytest.mark.parametrize("kind", list(CASES))
def test_a_temporal_axis_sets_its_range_and_reference_lines(page: Page, kind: str) -> None:
    """The dialog opens at the range shown in its kind's text; left alone it applies the very range, and the range and line typed land on their values."""
    low, high, line, expected, at, listed, shape = CASES[kind]
    dialog = open_dialog(page, kind=kind, range=SHOWN[kind])
    for name in ["min", "max"]:
        assert re.fullmatch(shape, dialog.locator(f"input[name={name}]").input_value())
    # The ends' units, then the unit of a reference line's value.
    if kind == "duration":
        expect(dialog.locator(".axis-dialog-unit")).to_have_text(["s", "s", "s"])
    else:
        expect(dialog.locator(".axis-dialog-unit")).to_have_text([""])
    dialog.get_by_role("button", name="Apply").click()
    assert applied(page)[0]["range"] == SHOWN[kind]

    dialog.locator("input[name=min]").fill(low)
    dialog.locator("input[name=max]").fill(high)
    dialog.locator("input[name=line]").fill(line)
    dialog.get_by_role("button", name="Add").click()
    expect(dialog.locator(".axis-dialog-line-value")).to_have_text([listed])
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_have_count(0)
    last = applied(page)[-1]
    assert last["range"] == pytest.approx(expected, abs=1e-3)
    assert last["settings"]["lines"] == [{"value": pytest.approx(at, abs=1e-3), **LINE}]
    assert last["angle"] is None


def test_wrong_fields_of_a_temporal_axis_tell_why(page: Page) -> None:
    """Dates that do not exist, wrong times, empty ends, a minimum not below the maximum, wrong intervals and splits are each refused beside their field."""
    cases = [
        (("2026-02-30", "2026-10-31 24:00", "0", "5"),
         {"min": "The date does not exist", "max": "The time is not valid", "dtick": "Make it greater than 0"}),
        (("", "2026-10-31 12:00Z", "abc", "11"),
         {"min": "Enter a value", "max": "A time zone is not allowed",
          "dtick": "Enter a number", "minor": "Enter an integer from 2 to 10"}),
        (("2026-10-31 12:00", "2026-10-31 12:00:00.0", "", "2"),
         {"max": "Make it greater than the minimum", "minor": "Only with an interval set"}),
        (("2026-10-31 12:61", "2026-10-31", "1", "1"),
         {"min": "The time is not valid", "minor": "Enter an integer from 2 to 10"}),
        (("2026-10-31 12:61", "2026-10-31", "1", "1.5"),
         {"min": "The time is not valid", "minor": "Enter an integer from 2 to 10"}),
    ]
    fields = [
        {"kind": "datetime", "min": a, "max": b, "dtick": c, "minor": d, "unit": "minute"}
        for (a, b, c, d), _ in cases
    ]
    results = call(page, *[["readFields", f] for f in fields])
    assert results == [{"errors": errors} for _, errors in cases]

    # A huge time, as an end and as a line.
    dialog = open_dialog(page, kind="time", range=[0, DAY_MS])
    errors = dialog.locator(".axis-dialog-error")
    for text in ["9" * 309 + ":00", "100000000000000:00", "-100000000000000:00"]:
        dialog.locator("input[name=max]").fill(text)
        dialog.get_by_role("button", name="OK").click()
        expect(errors.nth(1)).to_have_text("The duration is too large")
        dialog.locator("input[name=line]").fill(text)
        dialog.get_by_role("button", name="Add").click()
        expect(dialog.locator("input[name=line] ~ .axis-dialog-error")).to_have_text(
            "The duration is too large"
        )
    expect(dialog.locator(".axis-dialog-line")).to_have_count(0)
    assert applied(page) == []


def test_a_range_left_as_written_is_the_very_range(page: Page) -> None:
    """Applied as written, the range of a zoom within milliseconds is the same doubles, not their text rounded to the microsecond."""
    start = at_ms("2026-10-31 00:00") + 333.000123
    shown = [start, start + 3.0004567]
    dialog = open_dialog(page, kind="datetime", range=shown)
    dialog.get_by_role("button", name="OK").click()
    assert applied(page)[0]["range"] == shown


def test_temporal_ticks_and_their_minor_splits(page: Page) -> None:
    """Fixed intervals of a unit start at midnight (0 seconds of a duration), split by the minor parts; a week is 7 days; a unit alone keeps plotly's ticks."""
    auto = {"tickmode": None, "tick0": None, "dtick": None, "minor": None}
    midnight = "1970-01-01 00:00:00"
    results = call(
        page,
        *[["tickAttributes", {"dtick": 15, "unit": "minute", "minor": parts}, "time"]
          for parts in [3, 2, 10]],
        ["tickAttributes", {"dtick": 1, "unit": "week", "minor": None}, "time"],
        ["tickAttributes", {"dtick": 100, "unit": "second", "minor": 4}, "duration"],
        ["tickAttributes", {"dtick": None, "unit": "hour", "minor": None}, "time"],
        ["readFields", {"kind": "time", "min": "0:00", "max": "1:00", "dtick": "",
                        "unit": "hour", "minor": ""}],
    )
    for parts, attributes in zip([3, 2, 10], results[:3], strict=True):
        assert attributes == {
            "tickmode": "linear", "tick0": midnight, "dtick": 900_000,
            "minor": {"tick0": midnight, "dtick": 900_000 / parts, "showgrid": True},
        }
    assert results[3] == {"tickmode": "linear", "tick0": midnight, "dtick": 7 * DAY_MS, "minor": None}
    assert results[4] == {
        "tickmode": "linear", "tick0": 0, "dtick": 100,
        "minor": {"tick0": 0, "dtick": 25, "showgrid": True},
    }
    assert results[5] == auto
    # A unit without an interval is not kept.
    assert (results[6]["dtick"], results[6]["unit"]) == (None, None)


def test_temporal_ticks_and_lines_draw_on_every_panel(page: Page) -> None:
    """The ticks and lines of a column draw on every panel of it; cleared, every panel is plotly's own again."""
    facets = meta(
        panels=[
            {"xaxis": "x", "yaxis": "y", "x": 0, "y": 0},
            {"xaxis": "x2", "yaxis": "y2", "x": 0, "y": 0},
        ],
        x_columns=["clock"],
        x_numeric=[False],
        temporal={"clock": "time"},
    )
    noon = 12 * 3_600_000
    settings = {
        "dtick": 1, "unit": "week", "minor": None, "lines": [{"value": noon, **LINE}],
        "format": "auto", "digits": None, "separators": False,
    }
    drawn, cleared = page.evaluate(
        """async ([meta, settings]) => {
          const m = await import("/static/js/axisdialog.js");
          const of = (s) => (column) => (column === "clock" ? s : undefined);
          return [m.decorate({}, meta, of(settings)), m.decorationUpdate(meta, of(m.emptySettings()))];
        }""",
        [facets, settings],
    )
    for key in ["xaxis", "xaxis2"]:
        assert drawn[key] == {"tickmode": "linear", "tick0": "1970-01-01 00:00:00", "dtick": 7 * DAY_MS}
    assert "yaxis" not in drawn
    assert [(s["xref"], s["yref"], s["x0"], s["line"]["dash"]) for s in drawn["shapes"]] == [
        ("x", "y domain", "1970-01-01 12:00:00", "dash"),
        ("x2", "y2 domain", "1970-01-01 12:00:00", "dash"),
    ]
    assert cleared["shapes"] == []
    for key in ["xaxis", "xaxis2"]:
        assert cleared[f"{key}.tickmode"] is None
        assert cleared[f"{key}.dtick"] is None

    # Opened again, the dialog shows the interval, its unit and the line.
    dialog = open_dialog(page, kind="time", range=[0, DAY_MS], settings=settings)
    expect(dialog.locator("input[name=dtick]")).to_have_value("1")
    expect(dialog.locator("select[name=unit]")).to_have_value("week")
    expect(dialog.locator(".axis-dialog-line-value")).to_have_text(["12:00:00"])


@pytest.mark.parametrize(
    ("kind", "drawn", "unit"),
    [
        ("datetime", 5_000, "second"),
        ("datetime", 500, "millisecond"),
        ("datetime", 0.5, "millisecond"),
        ("datetime", DAY_MS, "day"),
        ("datetime", 2 * DAY_MS, "day"),
        ("datetime", 7 * DAY_MS, "week"),
        ("datetime", "M3", "month"),
        ("date", "M12", "year"),
        ("date", "M24", "year"),
        ("date", "M18", "month"),
        ("time", "M3", "week"),
        ("duration", 20, "second"),
        ("duration", 0.5, "millisecond"),
        ("duration", 7200, "hour"),
        ("date", None, "day"),
        ("datetime", None, "second"),
        ("duration", 0, "second"),
    ],
)
def test_the_unit_of_an_automatic_interval_follows_the_ticks_drawn(
    page: Page, kind: str, drawn: float | str | None, unit: str
) -> None:
    """Without an interval set, the unit picked is the largest up to plotly's ticks: seconds of a duration, months or years of "M<n>"; without ticks, a day or a second."""
    assert call(page, ["drawnUnit", kind, drawn]) == [unit]


@pytest.mark.parametrize(
    ("drawn", "picked"), [("M3", "month"), ("M12", "year"), ("M24", "year")]
)
def test_automatic_calendar_ticks_pick_their_unit(page: Page, drawn: str, picked: str) -> None:
    """Plotly's own ticks of months or years pick that unit with an empty interval and the check off; a unit alone keeps them automatic."""
    dialog = open_dialog(page, kind="date", range=[0, 3_000 * DAY_MS], drawn=drawn)
    expect(dialog.locator("input[name=dtick]")).to_have_value("")
    expect(dialog.locator("select[name=unit]")).to_have_value(picked)
    expect(dialog.locator("input[name=calendar-minor]")).to_be_disabled()
    dialog.locator("select[name=unit]").select_option("month" if picked == "year" else "year")
    dialog.get_by_role("button", name="OK").click()
    settings = applied(page)[0]["settings"]
    assert (settings["dtick"], settings["unit"], settings["minor"]) == (None, None, None)


def test_a_log_duration_draws_none_of_its_settings(page: Page) -> None:
    """A duration on a log axis has no dialog and draws neither its ticks nor its lines; linear again, it draws them."""
    log = meta(y_columns=["took"], y_numeric=[False], y_log=[True], temporal={"took": "duration"})
    linear = {**log, "y_log": [False]}
    settings = {
        "dtick": 100, "unit": "second", "minor": None, "lines": [{"value": 500, **LINE}],
        "format": "auto", "digits": None, "separators": False,
    }
    results = page.evaluate(
        """async ([log, linear, settings]) => {
          const m = await import("/static/js/axisdialog.js");
          const of = (column) => (column === "took" ? settings : undefined);
          return [m.dialogKind(log, "y", 0), m.decorate({}, log, of),
                  m.dialogKind(linear, "y", 0), m.decorate({}, linear, of)];
        }""",
        [log, linear, settings],
    )
    assert results[0] is None
    assert results[1] == {}
    assert results[2] == "duration"
    assert results[3]["yaxis"]["dtick"] == 100
    assert [s["y0"] for s in results[3]["shapes"]] == [500]


def test_calendar_ticks_of_a_date_axis_follow_the_months(page: Page) -> None:
    """A calendar interval is plotly's "M<n>" from 1970-01-01, its minor ticks one unit each; another kind of axis keeps plotly's ticks."""
    midnight = "1970-01-01 00:00:00"
    results = call(
        page,
        ["tickAttributes", {"dtick": 5, "unit": "month", "minor": 5}, "date"],
        ["tickAttributes", {"dtick": 2, "unit": "year", "minor": None}, "datetime"],
        ["tickAttributes", {"dtick": 3, "unit": "year", "minor": 3}, "datetime"],
        ["tickAttributes", {"dtick": 5, "unit": "month", "minor": 5}, "time"],
        ["readFields", {"kind": "date", "min": "2026-01-01", "max": "2027-01-01",
                        "dtick": " 5 ", "unit": "month", "minor": "abc", "calendarMinor": True}],
    )
    assert results[0] == {
        "tickmode": "linear", "tick0": midnight, "dtick": "M5",
        "minor": {"tick0": midnight, "dtick": "M1", "showgrid": True},
    }
    assert results[1] == {"tickmode": "linear", "tick0": midnight, "dtick": "M24", "minor": None}
    assert results[2]["minor"] == {"tick0": midnight, "dtick": "M12", "showgrid": True}
    assert results[3] == {"tickmode": None, "tick0": None, "dtick": None, "minor": None}
    # The field of the minor splits is not read with a calendar unit.
    assert (results[4]["dtick"], results[4]["unit"], results[4]["minor"]) == (5, "month", 5)

    dialog = open_dialog(page, kind="date", range=[0, 3_000 * DAY_MS])
    units = dialog.locator("select[name=unit] option").evaluate_all(
        "(options) => options.map((o) => o.value)"
    )
    assert units == [*UNITS, "month", "year"]
    dialog.locator("input[name=dtick]").fill("5")
    dialog.locator("select[name=unit]").select_option("month")
    expect(dialog.locator("input[name=minor]")).to_be_hidden()
    row = dialog.locator(".axis-dialog-check:has([name=calendar-minor])")
    expect(row).to_have_text("Show a minor tick every month")
    expect(dialog.locator("input[name=calendar-minor]")).not_to_be_checked()
    dialog.locator("select[name=unit]").select_option("year")
    expect(row).to_have_text("Show a minor tick every year")


def test_wrong_calendar_intervals_and_the_minor_check(page: Page) -> None:  # noqa: PLR0915
    """A calendar interval takes positive integers whose months are safe; 1 or none turns the minor ticks off; the minor splits and the check are kept apart."""
    wrong = [("month", t) for t in ["0", "-1", "1.5", "1e2", "9007199254740992", "abc"]]
    wrong.append(("year", "750599937895083"))
    results = call(
        page,
        *[["readCount", text, unit] for unit, text in wrong],
        ["readCount", " 750599937895082 ", "year"],
        ["readCount", "", "month"],
        *[["readFields", {"kind": "date", "min": "2026-01-01", "max": "2027-01-01",
                          "dtick": d, "unit": "month", "minor": "", "calendarMinor": c}]
          for d, c in [("3", True), ("3", False), ("1", True), ("", True)]],
    )
    assert results[: len(wrong)] == [{"error": COUNT_ERROR}] * len(wrong)
    assert results[len(wrong) : len(wrong) + 2] == [{"value": 750599937895082}, {"value": None}]
    picked = [(r["dtick"], r["unit"], r["minor"]) for r in results[len(wrong) + 2 :]]
    assert picked == [(3, "month", 3), (3, "month", None), (1, "month", None), (None, None, None)]

    dialog = open_dialog(page, kind="date", range=[0, 3_000 * DAY_MS])
    dtick = dialog.locator("input[name=dtick]")
    unit = dialog.locator("select[name=unit]")
    check = dialog.locator("input[name=calendar-minor]")
    minor = dialog.locator("input[name=minor]")
    error = dialog.locator("input[name=dtick] ~ .axis-dialog-error")
    unit.select_option("month")
    dtick.fill("0")
    expect(check).to_be_disabled()
    dialog.get_by_role("button", name="Apply").click()
    expect(error).to_have_text(COUNT_ERROR)
    assert applied(page) == []
    dtick.fill(" 3 ")
    expect(check).to_be_enabled()
    check.check()
    dialog.get_by_role("button", name="Apply").click()
    expect(error).to_have_text("")
    assert applied(page)[-1]["settings"]["minor"] == 3

    # Disabled for a while, the check comes back as it was.
    dtick.fill("1")
    expect(check).to_be_disabled()
    expect(check).to_be_checked()
    dtick.fill("")
    expect(check).to_be_disabled()
    dtick.fill("3")
    expect(check).to_be_enabled()
    expect(check).to_be_checked()
    # Weeks take minor splits; their field and the check stay apart.
    unit.select_option("week")
    expect(check).to_be_hidden()
    expect(minor).to_have_value("")
    minor.fill("7")
    dtick.fill("1")
    dialog.get_by_role("button", name="Apply").click()
    settings = applied(page)[-1]["settings"]
    assert (settings["dtick"], settings["unit"], settings["minor"]) == (1, "week", 7)
    unit.select_option("month")
    dtick.fill("3")
    expect(check).to_be_checked()
    unit.select_option("week")
    expect(minor).to_have_value("7")
    unit.select_option("month")
    # An interval of 1 applied takes the check off.
    dtick.fill("1")
    dialog.get_by_role("button", name="Apply").click()
    assert applied(page)[-1]["settings"]["minor"] is None
    dtick.fill("3")
    expect(check).not_to_be_checked()

    # 12 months set open again as 12 months.
    page.evaluate(CLOSE)
    dialog = open_dialog(
        page, kind="date", range=[0, 3_000 * DAY_MS], settings={"dtick": 12, "unit": "month", "minor": None}
    )
    expect(dialog.locator("input[name=dtick]")).to_have_value("12")
    expect(dialog.locator("select[name=unit]")).to_have_value("month")


@pytest.mark.parametrize("kind", ["time", "duration"])
def test_times_and_durations_have_no_calendar_units(page: Page, kind: str) -> None:
    """A time's or a duration's interval takes no months nor years."""
    assert call(page, ["hasCalendar", kind], ["hasCalendar", "date"], ["hasCalendar", "datetime"]) == [
        False, True, True,
    ]
    dialog = open_dialog(page, kind=kind, range=[0, 1000])
    units = dialog.locator("select[name=unit] option").evaluate_all(
        "(options) => options.map((o) => o.value)"
    )
    assert units == UNITS
    expect(dialog.locator("input[name=calendar-minor]")).to_have_count(0)


def test_enter_in_the_minimum_applies_unless_it_commits_a_conversion(page: Page) -> None:
    """Enter in the minimum applies and closes the dialog; the Enter of an IME conversion does neither."""
    dialog = open_dialog(page, range=[0, 1])
    low = dialog.locator("input[name=min]")
    press_conversion_enters(low)
    assert applied(page) == []
    expect(dialog).to_be_visible()
    press_plain_enter(low)
    expect(dialog).to_have_count(0)
    assert len(applied(page)) == 1


def test_enter_in_the_line_adds_it_unless_it_commits_a_conversion(page: Page) -> None:
    """Enter in the value of a reference line adds the line; the Enter of an IME conversion does not."""
    dialog = open_dialog(page, range=[0, 1])
    value = dialog.locator("input[name=line]")
    value.fill("0.5")
    rows = dialog.locator(".axis-dialog-lines .axis-dialog-line")
    press_conversion_enters(value)
    expect(rows).to_have_count(0)
    press_plain_enter(value)
    expect(rows).to_have_count(1)


# ---- editing a reference line's value in place ----

NUMBER_ERROR = "Enter a number"


def add_lines(dialog: Locator, *values: str) -> None:
    """Add a reference line of each value, in order."""
    for value in values:
        dialog.locator("input[name=line]").fill(value)
        dialog.get_by_role("button", name="Add").click()


def line_values(dialog: Locator) -> Locator:
    """Return the values listed as text (the rows not being edited)."""
    return dialog.locator(".axis-dialog-line-value")


def test_the_pencil_edits_a_value_keeping_its_line(page: Page) -> None:
    """The pencil, left of the value, puts the value in a field all selected; Enter replaces the value alone, keeps the dialog open and applies nothing; Apply draws it in place."""
    dialog = open_dialog(page, range=[0, 10])
    add_lines(dialog, "1", "2", "3")
    rows = dialog.locator(".axis-dialog-line")
    second = rows.nth(1)
    second.locator("input[type=color]").evaluate(
        "(e) => { e.value = '#ff0000'; e.dispatchEvent(new Event('input')); }"
    )
    second.locator("select").select_option("dot")
    order = second.evaluate("(row) => [...row.children].map((c) => c.className || c.tagName)")
    assert order == ["axis-dialog-line-edit", "axis-dialog-line-value", "INPUT", "SELECT", "BUTTON"]
    pencil = second.locator(".axis-dialog-line-edit")
    expect(pencil).to_have_attribute("title", "Edit value")
    expect(pencil).to_have_attribute("aria-label", "Edit value")
    expect(pencil).to_have_attribute("type", "button")
    expect(pencil.locator("svg")).to_have_attribute("viewBox", "0 0 16 16")
    expect(pencil.locator("svg")).to_have_attribute("aria-hidden", "true")

    pencil.click()
    field = second.locator("input.axis-dialog-line-input")
    expect(field).to_be_focused()
    expect(field).to_have_value("2")
    assert field.evaluate("(e) => [e.selectionStart, e.selectionEnd]") == [0, 1]
    field.fill("2.5")
    field.press("Enter")
    expect(dialog).to_be_visible()
    assert applied(page) == []
    expect(line_values(dialog)).to_have_text(["1", "2.5", "3"])
    expect(second.locator("input[type=color]")).to_have_value("#ff0000")
    expect(second.locator("select")).to_have_value("dot")

    dialog.get_by_role("button", name="Apply").click()
    lines = applied(page)[-1]["settings"]["lines"]
    assert [line["value"] for line in lines] == [1, 2.5, 3]
    assert lines[1] == {"type": "value", "value": 2.5, "color": "#ff0000", "dash": "dot"}


def test_leaving_the_field_commits_the_edit(page: Page) -> None:
    """Clicking elsewhere (the interval) commits the value typed; OK while a right value is typed applies it."""
    dialog = open_dialog(page, range=[0, 10])
    add_lines(dialog, "1", "2")
    dialog.locator(".axis-dialog-line-edit").first.click()
    dialog.locator("input.axis-dialog-line-input").fill("4")
    dialog.locator("input[name=dtick]").click()
    expect(dialog.locator("input.axis-dialog-line-input")).to_have_count(0)
    expect(line_values(dialog)).to_have_text(["4", "2"])
    assert applied(page) == []
    dialog.locator(".axis-dialog-line-edit").nth(1).click()
    dialog.locator("input.axis-dialog-line-input").fill("5")
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_have_count(0)
    assert [line["value"] for line in applied(page)[-1]["settings"]["lines"]] == [4, 5]


def test_a_click_that_commits_the_edit_still_lands(page: Page) -> None:
    """While a right value is typed, one click on another row's pencil commits it and edits that row, one click on a Delete commits and deletes, and Tab moves on to the color."""
    dialog = open_dialog(page, range=[0, 10])
    add_lines(dialog, "1", "2", "3")
    rows = dialog.locator(".axis-dialog-line")
    field = dialog.locator("input.axis-dialog-line-input")
    rows.first.locator(".axis-dialog-line-edit").click()
    field.fill("4")
    rows.nth(1).locator(".axis-dialog-line-edit").click()
    expect(rows.nth(1).locator("input.axis-dialog-line-input")).to_be_focused()
    expect(rows.nth(1).locator("input.axis-dialog-line-input")).to_have_value("2")
    expect(rows.first.locator(".axis-dialog-line-value")).to_have_text("4")

    field.fill("5")
    rows.nth(2).get_by_role("button", name="Delete").click()
    expect(rows).to_have_count(2)
    expect(line_values(dialog)).to_have_text(["4", "5"])

    rows.first.locator(".axis-dialog-line-edit").click()
    field.fill("6")
    field.press("Tab")
    expect(rows.first.locator("input[type=color]")).to_be_focused()
    expect(line_values(dialog)).to_have_text(["6", "5"])

    rows.first.locator(".axis-dialog-line-edit").click()
    field.fill("7")
    rows.first.get_by_role("button", name="Delete").click()
    expect(line_values(dialog)).to_have_text(["5"])
    dialog.get_by_role("button", name="Apply").click()
    assert [line["value"] for line in applied(page)[-1]["settings"]["lines"]] == [5]


def test_a_temporal_line_left_as_written_keeps_its_value(page: Page) -> None:
    """A Time line below a microsecond, edited and left as written, keeps its very value by Enter and by leaving the field."""
    dialog = open_dialog(page, kind="time", range=[0, DAY_MS])
    add_lines(dialog, "00:00:00.123456789")
    dialog.get_by_role("button", name="Apply").click()
    exact = applied(page)[-1]["settings"]["lines"][0]["value"]
    assert exact == pytest.approx(123.456789, abs=1e-9)
    assert exact != pytest.approx(123.457, abs=1e-9)
    pencil = dialog.locator(".axis-dialog-line-edit")
    pencil.click()
    dialog.locator("input.axis-dialog-line-input").press("Enter")
    pencil.click()
    dialog.locator("input[name=dtick]").click()
    expect(dialog.locator("input.axis-dialog-line-input")).to_have_count(0)
    dialog.get_by_role("button", name="Apply").click()
    assert applied(page)[-1]["settings"]["lines"][0]["value"] == exact


def test_esc_takes_back_the_edit_and_keeps_the_dialog(page: Page) -> None:
    """Esc in the field puts the value back, clears the reason and leaves the dialog open; Esc outside it closes the dialog."""
    dialog = open_dialog(page, range=[0, 10])
    add_lines(dialog, "1")
    dialog.locator(".axis-dialog-line-edit").click()
    field = dialog.locator("input.axis-dialog-line-input")
    field.fill("abc")
    field.press("Enter")
    expect(dialog.locator(".axis-dialog-line .axis-dialog-error")).to_have_text(NUMBER_ERROR)
    field.press("Escape")
    expect(page.locator("dialog.axis-dialog[open]")).to_have_count(1)
    expect(field).to_have_count(0)
    expect(line_values(dialog)).to_have_text(["1"])
    expect(dialog.locator(".axis-dialog-line .axis-dialog-error")).to_have_count(0)
    dialog.locator("input[name=dtick]").press("Escape")
    expect(dialog).to_have_count(0)
    assert applied(page) == []


def test_a_wrong_value_keeps_the_field_and_applies_nothing(page: Page) -> None:
    """A wrong value says why at the row's end and keeps the field; Apply, OK, Enter in a field and another pencil then do nothing but focus it; a right value clears the reason; deleting the row drops the edit."""
    dialog = open_dialog(page, range=[0, 10])
    add_lines(dialog, "1", "2")
    rows = dialog.locator(".axis-dialog-line")
    rows.first.locator(".axis-dialog-line-edit").click()
    field = dialog.locator("input.axis-dialog-line-input")
    field.fill("abc")
    field.press("Enter")
    expect(rows.first.locator(".axis-dialog-error")).to_have_text(NUMBER_ERROR)
    assert rows.first.evaluate("(row) => row.lastElementChild.className") == "axis-dialog-error"
    expect(field).to_be_visible()
    expect(line_values(dialog)).to_have_text(["2"])
    for name in ["Apply", "OK"]:
        dialog.get_by_role("button", name=name).click()
        assert applied(page) == []
        expect(dialog).to_be_visible()
        expect(field).to_be_focused()
    press_plain_enter(dialog.locator("input[name=min]"))
    assert applied(page) == []
    expect(dialog).to_be_visible()
    expect(field).to_be_focused()
    rows.nth(1).locator(".axis-dialog-line-edit").click()
    expect(rows.nth(1).locator("input.axis-dialog-line-input")).to_have_count(0)
    expect(field).to_be_focused()

    field.fill("1.5")
    field.press("Enter")
    expect(dialog.locator(".axis-dialog-line .axis-dialog-error")).to_have_count(0)
    expect(line_values(dialog)).to_have_text(["1.5", "2"])

    rows.nth(1).locator(".axis-dialog-line-edit").click()
    field.fill("")
    field.press("Enter")
    expect(rows.nth(1).locator(".axis-dialog-error")).not_to_be_empty()
    rows.nth(1).get_by_role("button", name="Delete").click()
    expect(rows).to_have_count(1)
    expect(field).to_have_count(0)
    dialog.get_by_role("button", name="Apply").click()
    assert [line["value"] for line in applied(page)[-1]["settings"]["lines"]] == [1.5]


def test_enter_in_the_edit_commits_unless_it_commits_a_conversion(page: Page) -> None:
    """A plain Enter in the field commits the value; the Enter of an IME conversion does not."""
    dialog = open_dialog(page, range=[0, 10])
    add_lines(dialog, "1")
    dialog.locator(".axis-dialog-line-edit").click()
    field = dialog.locator("input.axis-dialog-line-input")
    field.fill("7")
    press_conversion_enters(field)
    expect(field).to_be_visible()
    expect(line_values(dialog)).to_have_count(0)
    press_plain_enter(field)
    expect(field).to_have_count(0)
    expect(line_values(dialog)).to_have_text(["7"])
    assert applied(page) == []


# For each kind of temporal axis: another value typed in the edit, and the
# value it stands for.
EDITED = {
    "datetime": ("2026-10-31 03:00", at_ms("2026-10-31 03:00")),
    "date": ("2026-11-05", at_ms("2026-11-05 00:00")),
    "time": ("06:30", 6.5 * 3_600_000),
    "duration": ("42", 42),
}


@pytest.mark.parametrize("kind", list(CASES))
def test_a_temporal_line_is_edited_as_it_is_added(page: Page, kind: str) -> None:
    """On a temporal axis the field holds the text listed, and a value typed lands as its kind's value."""
    _, _, line, _, _, listed, _ = CASES[kind]
    other, moved = EDITED[kind]
    dialog = open_dialog(page, kind=kind, range=SHOWN[kind])
    add_lines(dialog, line)
    dialog.locator(".axis-dialog-line-edit").click()
    field = dialog.locator("input.axis-dialog-line-input")
    expect(field).to_have_value(listed)
    field.fill(other)
    field.press("Enter")
    dialog.get_by_role("button", name="Apply").click()
    assert applied(page)[-1]["settings"]["lines"] == [{"value": pytest.approx(moved, abs=1e-3), **LINE}]


def test_a_categorical_axis_cannot_edit_its_lines(page: Page) -> None:
    """The dialog of a categorical axis disables the pencil of each line."""
    dialog = open_dialog(page, kind="category", range=[0, 1], settings={"lines": [{"value": 0.5, **LINE}]})
    expect(dialog.locator(".axis-dialog-line-edit")).to_be_disabled()


# ---- reference lines of the statistics of each panel's rows ----

SIGMA_ERROR = "Enter a number of 0 or more"
PERCENT_ERROR = "Enter a number from 0 to 100"


def add_typed(dialog: Locator, *lines: tuple[str, str]) -> None:
    """Add a reference line of each kind and text, in order."""
    for kind, text in lines:
        dialog.locator("select[name=line-type]").select_option(kind)
        dialog.locator("input[name=line]").fill(text)
        dialog.get_by_role("button", name="Add").click()


def line_error(dialog: Locator) -> Locator:
    """Return the error line of the field that adds a reference line."""
    return dialog.locator(".axis-dialog-add-line .axis-dialog-error")


def test_lines_of_each_kind_are_added_in_order(page: Page) -> None:
    """The kind picked and the number typed make each line, listed in the order added with the text of its kind."""
    dialog = open_dialog(page, range=[0, 10])
    expect(dialog.locator("select[name=line-type]")).to_have_value("value")
    add_typed(
        dialog,
        ("sigma", "3"),
        ("sigma", "0"),
        ("quantile", "95"),
        ("quantile", "50"),
        ("value", "1.5"),
    )
    expect(line_values(dialog)).to_have_text(["Mean ± 3σ", "Mean", "Quantile 95%", "Quantile 50%", "1.5"])
    dialog.get_by_role("button", name="Apply").click()
    lines = applied(page)[-1]["settings"]["lines"]
    assert [(line["type"], line["value"]) for line in lines] == [
        ("sigma", 3), ("sigma", 0), ("quantile", 95), ("quantile", 50), ("value", 1.5),
    ]
    assert all((line["color"], line["dash"]) == ("#000000", "dash") for line in lines)
    add_typed(dialog, ("sigma", "2.5"), ("quantile", "99.865"))
    expect(line_values(dialog).nth(5)).to_have_text("Mean ± 2.5σ")
    expect(line_values(dialog).nth(6)).to_have_text("Quantile 99.865%")


@pytest.mark.parametrize(
    ("kind", "text", "error"),
    [
        ("sigma", "-1", SIGMA_ERROR),
        ("sigma", "abc", NUMBER_ERROR),
        ("sigma", "", NUMBER_ERROR),
        ("quantile", "101", PERCENT_ERROR),
        ("quantile", "-0.5", PERCENT_ERROR),
        ("quantile", "x", NUMBER_ERROR),
    ],
)
def test_a_wrong_number_of_a_statistic_adds_nothing(page: Page, kind: str, text: str, error: str) -> None:
    """A negative n, a percentile out of 0 to 100, or no number tells why beside the field and adds no line."""
    dialog = open_dialog(page, range=[0, 10])
    add_typed(dialog, (kind, text))
    expect(line_error(dialog)).to_have_text(error)
    expect(dialog.locator(".axis-dialog-line")).to_have_count(0)
    expect(dialog.locator("input[name=line]")).to_have_value(text)
    dialog.get_by_role("button", name="Apply").click()
    assert applied(page)[-1]["settings"]["lines"] == []


def test_the_unit_follows_the_kind_and_the_text_stays(page: Page) -> None:
    """σ, % or nothing follow the field as the kind is picked; the text typed stays."""
    dialog = open_dialog(page, range=[0, 10])
    unit = dialog.locator(".axis-dialog-add-line .axis-dialog-unit")
    field = dialog.locator("input[name=line]")
    kind = dialog.locator("select[name=line-type]")
    expect(unit).to_have_text("")
    field.fill("2")
    for picked, text in [("sigma", "σ"), ("quantile", "%"), ("value", ""), ("sigma", "σ")]:
        kind.select_option(picked)
        expect(unit).to_have_text(text)
        expect(field).to_have_value("2")


@pytest.mark.parametrize("kind", list(CASES))
def test_a_temporal_axis_adds_values_alone(page: Page, kind: str) -> None:
    """The statistics are of numeric axes: a temporal axis's dialog offers them and their bands disabled, the range of values enabled."""
    dialog = open_dialog(page, kind=kind, range=SHOWN[kind])
    options = dialog.locator("select[name=line-type] option")
    expect(options).to_have_text(["Value", "Mean ± nσ", "Quantile", "Range", "Mean ± nσ band", "Quantile band"])
    assert [options.nth(i).is_disabled() for i in range(6)] == [False, True, True, False, True, True]
    page.evaluate(CLOSE)
    number = open_dialog(page, range=[0, 1]).locator("select[name=line-type] option")
    assert [number.nth(i).is_disabled() for i in range(6)] == [False] * 6


def test_enter_adds_a_statistic_unless_it_commits_a_conversion(page: Page) -> None:
    """A plain Enter in the field adds the line of the kind picked; the Enter of an IME conversion does not."""
    dialog = open_dialog(page, range=[0, 1])
    dialog.locator("select[name=line-type]").select_option("quantile")
    value = dialog.locator("input[name=line]")
    value.fill("95")
    rows = dialog.locator(".axis-dialog-lines .axis-dialog-line")
    press_conversion_enters(value)
    expect(rows).to_have_count(0)
    press_plain_enter(value)
    expect(rows).to_have_count(1)
    expect(dialog).to_be_visible()
    expect(line_values(dialog)).to_have_text(["Quantile 95%"])


def test_the_pencil_edits_the_number_of_a_statistic(page: Page) -> None:
    """The pencil of a statistic's line edits its n or percentile, checked as they are added."""
    dialog = open_dialog(page, range=[0, 10])
    add_typed(dialog, ("sigma", "3"), ("quantile", "95"))
    for row, wrong, error, right, listed in [
        (0, "-2", SIGMA_ERROR, "2", "Mean ± 2σ"),
        (1, "100.5", PERCENT_ERROR, "50", "Quantile 50%"),
    ]:
        dialog.locator(".axis-dialog-line-edit").nth(row).click()
        field = dialog.locator(".axis-dialog-line-input")
        expect(field).to_have_value(["3", "95"][row])
        field.fill(wrong)
        field.press("Enter")
        expect(dialog.locator(".axis-dialog-line .axis-dialog-error")).to_have_text(error)
        field.fill(right)
        field.press("Enter")
        expect(line_values(dialog).nth(row)).to_have_text(listed)
    dialog.get_by_role("button", name="Apply").click()
    lines = applied(page)[-1]["settings"]["lines"]
    assert [(line["type"], line["value"]) for line in lines] == [("sigma", 2), ("quantile", 50)]


# Two panels of the y column "b" (and of the x column "a"), whose rows have
# their own statistics; the second has a single row on y, the first none on x.
STATS = [
    {
        "x": None,
        "y": {"n": 10, "mean": 5.0, "std": 2.0, "quantiles": [[50, 4.5], [95, 9.0]]},
    },
    {
        "x": {"n": 1, "mean": 7.0, "std": None, "quantiles": [[50, 7.0]]},
        "y": {"n": 1, "mean": 1.0, "std": None, "quantiles": [[50, 1.0], [95, 1.0]]},
    },
]
TWO_PANELS = meta(
    panels=[
        {"xaxis": "x", "yaxis": "y", "x": 0, "y": 0, "ref_stats": STATS[0]},
        {"xaxis": "x2", "yaxis": "y2", "x": 0, "y": 0, "ref_stats": STATS[1]},
    ],
)

DECORATE = """async ([meta, settings]) => {
  const m = await import("/static/js/axisdialog.js");
  return m.decorate({}, meta, (column) => settings[column]).shapes ?? [];
}"""


def line(kind: str, value: float, color: str = "#000000") -> dict:
    """Return a reference line of `kind` and `value`."""
    return {"type": kind, "value": value, "color": color, "dash": "dash"}


def test_statistic_lines_lie_at_each_panels_values(page: Page) -> None:
    """A y column's lines of the statistics are level lines at each panel's own values, labeled in their color; a panel without a deviation has no lines of n > 0, and a value's line has no label."""
    lines = [
        line("sigma", 3, "#ff0000"),
        line("sigma", 0, "#00ff00"),
        line("quantile", 50),
        line("quantile", 95, "#0000ff"),
        line("value", 2.5),
    ]
    shapes = page.evaluate(DECORATE, [TWO_PANELS, {"b": {"lines": lines}}])
    drawn = [
        (s["yref"], s["xref"], s["y0"], s["y1"], s.get("label", {}).get("text"))
        for s in shapes
    ]
    assert drawn == [
        ("y", "x domain", 11.0, 11.0, "+3σ"),
        ("y", "x domain", -1.0, -1.0, "−3σ"),
        ("y", "x domain", 5.0, 5.0, "μ"),
        ("y", "x domain", 4.5, 4.5, "Median"),
        ("y", "x domain", 9.0, 9.0, "P95"),
        ("y", "x domain", 2.5, 2.5, None),
        ("y2", "x2 domain", 1.0, 1.0, "μ"),
        ("y2", "x2 domain", 1.0, 1.0, "Median"),
        ("y2", "x2 domain", 1.0, 1.0, "P95"),
        ("y2", "x2 domain", 2.5, 2.5, None),
    ]
    for shape in shapes:
        assert (shape["x0"], shape["x1"]) == (0, 1)
        if "label" in shape:
            assert shape["label"] == {
                "text": shape["label"]["text"],
                "textposition": "end",
                "textangle": 0,
                "xanchor": "right",
                "yanchor": "bottom",
                "font": {"size": 11, "color": shape["line"]["color"]},
            }
    colors = [s["line"]["color"] for s in shapes[:5]]
    assert colors == ["#ff0000", "#ff0000", "#00ff00", "#000000", "#0000ff"]


def test_statistic_lines_of_an_x_column_are_vertical(page: Page) -> None:
    """An x column's lines of the statistics stand across its panels, labeled right of them at the top; a panel without statistics has none."""
    lines = [line("sigma", 2), line("quantile", 50), line("value", 3)]
    shapes = page.evaluate(DECORATE, [TWO_PANELS, {"a": {"lines": lines}}])
    drawn = [(s["xref"], s["yref"], s["x0"], s["x1"], s.get("label", {}).get("text")) for s in shapes]
    assert drawn == [
        ("x", "y domain", 3, 3, None),
        ("x2", "y2 domain", 7.0, 7.0, "Median"),
        ("x2", "y2 domain", 3, 3, None),
    ]
    label = shapes[1]["label"]
    assert (label["xanchor"], label["yanchor"], label["textangle"]) == ("left", "top", 0)
    assert (shapes[1]["y0"], shapes[1]["y1"]) == (0, 1)


def test_statistic_lines_need_a_numeric_axis_and_a_kind(page: Page) -> None:
    """A line without a kind of `LINE_TYPES` draws nothing; nor do the statistics on a temporal axis."""
    old = [{"value": 1, "color": "#000000", "dash": "dash"}]
    assert page.evaluate(DECORATE, [TWO_PANELS, {"b": {"lines": old}}]) == []
    timed = meta(
        panels=TWO_PANELS["panels"], y_numeric=[False], temporal={"b": "duration"}
    )
    shapes = page.evaluate(DECORATE, [timed, {"b": {"lines": [line("sigma", 1), line("value", 4)]}}])
    assert [(s["yref"], s["y0"]) for s in shapes] == [("y", 4), ("y2", 4)]


# ---- bands: a range, the mean plus or minus n standard deviations, two quantiles (Issue #463) ----

UPPER_ERROR = "Make it greater than the lower end"
BAND_SIGMA_ERROR = "Enter a number greater than 0"


def test_read_line_checks_the_bands(page: Page) -> None:
    """A range takes two values of the axis, the lower below the upper; a band of σ an n above 0; a band of quantiles two percentiles of 0 to 100, the lower below the upper."""
    got = call(
        page,
        ["readLine", "number", "range", "1", "2"],
        ["readLine", "number", "range", "2", "1"],
        ["readLine", "number", "range", "1", "1"],
        ["readLine", "number", "range", "abc", "2"],
        ["readLine", "number", "range", "1", ""],
        ["readLine", "number", "sigma_band", "3"],
        ["readLine", "number", "sigma_band", "0"],
        ["readLine", "number", "sigma_band", "-1"],
        ["readLine", "number", "sigma_band", "x"],
        ["readLine", "number", "quantile_band", "5", "95"],
        ["readLine", "number", "quantile_band", "0", "100"],
        ["readLine", "number", "quantile_band", "95", "5"],
        ["readLine", "number", "quantile_band", "5", "101"],
        ["readLine", "number", "quantile_band", "-1", "5"],
    )
    assert got == [
        {"value": [1, 2]},
        {"error": UPPER_ERROR},
        {"error": UPPER_ERROR},
        {"error": NUMBER_ERROR},
        {"error": NUMBER_ERROR},
        {"value": 3},
        {"error": BAND_SIGMA_ERROR},
        {"error": BAND_SIGMA_ERROR},
        {"error": NUMBER_ERROR},
        {"value": [5, 95]},
        {"value": [0, 100]},
        {"error": UPPER_ERROR},
        {"error": PERCENT_ERROR},
        {"error": PERCENT_ERROR},
    ]


def test_a_temporal_range_reads_its_kinds_values(page: Page) -> None:
    """On a temporal axis a range's ends are read as its values are, with the same reasons."""
    got = call(
        page,
        ["readLine", "datetime", "range", "2026-10-31 01:00", "2026-10-31T02:00:00.5"],
        ["readLine", "duration", "range", "-5", "100.5"],
        ["readLine", "datetime", "range", "2026-10-31 02:00", "2026-10-31 01:00"],
        ["readLine", "datetime", "range", "2026-13-01", "2026-10-31"],
        ["readLine", "datetime", "value", "2026-13-01"],
    )
    assert got[0] == {"value": [at_ms("2026-10-31 01:00"), at_ms("2026-10-31 02:00:00.5")]}
    assert got[1] == {"value": [-5, 100.5]}
    assert got[2] == {"error": UPPER_ERROR}
    assert got[3] == got[4]
    assert "error" in got[3]


def test_line_text_of_the_bands(page: Page) -> None:
    """A band is listed as Range lower – upper (in its axis's text), Mean ± nσ band or Quantile p1%–p2% band."""
    got = call(
        page,
        ["lineText", "number", {"type": "range", "value": [1.5, 2.5]}],
        ["lineText", "datetime", {"type": "range", "value": [at_ms("2026-10-31 01:00"), at_ms("2026-11-01 00:00")]}],
        ["lineText", "number", {"type": "sigma_band", "value": 3}],
        ["lineText", "number", {"type": "quantile_band", "value": [5, 95]}],
    )
    assert got == ["Range 1.5 – 2.5", "Range 2026-10-31 01:00:00 – 2026-11-01 00:00:00", "Mean ± 3σ band", "Quantile 5%–95% band"]


def test_bands_are_added_with_two_fields(page: Page) -> None:
    """A range and a band of quantiles show a second field after –, with their unit after it; a band's row has its dash disabled and keeps its color."""
    dialog = open_dialog(page, range=[0, 10])
    kind = dialog.locator("select[name=line-type]")
    value = dialog.locator("input[name=line]")
    upper = dialog.locator("input[name=line-upper]")
    tilde = dialog.locator(".axis-dialog-add-line .axis-dialog-tilde")
    unit = dialog.locator(".axis-dialog-add-line .axis-dialog-unit")
    for picked, pair, text in [
        ("value", False, ""),
        ("range", True, ""),
        ("sigma_band", False, "σ"),
        ("quantile_band", True, "%"),
        ("quantile", False, "%"),
    ]:
        kind.select_option(picked)
        if pair:
            expect(upper).to_be_visible()
            expect(tilde).to_have_text("–")
        else:
            expect(upper).to_be_hidden()
            expect(tilde).to_be_hidden()
        expect(unit).to_have_text(text)
    order = dialog.locator(".axis-dialog-add-line").evaluate(
        "(row) => [...row.children].map((c) => c.getAttribute('name') || c.className || c.tagName)"
    )
    assert order == ["line-type", "line", "axis-dialog-tilde", "line-upper", "axis-dialog-unit", "BUTTON", "axis-dialog-error"]

    kind.select_option("range")
    value.fill("2")
    upper.fill("1")
    dialog.get_by_role("button", name="Add").click()
    expect(line_error(dialog)).to_have_text(UPPER_ERROR)
    expect(dialog.locator(".axis-dialog-line")).to_have_count(0)
    upper.fill("2.5")
    upper.press("Enter")
    expect(value).to_have_value("")
    expect(upper).to_have_value("")
    add_typed(dialog, ("sigma_band", "3"))
    kind.select_option("quantile_band")
    value.fill("5")
    upper.fill("95")
    dialog.get_by_role("button", name="Add").click()
    add_typed(dialog, ("value", "4"))
    expect(line_values(dialog)).to_have_text(["Range 2 – 2.5", "Mean ± 3σ band", "Quantile 5%–95% band", "4"])
    dashes = dialog.locator(".axis-dialog-line select")
    assert [dashes.nth(i).is_disabled() for i in range(4)] == [True, True, True, False]
    dialog.locator(".axis-dialog-line input[type=color]").first.evaluate(
        "(e) => { e.value = '#ff0000'; e.dispatchEvent(new Event('input')); }"
    )
    dialog.get_by_role("button", name="Apply").click()
    assert applied(page)[-1]["settings"]["lines"] == [
        {"type": "range", "value": [2, 2.5], "color": "#ff0000", "dash": "dash"},
        {"type": "sigma_band", "value": 3, "color": "#000000", "dash": "dash"},
        {"type": "quantile_band", "value": [5, 95], "color": "#000000", "dash": "dash"},
        {"type": "value", "value": 4, "color": "#000000", "dash": "dash"},
    ]


def test_the_pencil_edits_both_ends_of_a_band(page: Page) -> None:
    """The pencil of a range shows two fields with – between them; Tab between them keeps the edit, an upper end not above the lower says why, and 1.5 – 3 replaces the value in the list and the settings."""
    dialog = open_dialog(page, range=[0, 10])
    add_typed(dialog, ("sigma_band", "2"))
    kind = dialog.locator("select[name=line-type]")
    kind.select_option("range")
    dialog.locator("input[name=line]").fill("1")
    dialog.locator("input[name=line-upper]").fill("2")
    dialog.get_by_role("button", name="Add").click()
    row = dialog.locator(".axis-dialog-line").nth(1)
    row.locator(".axis-dialog-line-edit").click()
    fields = row.locator("input.axis-dialog-line-input")
    expect(fields).to_have_count(2)
    assert [fields.nth(0).input_value(), fields.nth(1).input_value()] == ["1", "2"]
    expect(row.locator(".axis-dialog-tilde")).to_have_text("–")
    expect(fields.first).to_be_focused()
    fields.first.fill("1.5")
    fields.first.press("Tab")
    expect(fields.nth(1)).to_be_focused()
    expect(fields).to_have_count(2)
    fields.nth(1).fill("1")
    fields.nth(1).press("Enter")
    expect(row.locator(".axis-dialog-error")).to_have_text(UPPER_ERROR)
    fields.nth(1).fill("3")
    fields.nth(1).press("Enter")
    expect(fields).to_have_count(0)
    expect(row.locator(".axis-dialog-tilde")).to_have_count(0)
    expect(line_values(dialog)).to_have_text(["Mean ± 2σ band", "Range 1.5 – 3"])
    dialog.get_by_role("button", name="Apply").click()
    assert [line["value"] for line in applied(page)[-1]["settings"]["lines"]] == [2, [1.5, 3]]

    # The band of σ takes one field, checked as it is added.
    dialog.locator(".axis-dialog-line-edit").first.click()
    field = dialog.locator("input.axis-dialog-line-input")
    expect(field).to_have_count(1)
    field.fill("0")
    field.press("Enter")
    expect(dialog.locator(".axis-dialog-line .axis-dialog-error")).to_have_text(BAND_SIGMA_ERROR)
    field.press("Escape")
    expect(line_values(dialog)).to_have_text(["Mean ± 2σ band", "Range 1.5 – 3"])


def test_a_temporal_range_left_as_written_keeps_its_ends(page: Page) -> None:
    """A Time range below a microsecond, edited with only its upper end changed, keeps the very lower end."""
    dialog = open_dialog(page, kind="time", range=[0, DAY_MS])
    dialog.locator("select[name=line-type]").select_option("range")
    dialog.locator("input[name=line]").fill("00:00:00.123456789")
    dialog.locator("input[name=line-upper]").fill("01:00")
    dialog.get_by_role("button", name="Add").click()
    dialog.get_by_role("button", name="Apply").click()
    exact = applied(page)[-1]["settings"]["lines"][0]["value"][0]
    assert exact == pytest.approx(123.456789, abs=1e-9)
    dialog.locator(".axis-dialog-line-edit").click()
    fields = dialog.locator("input.axis-dialog-line-input")
    fields.nth(1).fill("02:00")
    fields.nth(1).press("Enter")
    dialog.get_by_role("button", name="Apply").click()
    assert applied(page)[-1]["settings"]["lines"][0]["value"] == [exact, 2 * 3_600_000]


def band(kind: str, value: object, color: str = "#000000") -> dict:
    """Return a band of `kind` and `value`."""
    return {"type": kind, "value": value, "color": color, "dash": "dash"}


def test_bands_paint_rectangles_under_the_points(page: Page) -> None:
    """A y column's range is a rectangle across each panel under the points, filled with its color at 0.15 without a border or label; the bands of the statistics lie at each panel's own values, none without a deviation or a percentile."""
    lines = [
        band("range", [1.5, 2.5], "#ff0000"),
        band("sigma_band", 3, "#00ff00"),
        band("quantile_band", [50, 95], "#0000ff"),
        band("quantile_band", [5, 95]),
        line("value", 2),
    ]
    shapes = page.evaluate(DECORATE, [TWO_PANELS, {"b": {"lines": lines}}])
    rects = [s for s in shapes if s["type"] == "rect"]
    assert [(s["yref"], s["xref"], s["y0"], s["y1"], s["fillcolor"]) for s in rects] == [
        ("y", "x domain", 1.5, 2.5, "#ff0000"),
        ("y", "x domain", -1.0, 11.0, "#00ff00"),
        ("y", "x domain", 4.5, 9.0, "#0000ff"),
        ("y2", "x2 domain", 1.5, 2.5, "#ff0000"),
        ("y2", "x2 domain", 1.0, 1.0, "#0000ff"),
    ]
    for rect in rects:
        assert rect == {
            **{k: rect[k] for k in ("yref", "xref", "y0", "y1", "fillcolor")},
            "type": "rect",
            "layer": "below",
            "x0": 0,
            "x1": 1,
            "opacity": 0.15,
            "line": {"width": 0},
        }
    # The value's line stays a line above the points.
    assert [(s["type"], s["layer"], s["yref"]) for s in shapes if s["type"] == "line"] == [
        ("line", "above", "y"),
        ("line", "above", "y2"),
    ]


def test_bands_of_an_x_column_stand_and_a_temporal_axis_has_its_range_alone(page: Page) -> None:
    """An x column's bands are vertical, a panel without statistics has only its range; a temporal axis paints its range at plotly's dates and no band of the statistics."""
    lines = [band("range", [2, 3]), band("sigma_band", 1), band("quantile_band", [50, 50.5])]
    shapes = page.evaluate(DECORATE, [TWO_PANELS, {"a": {"lines": lines}}])
    assert [(s["xref"], s["yref"], s["x0"], s["x1"], s["y0"], s["y1"]) for s in shapes] == [
        ("x", "y domain", 2, 3, 0, 1),
        ("x2", "y2 domain", 2, 3, 0, 1),
    ]
    dated = meta(panels=TWO_PANELS["panels"], y_numeric=[False], temporal={"b": "datetime"})
    ends = [at_ms("2026-10-31 01:00"), at_ms("2026-10-31 02:00")]
    shapes = page.evaluate(
        DECORATE, [dated, {"b": {"lines": [band("range", ends), band("sigma_band", 1), band("quantile_band", [50, 95])]}}]
    )
    assert [(s["yref"], s["y0"], s["y1"]) for s in shapes] == [
        ("y", "2026-10-31 01:00:00", "2026-10-31 02:00:00"),
        ("y2", "2026-10-31 01:00:00", "2026-10-31 02:00:00"),
    ]
