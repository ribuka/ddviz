"""JS: flagdialog.js, flagtexts.js and flagvalues.js, the flag columns' parts (Issue #387, #403): values and names written as the server writes them, the values read, the dialog's fields and checks, the places of the settings that use a column, the settings without it, the names removed, and the reasons the column menu's items are off (columnmenu.js)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

from tests.js.test_drawfile import SETTINGS
from tests.shared.test_flag_names import BOUND_TEXTS, FILTER_NAMES, NAMES, VALUE_TEXTS

pytestmark = pytest.mark.js


def test_the_threshold_is_written_as_the_server_writes_it(js_page: Page) -> None:
    """`flagValueText` gives the server's `value_text` for every value of its table."""
    found = js_page.evaluate(
        """async (values) => {
          const { flagValueText } = await import("/static/js/flagtexts.js");
          return values.map((v) => flagValueText(v));
        }""",
        [value for value, _ in VALUE_TEXTS],
    )
    assert found == [text for _, text in VALUE_TEXTS]


def test_bounds_names_and_values_are_written_as_the_server_writes_them(js_page: Page) -> None:
    """`boundText`, `flagName` and `flagTexts` give the server's `bound_text`, `flag_name` and `flag_texts` for every row of their tables."""
    found = js_page.evaluate(
        """async ([bounds, names]) => {
          const m = await import("/static/js/flagtexts.js");
          return {
            bounds: bounds.map(([value, temporal]) => m.boundText(value, temporal)),
            names: names.map(([column, op, value, temporal]) => [m.flagName(column, op, value, temporal), m.flagTexts(op, value, temporal)]),
          };
        }""",
        [[[v, t] for v, t, _ in BOUND_TEXTS], [[c, o, v, t] for c, o, v, t, _, _ in NAMES]],
    )
    assert found["bounds"] == [text for _, _, text in BOUND_TEXTS]
    assert found["names"] == [[name, list(texts)] for _, _, _, _, name, texts in NAMES]


def test_the_names_of_flags_of_cards_are_written_as_the_server_writes_them(js_page: Page) -> None:
    """`filterFlagName` gives the server's `filter_flag_name` for every row of its table (Issue #680)."""
    found = js_page.evaluate(
        """async (rows) => {
          const { filterFlagName } = await import("/static/js/flagtexts.js");
          return rows.map(([condition, temporal]) => filterFlagName(condition, temporal));
        }""",
        [[condition, temporal] for condition, temporal, _ in FILTER_NAMES],
    )
    assert found == [name for _, _, name in FILTER_NAMES]


def test_the_values_read_and_the_body_sent(js_page: Page) -> None:
    """A number or a date as the filter reads one, a range in order, any text for `=`, a keyword for `contains`; the body writes -0 as `-0.0`."""
    found = js_page.evaluate(
        """async () => {
          const v = await import("/static/js/flagvalues.js");
          const t = await import("/static/js/flagtexts.js");
          return {
            reads: [
              v.readCondition("ge", [" 10.50 "], null),
              v.readCondition("ge", ["abc"], null),
              v.readCondition("ge", [""], null),
              v.readCondition("ge", ["Infinity"], null),
              v.readCondition("ge", ["2026-10-31 15:00"], "datetime"),
              v.readCondition("ge", ["10/31"], "date"),
              v.readCondition("between", ["1", "10"], null),
              v.readCondition("between", ["10", "1"], null),
              v.readCondition("between", ["1", ""], null),
              v.readCondition("eq", [""], null),
              v.readCondition("contains", ["  "], null),
              v.readCondition("contains", [" ab "], null),
            ],
            bodies: [
              t.flagBody({ column: "a", op: "lt", value: 10.5 }),
              t.flagBody({ column: 'q"x', op: "between", value: [-0, 3], labels: ["in", "out"], name: "n" }),
              t.flagBody({ column: "c", op: "eq", value: "Tokyo" }),
            ],
            picker: [v.pickerValue("datetime", Date.UTC(2026, 9, 31, 15, 0, 1, 500)), v.pickerValue("time", 54_000_000), v.pickerValue("date", 0)],
          };
        }"""
    )
    assert found["reads"] == [
        {"value": 10.5},
        {"error": "Enter a number"},
        {"empty": True},
        {"error": "Enter a number"},
        {"value": 1_793_458_800_000},
        {"error": "Enter a date and time"},
        {"value": [1, 10]},
        {"error": "Make the range [lower, upper]"},
        {"empty": True},
        {"value": ""},
        {"empty": True},
        {"value": " ab "},
    ]
    assert found["bodies"] == [
        '{"column":"a","op":"lt","labels":null,"name":null,"value":10.5}',
        '{"column":"q\\"x","op":"between","labels":["in","out"],"name":"n","value":[-0.0,3]}',
        '{"column":"c","op":"eq","labels":null,"name":null,"value":"Tokyo"}',
    ]
    assert found["picker"] == ["2026-10-31T15:00:01.500", "15:00:00.000", "1970-01-01"]
    errors = js_page.evaluate(
        """async () => {
          const { labelsError } = await import("/static/js/flagdialog.js");
          return [["a", "b"], [" ", "b"], ["a ", " a"]].map((pair) => labelsError(pair));
        }"""
    )
    assert errors == [None, "Enter the value labels", "Make the two value labels different"]


