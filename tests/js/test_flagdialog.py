"""JS: flagdialog.js, the flag columns' parts (Issue #387): the threshold written as the server writes it, the dialog's preview and checks, the places of the settings that use a column, the settings without it, the names removed, and the reasons the column menu's items are off (columnmenu.js)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

from tests.js.test_drawfile import SETTINGS
from tests.shared.test_flag_names import VALUE_TEXTS

pytestmark = pytest.mark.js


def test_the_threshold_is_written_as_the_server_writes_it(js_page: Page) -> None:
    """`flagValueText` gives the server's `value_text` for every value of its table."""
    found = js_page.evaluate(
        """async (values) => {
          const { flagValueText } = await import("/static/js/flagdialog.js");
          return values.map((v) => flagValueText(v));
        }""",
        [value for value, _ in VALUE_TEXTS],
    )
    assert found == [text for _, text in VALUE_TEXTS]


def test_the_preview_and_the_threshold_read(js_page: Page) -> None:
    """The preview is the name of the flag, cut after the operator while the value is unread; a value is a finite number as the axis dialog reads one."""
    found = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/flagdialog.js");
          return {
            previews: [m.flagPreview("Temperature", "ge", 10), m.flagPreview("Temperature", "lt", -3), m.flagPreview("T", "ge", null)],
            reads: [" 10.50 ", "abc", "", "Infinity", "1e-5"].map((t) => m.readThreshold(t)),
          };
        }"""
    )
    assert found["previews"] == ["Temperature_ge_10", "Temperature_lt_-3", "T_ge_"]
    assert found["reads"] == [
        {"value": 10.5},
        {"error": "数値を入れてください"},
        {"error": "数値を入れてください"},
        {"error": "数値を入れてください"},
        {"value": 0.00001},
    ]


def _places(page: Page, settings: dict, name: str) -> list[str]:
    return page.evaluate(
        """async ([settings, name]) => (await import("/static/js/flagdialog.js")).flagPlaces(settings, name)""",
        [settings, name],
    )


def test_the_places_that_use_a_column_in_their_order(js_page: Page) -> None:
    """The confirmation names the places of the settings that refer to the column, in their order; none for a column they do not use."""
    assert _places(js_page, SETTINGS, "a") == ["X", "Local filter", "軸の設定"]
    assert _places(js_page, SETTINGS, "s") == ["Symbol", "凡例の設定"]
    assert _places(js_page, SETTINGS, "w") == ["Wrap", "軸の設定", "凡例の設定"]
    assert _places(js_page, SETTINGS, "c") == ["Color"]
    assert _places(js_page, SETTINGS, "f") == ["Local filter"]
    assert _places(js_page, SETTINGS, "none") == []
    text = js_page.evaluate(
        """async () => (await import("/static/js/flagdialog.js")).deleteText("t_ge_10", ["Color", "Local filter"])"""
    )
    assert text == "t_ge_10 を削除します。使っている次の設定から外します：Color、Local filter"


def test_the_settings_without_a_column_and_the_names_removed(js_page: Page) -> None:
    """A column taken out leaves every place as `reconcile` takes one out; the names removed are taken out of settings applied until made again."""
    found = js_page.evaluate(
        """async (settings) => {
          const m = await import("/static/js/flagdialog.js");
          const without = m.withoutColumns(settings, ["c", "f"]);
          const deleted = new m.DeletedFlags();
          deleted.add("c");
          const stripped = deleted.strip(settings);
          deleted.forget("c");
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
    assert found["text"] == "削除したフラグ列を外しました：a, b"


def test_the_reasons_the_flag_items_are_off(js_page: Page) -> None:
    """`Create flag…` is of a number not temporal; `Delete flag` of a flag column; both wait for a conversion, the removal for a plot too."""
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
          ];
        }"""
    )
    assert found == [
        {"create": [], "remove": ["フラグ列だけ"]},
        {"create": ["日時の列は対象外"], "remove": ["フラグ列だけ"]},
        {"create": ["数値の列だけ"], "remove": ["フラグ列だけ"]},
        {"create": ["数値の列だけ"], "remove": []},
        {"create": ["数値の列だけ"], "remove": ["描画中"]},
        {"create": ["変換中"], "remove": ["フラグ列だけ", "描画中", "変換中"]},
    ]


# Opens the dialog of the column `Temperature` on a stub of `/api/flags`:
# it records each body and answers `window.flagAnswer` (`[status, body]`).
OPEN = """async () => {
  const { FlagDialog } = await import("/static/js/flagdialog.js");
  window.flagBodies = [];
  window.flagAnswer = [200, { name: "Temperature_ge_10" }];
  window.fetch = async (url, init) => {
    window.flagBodies.push(JSON.parse(init.body));
    window.flagRaw = init.body;
    const [status, body] = window.flagAnswer;
    return new Response(JSON.stringify(body), { status });
  };
  const dialog = document.createElement("dialog");
  dialog.id = "flag-under-test";
  document.body.append(dialog);
  window.flagsCreated = [];
  const flags = new FlagDialog(dialog, { created: (name) => { window.flagsCreated.push(name); } });
  flags.open("Temperature");
}"""


@pytest.fixture
def dialog(js_page: Page) -> Iterator[Page]:
    """Open the dialog on the stub of the server; remove it after."""
    js_page.evaluate(OPEN)
    yield js_page
    js_page.evaluate("document.getElementById('flag-under-test').remove()")


def test_the_dialog_makes_a_flag_on_enter(dialog: Page) -> None:
    """`>=` by default; the preview follows the fields; a value that is no number is told and turns Create off; Enter sends the flag and closes."""
    root = dialog.locator("#flag-under-test")
    expect(root.locator(".flag-column")).to_have_text("Temperature")
    expect(root.locator(".flag-op")).to_have_value("ge")
    expect(root.locator(".flag-preview")).to_have_text("Temperature_ge_")
    expect(root.locator(".flag-create")).to_be_disabled()
    value = root.locator(".flag-value")
    value.fill("abc")
    expect(root.locator(".flag-value-error")).to_have_text("数値を入れてください")
    expect(root.locator(".flag-create")).to_be_disabled()
    root.locator(".flag-op").select_option("lt")
    value.fill("10.0")
    expect(root.locator(".flag-value-error")).to_have_text("")
    expect(root.locator(".flag-preview")).to_have_text("Temperature_lt_10")
    root.locator(".flag-op").select_option("ge")
    value.press("Enter")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.flagBodies") == [{"column": "Temperature", "op": "ge", "value": 10}]
    assert dialog.evaluate("window.flagsCreated") == ["Temperature_ge_10"]


def test_a_refusal_stays_in_the_dialog_and_cancel_makes_nothing(dialog: Page) -> None:
    """The server's refusal is told in the dialog, which stays open; Cancel closes it without a flag."""
    root = dialog.locator("#flag-under-test")
    dialog.evaluate("window.flagAnswer = [400, { detail: '同じフラグがあります：Temperature_ge_10' }]")
    root.locator(".flag-value").fill("10")
    root.locator(".flag-create").click()
    expect(root.locator(".flag-error")).to_have_text("同じフラグがあります：Temperature_ge_10")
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
            await new Promise((resolve) => { window.releaseFlag = resolve; });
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
    assert dialog.evaluate("window.flagBodies") == [{"column": "Temperature", "op": "ge", "value": 10}]
    assert dialog.evaluate("window.flagsCreated") == ["Temperature_ge_10"]


def test_minus_zero_is_written_and_sent_as_minus_zero(dialog: Page) -> None:
    """-0 is `-0` in the preview, as Python's repr writes it, and goes as `-0.0`, which `JSON.stringify` would write as 0."""
    root = dialog.locator("#flag-under-test")
    root.locator(".flag-value").fill("-0")
    expect(root.locator(".flag-preview")).to_have_text("Temperature_ge_-0")
    root.locator(".flag-value").press("Enter")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.flagRaw") == '{"column":"Temperature","op":"ge","value":-0.0}'
    assert dialog.evaluate("Object.is(window.flagBodies[0].value, -0)")
    bodies = dialog.evaluate(
        """async () => {
          const { flagBody } = await import("/static/js/flagdialog.js");
          return [flagBody("a", "lt", 10.5), flagBody('q"x', "ge", -3)];
        }"""
    )
    assert bodies == ['{"column":"a","op":"lt","value":10.5}', '{"column":"q\\"x","op":"ge","value":-3}']
