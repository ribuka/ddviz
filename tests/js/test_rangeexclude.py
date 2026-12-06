"""JS: rangeexclude.js and its entries (Issue #493): what Exclude and Include send, why they cannot be pressed, the table's `Ex` button, the two items of the plot's menu, and the key of the rows of the automatic ranges."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

INDEX = Path(__file__).parents[2] / "src" / "ddviz" / "static" / "index.html"
# A selection with rows, held for the result drawn, nothing in flight.
READY = {"selected": True, "gathering": False, "rows": 3, "plotting": False, "converting": False}
FLAGGED = {"range_excluded": {"kind": "selection", "base": "included", "labels": ["excluded"]}}


def _blocked(page: Page, include: bool, state: dict, flags: dict) -> str:
    return page.evaluate(
        """async ([include, state, flags]) => {
          const m = await import("/static/js/rangeexclude.js");
          return m.exclusionBlocked(include, state, () => flags);
        }""",
        [include, state, flags],
    )


def test_exclude_and_include_send_the_flag_and_its_values(js_page: Page) -> None:
    """Exclude makes or paints `excluded` over `included`; Include paints `included`; a refusal comes back as its detail."""
    sent = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/rangeexclude.js");
          const bodies = [];
          let status = 200;
          window.fetch = async (url, init) => {
            bodies.push([url, JSON.parse(init.body)]);
            const body = status === 200 ? { name: "range_excluded", merged: false } : { detail: "既にある列名です：range_excluded" };
            return new Response(JSON.stringify(body), { status });
          };
          const answers = [await m.sendExclusion(false), await m.sendExclusion(true)];
          status = 400;
          answers.push(await m.sendExclusion(false));
          return { bodies, answers };
        }"""
    )
    exclude = {"label": "excluded", "base": "included", "name": "range_excluded"}
    include = {"label": "included", "base": None, "name": "range_excluded"}
    assert sent["bodies"] == [
        ["/api/flags/selection", exclude],
        ["/api/flags/selection", include],
        ["/api/flags/selection", exclude],
    ]
    assert sent["answers"] == [None, None, "既にある列名です：range_excluded"]


def test_why_exclude_and_include_cannot_be_pressed(js_page: Page) -> None:
    """Both have the reasons of a flag of the selected rows; Include also needs the flag among the flags of the selected rows."""
    assert _blocked(js_page, False, READY, {}) == ""
    assert _blocked(js_page, True, READY, FLAGGED) == ""
    assert _blocked(js_page, True, READY, {}) == "自動範囲から除外した行がありません"
    condition = {"range_excluded": {"kind": "condition", "labels": ["a", "b"]}}
    assert _blocked(js_page, True, READY, condition) == "自動範囲から除外した行がありません"
    none = {**READY, "selected": False, "plotting": True}
    assert _blocked(js_page, False, none, FLAGGED) == "範囲選択がありません、描画中"
    assert _blocked(js_page, True, none, {}) == "範囲選択がありません、描画中、自動範囲から除外した行がありません"
    assert _blocked(js_page, False, {**READY, "rows": 0}, {}) == "選んだ行がありません"
    assert _blocked(js_page, True, {**READY, "gathering": True, "converting": True}, FLAGGED) == "選んだ行を集約中、変換中"


def test_the_tables_button_is_off_with_its_reason(js_page: Page) -> None:
    """The `Ex` button of the app's markup sits left of `F`; off, its title is the reason; on, what it does."""
    states = js_page.evaluate(
        """async (html) => {
          const m = await import("/static/js/rangeexclude.js");
          const markup = new DOMParser().parseFromString(html, "text/html");
          const bar = markup.querySelector(".table-bar");
          const button = bar.querySelector(".table-exclude");
          const order = [...bar.querySelectorAll("button")].map((b) => b.className);
          const states = [];
          for (const reason of ["範囲選択がありません", ""]) {
            m.showExcludeButton(button, reason);
            states.push({ disabled: button.disabled, title: button.title });
          }
          return { order, text: button.textContent, label: button.getAttribute("aria-label"), states };
        }""",
        INDEX.read_text(encoding="utf-8"),
    )
    order = states["order"]
    assert order.index("table-exclude") + 1 == order.index("table-flag")
    assert states["text"] == "Ex"
    assert states["label"] == "選んだ行を自動範囲から除外する"
    assert states["states"] == [
        {"disabled": True, "title": "範囲選択がありません"},
        {"disabled": False, "title": "選んだ行を自動範囲から除外する"},
    ]


# Opens the plot's menu on a stub figure, Include off for `reason`, and
# returns its rows (text, disabled, title), then clicks Exclude and Include
# and returns what they painted.
MENU = """async (reason) => {
  const { openPlotMenu } = await import("/static/js/plotmenu.js");
  const gd = document.createElement("div");
  gd._fullLayout = { dragmode: "select" };
  document.body.append(gd);
  const painted = [];
  const open = () => openPlotMenu(
    new MouseEvent("contextmenu", { clientX: 10, clientY: 10 }),
    gd,
    { setDragMode: () => {}, resetAxes: () => {} },
    { available: () => true, copy: () => {} },
    { blocked: () => "", open: () => {} },
    { blocked: (include) => (include ? reason : ""), paint: (include) => painted.push(include) },
  );
  try {
    open();
    const rows = [...document.querySelectorAll(".plot-menu > *")].map((row) => ({
      text: row.textContent, disabled: row.disabled ?? null, title: row.title ?? "",
    }));
    const pick = (text) => [...document.querySelectorAll(".plot-menu .scale-menu-item")].find((b) => b.textContent === text).click();
    pick("Exclude selection from auto range");
    open();
    pick("Include selection in auto range");
    return { rows, painted, open: document.querySelector(".plot-menu") !== null };
  } finally {
    document.querySelector(".plot-menu")?.remove();
    gd.remove();
  }
}"""


def test_the_plot_menu_has_exclude_and_include_under_the_flag(js_page: Page) -> None:
    """Exclude and Include follow `Create flag from selection…`; Include off says why; each paints its own."""
    result = js_page.evaluate(MENU, "")
    texts = [r["text"] for r in result["rows"]]
    at = texts.index("Create flag from selection…")
    assert texts[at + 1 :] == ["Exclude selection from auto range", "Include selection in auto range"]
    assert result["painted"] == [False, True]
    off = js_page.evaluate(MENU, "自動範囲から除外した行がありません")
    exclude, include = off["rows"][-2:]
    assert (exclude["disabled"], exclude["title"]) == (False, "")
    assert (include["disabled"], include["title"]) == (True, "自動範囲から除外した行がありません")
    # A disabled item does nothing.
    assert off["painted"] == [False]


def test_the_key_of_the_rows_of_the_automatic_ranges(js_page: Page) -> None:
    """The key holds the filter, in any order, and whether rows are left out; a result's comes from its meta."""
    keys = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/rangeexclude.js");
          const a = { column: "a", range: [0, 1] };
          const b = { column: "b", levels: ["p"] };
          return [
            m.rowsKey([a, b], true) === m.rowsKey([b, a], true),
            m.rowsKey([a], true) === m.rowsKey([a], false),
            m.resultRowsKey({ filters: [a], range_exclude: true }) === m.rowsKey([a], true),
            m.resultRowsKey({ filters: [], range_exclude: false }) === m.rowsKey([], false),
          ];
        }"""
    )
    assert keys == [True, False, True, True]