def _places(page: Page, settings: dict, name: str) -> list[str]:
    return page.evaluate(
        """async ([settings, name]) => (await import("/static/js/flagdialog.js")).flagPlaces(settings, name)""",
        [settings, name],
    )


def test_the_places_that_use_a_column_in_their_order(js_page: Page) -> None:
    """The confirmation names the places of the settings that refer to the column, in their order; none for a column they do not use."""
    assert _places(js_page, SETTINGS, "a") == ["X", "Local filter", "Axis settings"]
    assert _places(js_page, SETTINGS, "s") == ["Symbol", "Legend settings"]
    assert _places(js_page, SETTINGS, "w") == ["Wrap", "Axis settings", "Legend settings"]
    assert _places(js_page, SETTINGS, "c") == ["Color"]
    assert _places(js_page, SETTINGS, "f") == ["Local filter"]
    assert _places(js_page, SETTINGS, "none") == []
    text = js_page.evaluate(
        """async () => (await import("/static/js/flagdialog.js")).deleteText("t_ge_10", ["Color", "Local filter"])"""
    )
    assert text == "Deleting t_ge_10 also removes it from these settings that use it: Color, Local filter"


def test_the_settings_without_a_column_and_the_names_removed(js_page: Page) -> None:
    """A column taken out leaves every place as `reconcile` takes one out; the names removed are taken out of settings applied until made again."""
    found = js_page.evaluate(
        """async (settings) => {
          const m = await import("/static/js/flagdialog.js");
          const without = m.withoutColumns(settings, ["c", "f"]);
          const deleted = new m.DeletedFlags();
          deleted.add("c");
          const stripped = deleted.strip(settings);
          deleted.forget("c", "categorical");
          const kept = deleted.strip(settings);
          return {
            without: without.dropped,
            color: without.settings.zones.encoding.color,
            filters: without.settings.filters.map((card) => card.name),
            stripped: stripped.dropped,
            keptColor: kept.settings.zones.encoding.color,
            kept: kept.dropped,
            given: settings.zones.encoding.color,
            text: m.droppedFlagsText(["a", "b"]),
          };
        }""",
        SETTINGS,
    )
    assert found["without"] == ["c", "f"]
    assert found["color"] is None
    assert found["filters"] == ["a"]
    assert found["stripped"] == ["c"]
    assert (found["keptColor"], found["kept"], found["given"]) == ("c", [], "c")
    assert found["text"] == "Removed the deleted flag columns: a, b"


def test_a_flag_made_again_of_another_kind_is_taken_out_of_the_settings_holding_the_old(js_page: Page) -> None:
    """A flag removed and made again of another kind (a flag by expression of numbers, Issue #534) is taken out of the settings that hold it of the kind before: a zone's column by its kind, temporal included, a filter card's by whether it is numeric; of the same kind, or of a kind not known, it stays."""
    found = js_page.evaluate(
        """async (settings) => {
          const m = await import("/static/js/flagdialog.js");
          const remade = (name, kind) => {
            const deleted = new m.DeletedFlags();
            deleted.add(name);
            deleted.forget(name, kind);
            return [deleted.has(name), deleted.strip(settings).dropped];
          };
          const again = new m.DeletedFlags();
          again.add("c");
          again.forget("c", "numeric");
          again.add("c");
          again.forget("c", "categorical");
          return {
            zone: [remade("c", "numeric"), remade("c", "categorical"), remade("c", null)],
            temporal: [remade("a", "datetime"), remade("a", "numeric")],
            card: [remade("f", "numeric"), remade("f", "datetime"), remade("f", "categorical")],
            again: again.strip(settings).dropped,
          };
        }""",
        SETTINGS,
    )
    assert found["zone"] == [[False, ["c"]], [False, []], [False, []]]
    assert found["temporal"] == [[False, ["a"]], [False, []]]
    assert found["card"] == [[False, ["f"]], [False, ["f"]], [False, []]]
    assert found["again"] == []


def test_the_reasons_the_flag_items_are_off(js_page: Page) -> None:
    """`Create flag…`, `Flag duplicates…` and `Transform column…` are of any column but a flag; `Delete flag` of a flag column, `Restore column` of a column transformed; all wait for a conversion, the removal and the restore for a plot too."""
    found = js_page.evaluate(
        """async () => {
          const { flagRefusals } = await import("/static/js/columnmenu.js");
          const idle = { plotting: false, converting: false };
          return [
            flagRefusals({ numeric: true, temporal: null, flag: false }, idle),
            flagRefusals({ numeric: true, temporal: "datetime", flag: false }, idle),
            flagRefusals({ numeric: false, temporal: null, flag: false }, idle),
            flagRefusals({ numeric: false, temporal: null, flag: true }, idle),
            flagRefusals({ numeric: false, temporal: null, flag: true }, { plotting: true, converting: false }),
            flagRefusals({ numeric: true, temporal: null, flag: false }, { plotting: true, converting: true }),
            flagRefusals({ numeric: true, temporal: null, flag: false, transformed: true }, idle),
            flagRefusals({ numeric: true, temporal: null, flag: false, transformed: true }, { plotting: true, converting: false }),
          ];
        }"""
    )
    plain = {"transform": [], "restore": ["Transformed columns only"]}
    flag = {"transform": ["Not for flag columns"], "restore": ["Transformed columns only"]}
    assert found == [
        {"create": [], "duplicate": [], "remove": ["Flag columns only"], **plain},
        {"create": [], "duplicate": [], "remove": ["Flag columns only"], **plain},
        {"create": [], "duplicate": [], "remove": ["Flag columns only"], **plain},
        {"create": ["Not for flag columns"], "duplicate": ["Not for flag columns"], "remove": [], **flag},
        {"create": ["Not for flag columns"], "duplicate": ["Not for flag columns"], "remove": ["Plotting"], "transform": ["Not for flag columns"], "restore": ["Transformed columns only", "Plotting"]},
        {
            "create": ["Converting"],
            "duplicate": ["Converting"],
            "remove": ["Flag columns only", "Plotting", "Converting"],
            "transform": ["Converting"],
            "restore": ["Transformed columns only", "Plotting", "Converting"],
        },
        {"create": [], "duplicate": [], "remove": ["Flag columns only"], "transform": [], "restore": []},
        {"create": [], "duplicate": [], "remove": ["Flag columns only", "Plotting"], "transform": [], "restore": ["Plotting"]},
    ]


# Opens the dialog of the column `window.flagColumn` (`Temperature`, a
# float, by default) on stubs of the server: `/api/flags` records each body
# and answers `window.flagAnswer` (`[status, body]`); `/api/summary` answers
# `window.flagSummary`; `/api/filter-levels` answers `window.flagLevels`.
OPEN = """async (column) => {
  const { FlagDialog } = await import("/static/js/flagdialog.js");
  window.flagBodies = [];
  window.flagAnswer = [200, { name: "Temperature_ge_10" }];
  window.flagSummary = { numeric: true, min: 0, max: 100, integer: false, temporal: null };
  window.flagLevels = { levels: [["Tokyo", 3], ["Toyama", 1]], truncated: false, n_levels: 2 };
  window.flagAsked = [];
  window.fetch = async (url, init) => {
    window.flagAsked.push(String(url));
    if (String(url).startsWith("/api/summary")) return new Response(JSON.stringify(window.flagSummary));
    if (String(url).startsWith("/api/filter-levels")) return new Response(JSON.stringify(window.flagLevels));
    window.flagBodies.push(JSON.parse(init.body));
    window.flagRaw = init.body;
    const [status, body] = window.flagAnswer;
    return new Response(JSON.stringify(body), { status });
  };
  document.getElementById("flag-under-test")?.remove();
  const dialog = document.createElement("dialog");
  dialog.id = "flag-under-test";
  document.body.append(dialog);
  window.flagsCreated = [];
  window.flagDialog = new FlagDialog(dialog, { created: (name) => { window.flagsCreated.push(name); } });
  window.flagDialog.open(column);
}"""

TEMPERATURE = {"name": "Temperature", "numeric": True, "temporal": None, "flag": False}


def _open(page: Page, column: dict) -> Page:
    page.evaluate(OPEN, column)
    return page


@pytest.fixture(autouse=True)
def _remove_dialog(js_page: Page) -> Iterator[None]:
    """Remove the dialog a test opened: a modal one left open makes the page of the next modules inert."""
    yield
    js_page.evaluate("document.getElementById('flag-under-test')?.remove()")


@pytest.fixture
def dialog(js_page: Page) -> Page:
    """Open the dialog of ``Temperature`` on the stubs of the server."""
    return _open(js_page, TEMPERATURE)


def _sent(**changed: object) -> dict:
    """Return the body of the flag of ``Temperature >= 10`` with `changed`."""
    return {"column": "Temperature", "op": "ge", "labels": None, "name": None, "value": 10, **changed}


def test_the_dialog_makes_a_flag_on_enter(dialog: Page) -> None:
    """`>=` by default; the values and the name follow the fields; a value that is no number is told and turns Create off; Enter sends the flag and closes."""
    root = dialog.locator("#flag-under-test")
    expect(root.locator(".flag-column")).to_have_text("Temperature")
    expect(root.locator(".flag-op")).to_have_value("ge")
    expect(root.locator(".flag-name")).to_have_value("Temperature_ge_")
    expect(root.locator(".flag-create")).to_be_disabled()
    value = root.locator(".flag-value")
    value.fill("abc")
    expect(root.locator(".flag-value-error")).to_have_text("Enter a number")
    expect(root.locator(".flag-create")).to_be_disabled()
    root.locator(".flag-op").select_option("lt")
    value.fill("10.0")
    expect(root.locator(".flag-value-error")).to_have_text("")
    expect(root.locator(".flag-name")).to_have_value("Temperature_lt_10")
    expect(root.locator(".flag-held")).to_have_value("< 10")
    expect(root.locator(".flag-other")).to_have_value(">= 10")
    root.locator(".flag-op").select_option("ge")
    value.press("Enter")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.flagBodies") == [_sent()]
    assert dialog.evaluate("window.flagsCreated") == ["Temperature_ge_10"]


def test_a_refusal_stays_in_the_dialog_and_cancel_makes_nothing(dialog: Page) -> None:
    """The server's refusal is told in the dialog, which stays open; Cancel closes it without a flag."""
    root = dialog.locator("#flag-under-test")
    dialog.evaluate("window.flagAnswer = [400, { detail: 'The same flag already exists: Temperature_ge_10' }]")
    root.locator(".flag-value").fill("10")
    root.locator(".flag-create").click()
    expect(root.locator(".flag-error")).to_have_text("The same flag already exists: Temperature_ge_10")
    expect(root).to_be_visible()
    root.locator(".flag-cancel").click()
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.flagsCreated") == []


def test_a_flag_waiting_for_its_answer_is_not_sent_again(dialog: Page) -> None:
    """While the answer waits, Enter and Create send nothing more; the answer then closes the dialog and the flag is made once."""
    dialog.evaluate(
        """() => {
          const answer = window.fetch;
          window.fetch = async (url, init) => {
            if (String(url) === "/api/flags") await new Promise((resolve) => { window.releaseFlag = resolve; });
            return answer(url, init);
          };
        }"""
    )
    root = dialog.locator("#flag-under-test")
    value = root.locator(".flag-value")
    value.fill("10")
    value.press("Enter")
    expect(root.locator(".flag-create")).to_be_disabled()
    value.press("Enter")
    dialog.evaluate("window.releaseFlag()")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.flagBodies") == [_sent()]
    assert dialog.evaluate("window.flagsCreated") == ["Temperature_ge_10"]


def test_the_dialog_stays_open_while_the_answer_waits(dialog: Page) -> None:
    """While the answer waits, Cancel is off and Escape does not close the dialog; the answer then closes it and the flag made is told (Issue #704)."""
    dialog.evaluate(
        """() => {
          const answer = window.fetch;
          window.fetch = async (url, init) => {
            if (String(url) === "/api/flags") await new Promise((resolve) => { window.releaseFlag = resolve; });
            return answer(url, init);
          };
        }"""
    )
    root = dialog.locator("#flag-under-test")
    root.locator(".flag-value").fill("10")
    root.locator(".flag-create").click()
    expect(root.locator(".flag-cancel")).to_be_disabled()
    dialog.keyboard.press("Escape")
    expect(root).to_be_visible()
    dialog.evaluate("window.releaseFlag()")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.flagsCreated") == ["Temperature_ge_10"]
    dialog.evaluate("window.flagDialog.open({name: 'Temperature', numeric: true, temporal: null, flag: false})")
    expect(root.locator(".flag-cancel")).to_be_enabled()


def test_minus_zero_is_written_and_sent_as_minus_zero(dialog: Page) -> None:
    """-0 is `-0` in the name, as Python's repr writes it, and goes as `-0.0`, which `JSON.stringify` would write as 0."""
    root = dialog.locator("#flag-under-test")
    root.locator(".flag-value").fill("-0")
    expect(root.locator(".flag-name")).to_have_value("Temperature_ge_-0")
    root.locator(".flag-value").press("Enter")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.flagRaw") == '{"column":"Temperature","op":"ge","labels":null,"name":null,"value":-0.0}'
    assert dialog.evaluate("Object.is(window.flagBodies[0].value, -0)")


def test_fields_typed_in_are_kept_and_a_blank_one_follows_again(dialog: Page) -> None:
    """The values and the name typed in stay as the condition changes; one typed blank is filled again once left, and follows the condition."""
    root = dialog.locator("#flag-under-test")
    value, held, other, name = (root.locator(c) for c in (".flag-value", ".flag-held", ".flag-other", ".flag-name"))
    value.fill("10")
    held.fill("warm")
    name.fill("hot")
    value.fill("20")
    expect(held).to_have_value("warm")
    expect(other).to_have_value("< 20")
    expect(name).to_have_value("hot")
    name.fill("")
    expect(name).to_have_value("")
    other.click()
    expect(name).to_have_value("Temperature_ge_20")
    value.fill("30")
    expect(name).to_have_value("Temperature_ge_30")
    root.locator(".flag-create").click()
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.flagBodies") == [_sent(value=30, labels=["warm", "< 30"])]


def test_values_alike_turn_create_off(dialog: Page) -> None:
    """Values typed alike are told and turn Create off; told apart, Create is on again."""
    root = dialog.locator("#flag-under-test")
    root.locator(".flag-value").fill("10")
    root.locator(".flag-held").fill("x")
    root.locator(".flag-other").fill(" x ")
    expect(root.locator(".flag-label-error")).to_have_text("Make the two value labels different")
    expect(root.locator(".flag-create")).to_be_disabled()
    root.locator(".flag-other").fill("y")
    expect(root.locator(".flag-label-error")).to_have_text("")
    expect(root.locator(".flag-create")).to_be_enabled()


def test_a_range_follows_its_slider(dialog: Page) -> None:
    """`between` shows two fields and a slider of two thumbs over the column's range; a reversed range is told; a thumb moved writes its field."""
    root = dialog.locator("#flag-under-test")
    expect(root.locator(".flag-slider input[type=range]")).to_have_count(1)
    root.locator(".flag-op").select_option("between")
    fields = root.locator(".flag-value")
    expect(fields).to_have_count(2)
    expect(root.locator(".flag-slider input[type=range]")).to_have_count(2)
    fields.nth(0).fill("10")
    fields.nth(1).fill("5")
    expect(root.locator(".flag-value-error")).to_have_text("Make the range [lower, upper]")
    expect(root.locator(".flag-create")).to_be_disabled()
    root.locator(".flag-slider input[type=range]").nth(1).evaluate(
        "(thumb) => { thumb.value = 500; thumb.dispatchEvent(new Event('input')); }"
    )
    expect(fields.nth(1)).to_have_value("50")
    expect(root.locator(".flag-name")).to_have_value("Temperature_between_10_50")
    expect(root.locator(".flag-held")).to_have_value("in [10, 50]")
    root.locator(".flag-create").click()
    assert dialog.evaluate("window.flagBodies") == [_sent(op="between", value=[10, 50])]


def test_a_datetime_is_typed_as_text_or_picked(js_page: Page) -> None:
    """A datetime column's field reads the filter's text; its button opens the browser's picker at the value typed, and a value picked is written back as text."""
    js_page.evaluate("HTMLInputElement.prototype.showPicker = function () { window.picked = [this.type, this.value]; }")
    _open(js_page, {"name": "at", "numeric": True, "temporal": "datetime", "flag": False})
    root = js_page.locator("#flag-under-test")
    value = root.locator(".flag-value")
    value.fill("2026-10-31 15:00")
    expect(root.locator(".flag-name")).to_have_value("at_ge_2026-10-31 15:00")
    root.locator(".flag-picker").click()
    # Chrome writes the value without the zero seconds.
    assert js_page.evaluate("window.picked") == ["datetime-local", "2026-10-31T15:00"]
    root.locator(".flag-picker-input").evaluate(
        "(input) => { input.value = '2026-11-01T09:30'; input.dispatchEvent(new Event('change')); }"
    )
    expect(value).to_have_value("2026-11-01 09:30:00.000000")
    expect(root.locator(".flag-held")).to_have_value(">= 2026-11-01 09:30")
    value.fill("tomorrow")
    expect(root.locator(".flag-value-error")).to_have_text("Enter a date and time")


def test_a_categorical_column_takes_a_text_with_candidates(js_page: Page) -> None:
    """A categorical column offers `=`, `!=` and `contains`; text typed for `=` lists the levels holding it, and one picked fills the field; the text may be empty."""
    _open(js_page, {"name": "city", "numeric": False, "temporal": None, "flag": False})
    root = js_page.locator("#flag-under-test")
    expect(root.locator(".flag-op option")).to_have_text(["=", "!=", "contains"])
    expect(root.locator(".flag-slider")).to_be_empty()
    expect(root.locator(".flag-create")).to_be_enabled()
    expect(root.locator(".flag-name")).to_have_value("city_eq_")
    root.locator(".flag-value").fill("To")
    expect(root.locator(".flag-candidate")).to_have_text(["Tokyo", "Toyama"])
    root.locator(".flag-candidate").first.click()
    expect(root.locator(".flag-value")).to_have_value("Tokyo")
    expect(root.locator(".flag-name")).to_have_value("city_eq_Tokyo")
    expect(root.locator(".flag-other")).to_have_value("!= Tokyo")
    assert not any(url.startswith("/api/summary") for url in js_page.evaluate("window.flagAsked"))
    root.locator(".flag-op").select_option("contains")
    root.locator(".flag-value").fill(" ")
    expect(root.locator(".flag-create")).to_be_disabled()


def test_another_column_opens_with_nothing_typed(dialog: Page) -> None:
    """What was typed for a column, then cancelled, is not the value of the next column opened."""
    root = dialog.locator("#flag-under-test")
    root.locator(".flag-value").fill("abc")
    expect(root.locator(".flag-value-error")).to_have_text("Enter a number")
    root.locator(".flag-cancel").click()
    dialog.evaluate("window.flagDialog.open({ name: 'city', numeric: false, temporal: null, flag: false })")
    expect(root.locator(".flag-value")).to_have_value("")
    expect(root.locator(".flag-value-error")).to_have_text("")
    expect(root.locator(".flag-name")).to_have_value("city_eq_")
    root.locator(".flag-cancel").click()
    dialog.evaluate("window.flagDialog.open({ name: 'Temperature', numeric: true, temporal: null, flag: false })")
    expect(root.locator(".flag-value")).to_have_value("")
    expect(root.locator(".flag-create")).to_be_disabled()
