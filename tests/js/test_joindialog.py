"""JS: joindialog.js, the join dialog's parts: the pairs of keys, `Join` enabled, the column of the same name (Issue #344), the columns to add (Issue #358), the dry run, the cancel of a wait and the save of the rows of both tables (Issue #379), the read without `読む`, the columns cast behind a warning, the dry run's table and the save's menu (Issue #451)."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

from tests.waits import nothing_happens_within

pytestmark = pytest.mark.js

# Opens the dialog, with the page's stylesheet, on a stub of the server: the
# input has `label`, `color` and `x`, the table to join `label_1`, `label_2`,
# `label`, `score` and `color`. The searches list 2 columns at most, the one
# named `exact` first, as the server does; a read answers a file a path, its
# columns cast `window.sourceCasts`, and while `window.holdReads` waits until
# its resolver in `window.readReleases` is called; `/api/join` answers 400
# for the key `color`;
# `/api/join/check` answers `CHECKED`; both record each body and, after
# `window.holdNext = <path>`, wait for `window.release(status, body)`.
# `/api/join/cancel` counts its calls, and fails while `window.cancelFails`.
# The saves (`saves.js`) record each start, held after `window.holdSave`
# until `window.saveDone()`. With `window.withChoose`, the dialog is the
# window's: `choose(kind)` records the kind in `window.chooseCalls` and
# answers the next of `window.chooseAnswers` (null when none is left).
# What the stub's dry run answers: 2 sets of the input's keys match none, none of the joined table's.
CHECKED = {
    "rows": 2000,
    "matched": 1500,
    "right_rows": 1500,
    "right_matched": 1200,
    "left_unmatched": {"sets": 2, "top": [{"values": ["B"], "rows": 400}, {"values": [None], "rows": 100}]},
    "right_unmatched": {"sets": 0, "top": []},
}
OPEN = """async () => {
  const { JoinDialog } = await import("/static/js/joindialog.js");
  const CHECKED = __CHECKED__;
  const columns = {
    "/api/columns": ["label", "color", "x"],
    "/api/join/columns": ["label_1", "label_2", "label", "score", "color"],
  };
  window.joinBodies = [];
  window.reads = [];
  window.holdReads = false;
  window.readReleases = [];
  window.sourceCasts = [];
  window.chooseCalls = [];
  window.chooseAnswers = [];
  window.fetch = async (url, init) => {
    const answer = (body, status = 200) => new Response(JSON.stringify(body), { status });
    const [path, query] = String(url).split("?");
    if (path in columns) {
      const params = new URLSearchParams(query);
      const q = params.get("q").toLowerCase();
      const found = columns[path].filter((name) => name.includes(q));
      found.sort((a, b) => (a !== params.get("exact")) - (b !== params.get("exact")));
      const listed = found.slice(0, 2).map((name) => ({ name, dtype: "String", numeric: false, temporal: false }));
      return answer({ total: columns[path].length, matched: found.length, columns: listed });
    }
    if (path === "/api/join/cancel") {
      window.cancels++;
      if (window.cancelFails) throw new TypeError("Failed to fetch");
      return new Response(null, { status: 204 });
    }
    const body = JSON.parse(init.body);
    if (path === "/api/join/source") {
      window.reads.push(body);
      if (window.holdReads) await new Promise((resolve) => window.readReleases.push(resolve));
      return answer({ paths: body.paths, files: body.paths.length, rows: 1500, columns: 5, casts: window.sourceCasts });
    }
    (path === "/api/join/check" ? window.checkBodies : window.joinBodies).push(body);
    if (window.holdNext === path) {
      window.holdNext = null;
      const [status, held] = await new Promise((resolve) => { window.release = (...given) => resolve(given); });
      if (status !== 200) return answer(held, status);
    }
    if (path === "/api/join/check") return answer(window.checked);
    if (body.keys.some((key) => key.left === "color")) return answer({ detail: "Keys repeat in the table to join" }, 400);
    return answer({ added: ["_joined", "score"], rows: 2000, matched: 1500 });
  };
  window.checkBodies = [];
  window.cancels = 0;
  window.cancelFails = false;
  window.holdNext = null;
  window.checked = CHECKED;
  window.answered = 0;
  window.saveStarts = [];
  window.holdSave = false;
  const saves = {
    running: false,
    closeHistory() {},
    async start(format, request) {
      window.saveStarts.push([format, request]);
      if (window.holdSave) await new Promise((resolve) => { window.saveDone = resolve; });
    },
  };
  const style = document.createElement("link");
  Object.assign(style, { rel: "stylesheet", href: "/static/app.css", id: "join-style" });
  await new Promise((resolve) => { style.onload = resolve; document.head.append(style); });
  const dialog = document.createElement("dialog");
  dialog.id = "join-under-test";
  document.body.append(dialog);
  window.joinDone = null;
  const choose = window.withChoose
    ? async (kind) => { window.chooseCalls.push(kind); return window.chooseAnswers.shift() ?? null; }
    : null;
  const join = new JoinDialog(dialog, {
    choose,
    joined: (answer, kind, sameNames) => { window.joinDone = [answer, kind, sameNames]; },
    answered: () => { window.answered++; },
    saves,
  });
  window.joinDialog = join;
  join.open();
}""".replace("__CHECKED__", json.dumps(CHECKED))


def _open(page: Page, with_choose: bool) -> Iterator[Page]:
    """Open the dialog on the stub of the server, the window's with `with_choose`; remove it after."""
    page.evaluate(f"window.withChoose = {json.dumps(with_choose)}")
    page.evaluate(OPEN)
    yield page
    page.evaluate("document.getElementById('join-under-test').remove(); document.getElementById('join-style').remove()")


@pytest.fixture
def dialog(js_page: Page) -> Iterator[Page]:
    """Open a browser's dialog (the field of the paths) on the stub of the server; remove it after."""
    yield from _open(js_page, False)


@pytest.fixture
def window_dialog(js_page: Page) -> Iterator[Page]:
    """Open the window's dialog (the OS dialog, `choose`) on the stub of the server; remove it after."""
    yield from _open(js_page, True)


def _read(page: Page) -> None:
    """Enter two paths and wait for them to be read, once the typing pauses."""
    page.locator("#join-under-test .join-paths").fill(" a.parquet \n\n b.parquet ")
    expect(page.locator("#join-under-test .join-source-result")).to_have_text("2 files, 1,500 rows, 5 columns")


def _pick(page: Page, row: int, side: int, typed: str, name: str) -> None:
    """Type `typed` in a key's field and pick `name` among the candidates."""
    field = page.locator("#join-under-test .join-key").nth(row).locator(".join-key-input").nth(side)
    field.fill(typed)
    page.locator(f'#join-under-test .join-candidate[data-name="{name}"]').click()
    expect(field).to_have_value(name)


def _check(page: Page) -> None:
    """Press `Dry run` and wait for what the dry run found."""
    page.locator("#join-under-test .join-check-run").click()
    expect(page.locator("#join-under-test .join-check-table")).to_be_visible()


def _state(page: Page) -> dict:
    """Return the keys' fields, whether each is disabled and confirmed, and the buttons' states."""
    return page.evaluate(
        """() => {
          const dialog = document.getElementById("join-under-test");
          const disabled = (s) => [...dialog.querySelectorAll(s)].map((e) => e.disabled);
          return {
            fields: [...dialog.querySelectorAll(".join-keys .join-key-input")].map((e) => [e.value, e.disabled, e.classList.contains("confirmed")]),
            remove: disabled(".join-remove-key"),
            add: dialog.querySelector(".join-add-key").disabled,
            join: dialog.querySelector(".join-run").disabled,
            check: dialog.querySelector(".join-check-run").disabled,
            keysHidden: dialog.querySelector(".join-keys-section").hidden,
          };
        }"""
    )


def test_the_texts_and_when_it_may_join(js_page: Page) -> None:
    """The paths, the table read, the toast, and `Join` enabled by the kind and the keys."""
    result = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/joindialog.js");
          return {
            paths: m.parsePaths("  a.parquet\\r\\n\\n   \\nb c.parquet  \\n"),
            source: m.sourceText({ files: 2, rows: 1234567, columns: 1200 }),
            byKey: m.joinedText({ added: ["a", "b", "c"], rows: 2003, matched: 1500 }, "key"),
            none: m.joinedText({ added: ["a"], rows: 0, matched: 0 }, "key"),
            byRows: m.joinedText({ added: ["a", "b"], rows: 10, matched: 10 }, "rows"),
            skippedByKey: m.joinedText({ added: ["a", "b", "c"], rows: 2003, matched: 1500, skipped: ["d", "e"] }, "key", "skip"),
            skippedByRows: m.joinedText({ added: ["a"], rows: 10, matched: 10, skipped: Array(1200).fill("d") }, "rows", "skip"),
            noneSkipped: m.joinedText({ added: ["a"], rows: 10, matched: 10, skipped: [] }, "rows", "skip"),
            equalByKey: m.joinedText({ added: ["a", "b"], rows: 4, matched: 2, skipped: ["d"] }, "key", "skip_equal"),
            equalByRows: m.joinedText({ added: ["a"], rows: 10, matched: 10, skipped: Array(1200).fill("d") }, "rows", "skip_equal"),
            noneEqual: m.joinedText({ added: ["a"], rows: 10, matched: 10, skipped: [] }, "rows", "skip_equal"),
            columnsPicked: m.joinedText({ added: ["a"], rows: 10, matched: 10, skipped: [] }, "rows", null),
            comparing: [
              m.comparingText({ type: "progress", stage: "compare", done: 0, total: 10, column: "temp" }),
              m.comparingText({ type: "progress", stage: "compare", done: 1199, total: 1200, column: "lot id" }),
            ],
            picked: [
              m.joinReady(true, "rows", [], []),
              m.joinReady(true, "rows", [], ["a", null]),
              m.joinReady(true, "rows", [], ["a", "b"]),
              m.joinReady(true, "key", [{ left: "a", right: "a" }], [null]),
              m.joinReady(true, "key", [{ left: "a", right: "a" }], ["b"], true),
              m.joinReady(true, "key", [{ left: "a", right: null }], ["b"], true),
              m.joinReady(false, "rows", [], ["b"]),
            ],
            ready: [
              m.joinReady(false, "rows", []),
              m.joinReady(true, "rows", [{ left: null, right: null }]),
              m.joinReady(true, "key", [{ left: "a", right: "a" }], null, true),
              m.joinReady(true, "key", [{ left: "a", right: "a" }, { left: "b", right: null }], null, true),
              m.joinReady(true, "key", [], null, true),
            ],
            // By keys, only after a dry run of them; by rows, without one.
            checked: [
              m.joinReady(true, "key", [{ left: "a", right: "a" }]),
              m.joinReady(true, "key", [{ left: "a", right: "a" }], null, false),
              m.joinReady(false, "key", [{ left: "a", right: "a" }], null, true),
              m.joinReady(true, "rows", [], null, false),
            ],
          };
        }"""
    )
    assert result == {
        "paths": ["a.parquet", "b c.parquet"],
        "source": "2 files, 1,234,567 rows, 1,200 columns",
        "byKey": "Joined 3 columns. 74.9% of the rows of the original table matched.",
        "none": "Joined 1 column. 0.0% of the rows of the original table matched.",
        "byRows": "Joined 2 columns.",
        "skippedByKey": "Joined 3 columns. 74.9% of the rows of the original table matched. Did not keep 2 columns with the same name as in the original table.",
        "skippedByRows": "Joined 1 column. Did not keep 1,200 columns with the same name as in the original table.",
        "noneSkipped": "Joined 1 column.",
        "equalByKey": "Joined 2 columns. 50.0% of the rows of the original table matched. Did not keep 1 column with the same name and values as in the original table.",
        "equalByRows": "Joined 1 column. Did not keep 1,200 columns with the same name and values as in the original table.",
        "noneEqual": "Joined 1 column.",
        "columnsPicked": "Joined 1 column.",
        "comparing": [
            "Comparing columns with the same name (1 / 10)",
            "Comparing columns with the same name (1200 / 1200)",
        ],
        "picked": [False, False, True, False, True, False, False],
        "ready": [False, True, True, False, False],
        "checked": [False, False, False, True],
    }


def test_the_keys_wait_for_the_read_and_rows_are_added_and_removed(dialog: Page) -> None:
    """Before the read the keys are disabled; after it, `+ Add key` adds a row and `×` removes one, never the last."""
    page = dialog
    assert page.locator("#join-under-test .join-paths").evaluate("(e) => e === document.activeElement")
    assert _state(page) == {
        "fields": [["", True, False], ["", True, False]],
        "remove": [True],
        "add": True,
        "join": True,
        "check": True,
        "keysHidden": False,
    }
    _read(page)
    assert page.evaluate("window.joinBodies") == []
    assert _state(page)["fields"] == [["", False, False], ["", False, False]]
    assert _state(page)["remove"] == [True]
    page.locator("#join-under-test .join-add-key").click()
    assert _state(page)["remove"] == [False, False]
    assert page.locator("#join-under-test .join-key").nth(1).locator(".join-key-input").first.evaluate(
        "(e) => e === document.activeElement"
    )
    page.locator("#join-under-test .join-remove-key").first.click()
    state = _state(page)
    assert state["remove"] == [True]
    assert len(state["fields"]) == 2


def test_picking_a_column_fills_the_same_name_and_enables_the_dry_run(dialog: Page) -> None:
    """A column picked on the left fills the joined table's empty field of the same name; typed text is not taken; `Join` waits for a dry run."""
    page = dialog
    _read(page)
    _pick(page, 0, 0, "lab", "label")
    right = page.locator("#join-under-test .join-key-input").nth(1)
    expect(right).to_have_value("label")
    assert _state(page)["fields"] == [["label", False, True], ["label", False, True]]
    assert _state(page)["check"] is False
    assert _state(page)["join"] is True

    # Text typed is not a column until one is picked.
    right.fill("sco")
    assert _state(page)["check"] is True
    page.locator("#join-under-test .join-candidate").filter(has_text="score").click()
    assert _state(page)["fields"][1] == ["score", False, True]
    assert _state(page)["check"] is False

    # No column of the same name, or a field already given: nothing is put.
    page.locator("#join-under-test .join-add-key").click()
    _pick(page, 1, 0, "x", "x")
    nothing_happens_within(page, 200)
    assert _state(page)["fields"][2:] == [["x", False, True], ["", False, False]]
    assert _state(page)["check"] is True
    _pick(page, 1, 1, "col", "color")
    _pick(page, 1, 0, "lab", "label")
    nothing_happens_within(page, 200)
    assert _state(page)["fields"][2:] == [["label", False, True], ["color", False, True]]
    assert _state(page)["check"] is False


def test_the_kind_by_rows_hides_the_keys(dialog: Page) -> None:
    """`Join by row order` hides the keys and may join once a table is read; the keys come back as they were."""
    page = dialog
    page.locator("#join-under-test .join-kinds input[value=rows]").check()
    assert _state(page)["keysHidden"] is True
    assert _state(page)["join"] is True
    _read(page)
    assert _state(page)["join"] is False
    page.locator("#join-under-test .join-kinds input[value=key]").check()
    assert _state(page)["keysHidden"] is False
    assert _state(page)["join"] is True


def test_a_refused_join_tells_why_and_a_new_key_joins(dialog: Page) -> None:
    """A refused join shows the server's reason with the dialog open and the fields back; another key joins and closes it."""
    page = dialog
    _read(page)
    _pick(page, 0, 0, "col", "color")
    _check(page)
    page.locator("#join-under-test .join-run").click()
    expect(page.locator("#join-under-test .join-error")).to_have_text("Keys repeat in the table to join")
    assert page.evaluate("document.getElementById('join-under-test').open")
    assert _state(page)["join"] is False
    _pick(page, 0, 0, "lab", "label")
    _pick(page, 0, 1, "label", "label")
    assert _state(page)["join"] is True
    _check(page)
    page.locator("#join-under-test .join-run").click()
    page.wait_for_function("window.joinDone !== null")
    assert page.evaluate("document.getElementById('join-under-test').open") is False
    assert page.evaluate("window.joinBodies") == [
        {"kind": "key", "keys": [{"left": "color", "right": "color"}], "columns": None, "same_names": "skip_equal"},
        {"kind": "key", "keys": [{"left": "label", "right": "label"}], "columns": None, "same_names": "skip_equal"},
    ]
    assert page.evaluate("window.joinDone") == [
        {"added": ["_joined", "score"], "rows": 2000, "matched": 1500},
        "key",
        "skip_equal",
    ]


def _candidates(page: Page) -> list[str]:
    """Return the candidates listed under the focused field."""
    return page.locator("#join-under-test .join-candidate").all_inner_texts()


def test_a_column_of_the_name_typed_is_listed_past_the_limit(dialog: Page) -> None:
    """The fields ask for the column of the name typed first: past the limit of the list it is still picked, and filled by its same name (review of #350)."""
    page = dialog
    _read(page)
    right = page.locator("#join-under-test .join-key-input").nth(1)
    right.fill("lab")
    expect(page.locator("#join-under-test .join-candidate")).to_have_text(["label_1", "label_2"])
    right.fill("label")
    expect(page.locator("#join-under-test .join-candidate")).to_have_text(["label", "label_1"])
    right.fill("")
    page.locator("#join-under-test .join-paths").focus()
    _pick(page, 0, 0, "label", "label")
    expect(right).to_have_value("label")
    assert _state(page)["fields"] == [["label", False, True], ["label", False, True]]


# The keys' fields and buttons while no table is read.
UNREAD_STATE = {
    "fields": [["", True, False], ["", True, False]],
    "remove": [True],
    "add": True,
    "join": True,
    "check": True,
    "keysHidden": False,
}


def test_the_paths_typed_are_read_once_the_typing_pauses(dialog: Page) -> None:
    """No `読む`: the paths typed are read once, `READ_DELAY_MS` after the last key; the subfolders' check reads them again at once; spaces and blank lines read nothing (Issue #451)."""
    page = dialog
    paths = page.locator("#join-under-test .join-paths")
    result = page.locator("#join-under-test .join-source-result")
    expect(page.locator("#join-under-test .join-read")).to_have_count(0)
    assert page.evaluate("async () => (await import('/static/js/joindialog.js')).READ_DELAY_MS") == 500
    paths.press_sequentially("a.parquet\nb.parquet", delay=20)
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")
    assert page.evaluate("window.reads") == [{"paths": ["a.parquet", "b.parquet"], "recursive": False}]

    paths.fill("a.parquet\n  b.parquet  \n\n")
    nothing_happens_within(page, 700)
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")
    assert len(page.evaluate("window.reads")) == 1

    page.locator("#join-under-test .join-recursive").check()
    page.wait_for_function("window.reads.length === 2")
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")
    assert page.evaluate("window.reads[1]") == {"paths": ["a.parquet", "b.parquet"], "recursive": True}

    paths.fill("")
    expect(result).to_have_text("")
    nothing_happens_within(page, 700)
    assert len(page.evaluate("window.reads")) == 2
    assert _state(page) == UNREAD_STATE


def test_reading_keeps_the_focus_and_the_caret_in_the_field(dialog: Page) -> None:
    """While the paths typed are read and after, the field keeps the focus, the caret and its value, and stays enabled (Issue #451)."""
    page = dialog
    paths = page.locator("#join-under-test .join-paths")
    page.evaluate("window.holdReads = true")
    paths.click()
    page.keyboard.type("a.parquet\nb.parquet")
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Home")
    page.keyboard.press("ArrowRight")
    field = """() => {
      const e = document.querySelector("#join-under-test .join-paths");
      return [document.activeElement === e, e.selectionStart, e.selectionEnd, e.disabled, e.value];
    }"""
    typed = [True, 1, 1, False, "a.parquet\nb.parquet"]
    expect(page.locator("#join-under-test .join-source-result")).to_have_text("Reading…")
    assert page.evaluate(field) == typed
    page.evaluate("window.readReleases.shift()()")
    expect(page.locator("#join-under-test .join-source-result")).to_have_text("2 files, 1,500 rows, 5 columns")
    assert page.evaluate(field) == typed


def test_editing_what_was_read_takes_it_back_until_the_new_paths_are_read(dialog: Page) -> None:
    """Paths or the subfolders' check changed after a read take back the table read, its keys and its dry run at once, until the new paths are read (review of #350, Issue #451)."""
    page = dialog
    paths = page.locator("#join-under-test .join-paths")
    result = page.locator("#join-under-test .join-source-result")
    _read(page)
    _pick(page, 0, 0, "label", "label")
    _check(page)
    expect(page.locator("#join-under-test .join-run")).to_be_enabled()

    page.evaluate("window.holdReads = true")
    paths.fill("a.parquet\nc.parquet\nd.parquet")
    assert _state(page) == UNREAD_STATE
    expect(result).to_have_text("Reading…")
    assert _state(page) == UNREAD_STATE
    page.evaluate("window.readReleases.shift()()")
    expect(result).to_have_text("3 files, 1,500 rows, 5 columns")
    _pick(page, 0, 0, "label", "label")
    _check(page)

    page.locator("#join-under-test .join-recursive").check()
    assert _state(page) == UNREAD_STATE
    page.wait_for_function("window.reads.length === 3")
    page.evaluate("window.readReleases.shift()()")
    expect(result).to_have_text("3 files, 1,500 rows, 5 columns")
    assert page.evaluate("window.reads.map((r) => r.recursive)") == [False, False, True]


def test_a_read_answered_after_an_edit_is_dropped(dialog: Page) -> None:
    """Paths changed while a read is in flight read them anew and drop the older answer, even when it comes last (review of #350, Issue #451)."""
    page = dialog
    page.evaluate("window.holdReads = true")
    paths = page.locator("#join-under-test .join-paths")
    result = page.locator("#join-under-test .join-source-result")
    paths.fill("a.parquet")
    expect(result).to_have_text("Reading…")
    page.locator("#join-under-test .join-kinds input[value=rows]").check()
    paths.fill("b.parquet\nc.parquet")
    page.wait_for_function("window.readReleases.length === 2")
    page.evaluate("window.readReleases[1]()")
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")
    page.evaluate("window.readReleases[0]()")
    nothing_happens_within(page, 100)
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")
    expect(page.locator("#join-under-test .join-run")).to_be_enabled()
    assert [r["paths"] for r in page.evaluate("window.reads")] == [["a.parquet"], ["b.parquet", "c.parquet"]]


def _paths_list(page: Page) -> list[str]:
    """Return the lines of the window's list of the paths picked."""
    return page.locator("#join-under-test .join-paths-list").evaluate(
        "(e) => e.classList.contains('join-paths-none') ? [e.textContent] : [...e.children].map((c) => c.textContent)"
    )


def test_the_window_lists_the_paths_picked_and_reads_them(window_dialog: Page) -> None:
    """The window has no field of the paths: the OS dialog's paths are listed, replace those before and are read; the check reads them again at once; a closed OS dialog changes nothing (Issue #451)."""
    page = window_dialog
    result = page.locator("#join-under-test .join-source-result")
    expect(page.locator("#join-under-test .join-paths")).to_have_count(0)
    assert _paths_list(page) == ["None selected"]
    page.evaluate("window.chooseAnswers = [['C:/d/a.parquet', 'C:/d/b.parquet'], ['C:/e'], null]")
    page.locator("#join-under-test .join-choose-files").click()
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")
    assert _paths_list(page) == ["C:/d/a.parquet", "C:/d/b.parquet"]
    page.locator("#join-under-test .join-choose-folder").click()
    expect(result).to_have_text("1 file, 1,500 rows, 5 columns")
    assert _paths_list(page) == ["C:/e"]
    page.locator("#join-under-test .join-recursive").check()
    page.wait_for_function("window.reads.length === 3")
    expect(result).to_have_text("1 file, 1,500 rows, 5 columns")
    page.locator("#join-under-test .join-choose-files").click()
    page.wait_for_function("window.chooseCalls.length === 3")
    nothing_happens_within(page, 100)
    assert _paths_list(page) == ["C:/e"]
    assert page.evaluate("window.reads") == [
        {"paths": ["C:/d/a.parquet", "C:/d/b.parquet"], "recursive": False},
        {"paths": ["C:/e"], "recursive": False},
        {"paths": ["C:/e"], "recursive": True},
    ]
    page.evaluate("window.joinDialog.open()")
    assert _paths_list(page) == ["None selected"]


def test_the_columns_cast_open_behind_a_warning(dialog: Page) -> None:
    """The columns cast are not in the dialog: a warning opens them in a dialog of their own, which Esc closes alone; no warning without them or once the paths change (Issue #451)."""
    page = dialog
    casts = [
        {"name": "lot", "dtypes": ["Int32", "Int64"], "dtype": "Int64"},
        {"name": "temp", "dtypes": ["Float32", "Float64"], "dtype": "Float64"},
    ]
    page.evaluate(f"window.sourceCasts = {json.dumps(casts)}")
    warning = page.locator("#join-under-test .join-casts-warning")
    _read(page)
    expect(warning).to_be_visible()
    expect(warning).to_have_attribute("title", "Some columns were read as a common type")
    expected = page.evaluate(f"async () => (await import('/static/js/casts.js')).castsText(2, {json.dumps(casts)})")
    expect(page.locator("#join-under-test .casts-text")).to_be_hidden()
    warning.click()
    shown = page.locator("#join-under-test .join-casts-dialog")
    expect(shown).to_be_visible()
    expect(shown.locator(".casts-text")).to_have_text(expected)
    expect(shown.locator("tbody tr")).to_have_count(2)
    page.keyboard.press("Escape")
    expect(shown).to_be_hidden()
    assert page.evaluate("document.getElementById('join-under-test').open")

    page.locator("#join-under-test .join-paths").fill("c.parquet")
    expect(warning).to_be_hidden()
    page.evaluate("window.sourceCasts = []")
    expect(page.locator("#join-under-test .join-source-result")).to_have_text("1 file, 1,500 rows, 5 columns")
    expect(warning).to_be_hidden()


def _added(page: Page) -> dict:
    """Return the section `Columns to keep`: its heading, the radios of the mode and of the same names (checked, disabled, the label and the texts of the latter), what is hidden, and the lines of the columns."""
    return page.evaluate(
        """() => {
          const section = document.querySelector("#join-under-test .join-added");
          const radios = [...section.querySelectorAll(".join-added-mode input")];
          const same = section.querySelector(".join-same-names");
          const sames = [...same.querySelectorAll("input[type=radio]")];
          const add = section.querySelector(".join-add-column");
          return {
            heading: section.querySelector("h3").textContent,
            modesLabel: section.querySelector(".join-added-modes-label").textContent,
            hidden: section.hidden,
            mode: radios.filter((e) => e.checked).map((e) => e.value),
            radiosOff: radios.map((e) => e.disabled),
            same: {
              label: same.querySelector(".join-same-names-label").textContent,
              texts: sames.map((e) => [e.value, e.closest("label").textContent.trim()]),
              checked: sames.filter((e) => e.checked).map((e) => e.value),
              off: sames.map((e) => e.disabled),
              hidden: same.hidden,
            },
            listHidden: section.querySelector(".join-added-columns").hidden,
            fields: [...section.querySelectorAll(".join-added-column .join-key-input")].map((e) => [e.value, e.disabled, e.placeholder]),
            remove: [...section.querySelectorAll(".join-remove-column")].map((e) => e.disabled),
            add: [add.disabled, add.hidden],
          };
        }"""
    )


def _pick_added(page: Page, row: int, typed: str, name: str) -> None:
    """Type `typed` in a line of a column to add and pick `name` among the candidates."""
    field = page.locator("#join-under-test .join-added-column").nth(row).locator(".join-key-input")
    field.fill(typed)
    page.locator(f'#join-under-test .join-candidate[data-name="{name}"]').click()
    expect(field).to_have_value(name)


def _choose_added(page: Page) -> None:
    """Choose `Do not keep` for the same names, then pick `score` and add an empty line under `Picked columns only`."""
    page.locator("#join-under-test .join-same-names input[value=skip]").check()
    page.locator("#join-under-test .join-added input[value=picked]").check()
    _pick_added(page, 0, "sco", "score")
    page.locator("#join-under-test .join-add-column").click()


# The radios of the same names, in order, with their texts.
SAME_TEXTS = [["skip_equal", "Keep if the values differ"], ["skip", "Do not keep"]]
# The section as each open and read starts it, once the table is read.
DEFAULT_ADDED = {
    "heading": "Columns to keep",
    "modesLabel": "Table to join:",
    "hidden": False,
    "mode": ["all"],
    "radiosOff": [False, False],
    "same": {"label": "Same names:", "texts": SAME_TEXTS, "checked": ["skip_equal"], "off": [False] * 2, "hidden": False},
    "listHidden": True,
    "fields": [["", False, "Column of the table to join"]],
    "remove": [True],
    "add": [False, True],
}
# The same before the table is read: everything disabled.
UNREAD_ADDED = {
    **DEFAULT_ADDED,
    "radiosOff": [True, True],
    "same": {**DEFAULT_ADDED["same"], "off": [True] * 2},
    "fields": [["", True, "Column of the table to join"]],
    "add": [True, True],
}


def test_the_columns_to_add_wait_for_the_read_and_switch_by_the_radio(dialog: Page) -> None:
    """`Columns to keep` is disabled before `読む`, shown for both kinds; `Picked columns only` hides the radios of the same names and lists the lines, added and removed, never the last."""
    page = dialog
    assert _added(page) == UNREAD_ADDED
    _read(page)
    assert _added(page) == DEFAULT_ADDED
    page.locator("#join-under-test .join-kinds input[value=rows]").check()
    assert _added(page) == DEFAULT_ADDED
    page.locator("#join-under-test .join-added input[value=picked]").check()
    state = _added(page)
    assert (state["mode"], state["same"]["hidden"], state["listHidden"], state["add"]) == (["picked"], True, False, [False, False])
    assert _state(page)["join"] is True
    _pick_added(page, 0, "sco", "score")
    assert _state(page)["join"] is False
    page.locator("#join-under-test .join-add-column").click()
    assert page.locator("#join-under-test .join-added-column .join-key-input").nth(1).evaluate(
        "(e) => e === document.activeElement"
    )
    assert _added(page)["remove"] == [False, False]
    assert _state(page)["join"] is True
    page.locator("#join-under-test .join-remove-column").nth(1).click()
    assert _added(page)["fields"] == [["score", False, "Column of the table to join"]]
    assert _added(page)["remove"] == [True]
    assert _state(page)["join"] is False
    page.locator("#join-under-test .join-added input[value=all]").check()
    state = _added(page)
    assert (state["same"]["hidden"], state["listHidden"], state["add"][1]) == (False, True, True)


def test_the_radios_of_both_lines_of_the_columns_to_keep_line_up(dialog: Page) -> None:
    """Each line of radios of `Columns to keep` has its label at the left, and the first radios of both lines start at the same x (Issue #451)."""
    page = dialog
    lefts = page.evaluate(
        """() => [".join-added-modes", ".join-same-names"].map((s) =>
          document.querySelector(`#join-under-test ${s} input[type=radio]`).getBoundingClientRect().left)"""
    )
    assert abs(lefts[0] - lefts[1]) <= 1


def test_the_join_sends_the_columns_to_add(dialog: Page) -> None:
    """`All columns` sends null with the radio of the same names as `same_names`; `Picked columns only` sends the lines in their order with null; each open starts again."""
    page = dialog

    def join() -> dict:
        page.evaluate("window.joinDone = null")
        page.locator("#join-under-test .join-run").click()
        page.wait_for_function("window.joinDone !== null")
        return page.evaluate("window.joinBodies.at(-1)")

    page.locator("#join-under-test .join-kinds input[value=rows]").check()
    _read(page)
    assert join() == {"kind": "rows", "keys": [], "columns": None, "same_names": "skip_equal"}

    page.evaluate("window.joinDialog.open()")
    assert _added(page) == UNREAD_ADDED
    page.locator("#join-under-test .join-kinds input[value=rows]").check()
    _read(page)
    page.locator("#join-under-test .join-same-names input[value=skip]").check()
    assert join() == {"kind": "rows", "keys": [], "columns": None, "same_names": "skip"}

    page.evaluate("window.joinDialog.open()")
    assert _added(page) == UNREAD_ADDED
    page.locator("#join-under-test .join-kinds input[value=rows]").check()
    _read(page)
    page.locator("#join-under-test .join-same-names input[value=skip]").check()
    page.locator("#join-under-test .join-same-names input[value=skip_equal]").check()
    assert _added(page)["same"]["checked"] == ["skip_equal"]
    assert join() == {"kind": "rows", "keys": [], "columns": None, "same_names": "skip_equal"}
    assert page.evaluate("window.joinDone")[1:] == ["rows", "skip_equal"]

    page.evaluate("window.joinDialog.open()")
    assert _added(page) == UNREAD_ADDED
    page.locator("#join-under-test .join-kinds input[value=rows]").check()
    _read(page)
    _choose_added(page)
    _pick_added(page, 1, "label_1", "label_1")
    assert join() == {"kind": "rows", "keys": [], "columns": ["score", "label_1"], "same_names": None}


def test_reading_again_or_editing_the_paths_resets_the_columns_to_add(dialog: Page) -> None:
    """A read again, and paths changed after the read, bring `Columns to keep` back to its default."""
    page = dialog
    _read(page)
    _choose_added(page)
    page.locator("#join-under-test .join-recursive").check()
    page.wait_for_function("window.reads.length === 2")
    expect(page.locator("#join-under-test .join-source-result")).to_have_text("2 files, 1,500 rows, 5 columns")
    assert _added(page) == DEFAULT_ADDED

    _choose_added(page)
    page.locator("#join-under-test .join-paths").fill("c.parquet")
    expect(page.locator("#join-under-test .join-source-result")).to_have_text("")
    assert _added(page) == UNREAD_ADDED


def test_the_texts_of_a_dry_run(js_page: Page) -> None:
    """The table's heading and rows with thousands separators and one decimal, no share for no rows, `---` where a table has none (Issue #451); the headings and cells of the tables of the keys matching none."""
    result = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/joindialog.js");
          const answer = { rows: 1000, matched: 749, right_rows: 1500000, right_matched: 1200000 };
          return {
            heads: m.CHECK_HEADS,
            rows: m.checkRows(answer),
            example: m.checkRows({ rows: 2000, matched: 1500, right_rows: 1500, right_matched: 1200 }),
            empty: m.checkRows({ rows: 0, matched: 0, right_rows: 0, right_matched: 0 }),
            headings: [m.unmatchedHeading("left", 37), m.unmatchedHeading("right", 1234)],
            cells: m.unmatchedRows({ sets: 2, top: [{ values: ["B", null], rows: 1200 }, { values: [null, "x"], rows: 31 }] }),
            cancelled: [
              m.wasCancelled({ status: 409, text: JSON.stringify({ detail: "cancelled" }) }),
              m.wasCancelled({ status: 409, text: JSON.stringify({ detail: "already joined" }) }),
              m.wasCancelled({ status: 500, text: JSON.stringify({ detail: "cancelled" }) }),
              m.wasCancelled({ status: 409, text: "no json" }),
            ],
          };
        }"""
    )
    assert result == {
        "heads": ["", "both", "left_only", "right_only", "total"],
        "rows": [
            ["left (original table)", "749 (74.9%)", "251 (25.1%)", "---", "1,000"],
            ["right (table to join)", "1,200,000 (80.0%)", "---", "300,000 (20.0%)", "1,500,000"],
        ],
        "example": [
            ["left (original table)", "1,500 (75.0%)", "500 (25.0%)", "---", "2,000"],
            ["right (table to join)", "1,200 (80.0%)", "---", "300 (20.0%)", "1,500"],
        ],
        "empty": [
            ["left (original table)", "0", "0", "---", "0"],
            ["right (table to join)", "0", "---", "0", "0"],
        ],
        "headings": [
            "Keys of the original table with no match (37 sets; at most 20, most rows first)",
            "Keys of the table to join with no match (1,234 sets; at most 20, most rows first)",
        ],
        "cells": [["B", "null", "1,200"], ["null", "x", "31"]],
        "cancelled": [True, False, False, False],
    }


def _check_state(page: Page) -> dict:
    """Return what the dry run shows: its heading, its table of the rows of both tables, the headings and cells of its tables of the keys, whether its section is hidden, and whether `Dry run`, `Join` and the save button are disabled."""
    return page.evaluate(
        """() => {
          const dialog = document.getElementById("join-under-test");
          const section = dialog.querySelector(".join-check");
          const result = dialog.querySelector(".join-check-result");
          const cells = (t) => [...t.rows].map((r) => [...r.cells].map((c) => c.textContent));
          const table = result.querySelector(".join-check-table");
          return {
            hidden: section.hidden,
            heading: section.querySelector(".join-check-head h3").textContent,
            table: table ? cells(table) : [],
            headings: [...result.querySelectorAll(".join-unmatched-heading")].map((e) => e.textContent),
            tables: [...result.querySelectorAll(".join-unmatched table")].map(cells),
            check: dialog.querySelector(".join-check-run").disabled,
            join: dialog.querySelector(".join-run").disabled,
            save: dialog.querySelector(".join-rows-save").disabled,
          };
        }"""
    )


SHOWN = {
    "hidden": False,
    "heading": "Dry run result",
    "table": [
        ["", "both", "left_only", "right_only", "total"],
        ["left (original table)", "1,500 (75.0%)", "500 (25.0%)", "---", "2,000"],
        ["right (table to join)", "1,200 (80.0%)", "---", "300 (20.0%)", "1,500"],
    ],
    "headings": ["Keys of the original table with no match (2 sets; at most 20, most rows first)"],
    "tables": [[["label", "Rows"], ["B", "400"], ["null", "100"]]],
    "check": False,
    "join": False,
    "save": False,
}
# Nothing found: the section hidden, `Join` and the save off, `Dry run` on.
DROPPED = {**SHOWN, "hidden": True, "table": [], "headings": [], "tables": [], "join": True, "save": True}


def _checked(page: Page) -> None:
    """Read the table, pick the key `label` on both sides and run the dry run."""
    _read(page)
    _pick(page, 0, 0, "label", "label")
    _check(page)


def test_a_dry_run_shows_what_it_found_and_lets_it_join_and_save(dialog: Page) -> None:
    """`Dry run` waits for every key; its answer shows the table of both tables and the input's keys (the joined table's has no set), and enables `Join` and the save."""
    page = dialog
    state = _check_state(page)
    assert (state["hidden"], state["check"], state["join"], state["save"]) == (True, True, True, True)
    _read(page)
    assert _check_state(page)["check"] is True
    _checked(page)
    assert _check_state(page) == SHOWN
    assert page.evaluate("window.checkBodies") == [{"keys": [{"left": "label", "right": "label"}]}]
    assert page.evaluate("window.answered") == 1
    page.evaluate(
        """() => { window.checked = { ...window.checked, right_unmatched: { sets: 21, top: [{ values: ["C"], rows: 1 }] } }; }"""
    )
    _check(page)
    state = _check_state(page)
    assert state["headings"][1] == "Keys of the table to join with no match (21 sets; at most 20, most rows first)"
    assert state["tables"][1] == [["label", "Rows"], ["C", "1"]]


@pytest.mark.parametrize(
    "edit",
    ["left", "right", "add", "remove", "kind", "read", "paths", "reopen"],
)
def test_changing_the_keys_or_the_table_drops_the_dry_run(dialog: Page, edit: str) -> None:
    """A field of the keys typed in or picked, a pair added or removed, the kind switched, the table read again or its paths changed, and the dialog opened again drop what the dry run found."""
    page = dialog
    _checked(page)
    if edit == "remove":
        page.locator("#join-under-test .join-add-key").click()
        _pick(page, 1, 0, "x", "x")
        _pick(page, 1, 1, "sco", "score")
        _check(page)
        page.locator("#join-under-test .join-remove-key").nth(1).click()
    elif edit == "left":
        page.locator("#join-under-test .join-key-input").nth(0).fill("labe")
    elif edit == "right":
        _pick(page, 0, 1, "sco", "score")
    elif edit == "add":
        page.locator("#join-under-test .join-add-key").click()
    elif edit == "kind":
        page.locator("#join-under-test .join-kinds input[value=rows]").check()
        page.locator("#join-under-test .join-kinds input[value=key]").check()
    elif edit == "read":
        page.locator("#join-under-test .join-recursive").check()
        page.wait_for_function("window.reads.length === 2")
        expect(page.locator("#join-under-test .join-source-result")).to_have_text("2 files, 1,500 rows, 5 columns")
    elif edit == "paths":
        page.locator("#join-under-test .join-paths").fill("c.parquet")
    else:
        page.evaluate("window.joinDialog.open()")
    state = _check_state(page)
    assert {k: state[k] for k in ("hidden", "table", "tables", "join", "save")} == {
        k: DROPPED[k] for k in ("hidden", "table", "tables", "join", "save")
    }


def test_the_columns_to_keep_leave_the_dry_run(dialog: Page) -> None:
    """The columns to keep are not part of the dry run: changing them keeps what it found."""
    page = dialog
    _checked(page)
    _choose_added(page)
    _pick_added(page, 1, "label_1", "label_1")
    assert _check_state(page) == SHOWN
    page.locator("#join-under-test .join-run").click()
    page.wait_for_function("window.joinDone !== null")
    assert page.evaluate("window.joinBodies") == [
        {"kind": "key", "keys": [{"left": "label", "right": "label"}], "columns": ["score", "label_1"], "same_names": None}
    ]


def _wait_state(page: Page) -> dict:
    """Return the wait at the bottom: its spinner's name when shown, its text, whether `Abort` is hidden and disabled, whether `Cancel` is disabled, and the field of the error with whether it is a notice."""
    return page.evaluate(
        """() => {
          const dialog = document.getElementById("join-under-test");
          const spinner = dialog.querySelector(".join-spinner");
          const busy = dialog.querySelector(".join-busy");
          const abort = dialog.querySelector(".join-abort");
          const error = dialog.querySelector(".join-error");
          const shown = (e) => e.checkVisibility();
          return {
            spinner: shown(spinner) ? spinner.getAttribute("aria-label") : null,
            text: shown(busy) ? busy.textContent : null,
            abort: [abort.hidden, abort.disabled],
            cancel: dialog.querySelector(".join-cancel").disabled,
            error: [error.textContent, error.classList.contains("join-notice")],
            open: dialog.open,
          };
        }"""
    )


IDLE = {"spinner": None, "text": None, "abort": [True, False], "cancel": False, "error": ["", False], "open": True}
# The spinner's name of each wait.
SPINNERS = {"check": "Running the dry run", "join": "Joining"}
# Where each wait posts and what starts it.
WAITS = {"check": ("/api/join/check", "join-check-run"), "join": ("/api/join", "join-run")}


def _hold(page: Page, kind: str) -> None:
    """Hold the next request of the wait `kind` (`WAITS`) and start it."""
    path, press = WAITS[kind]
    page.evaluate(f"window.holdNext = {json.dumps(path)}")
    page.locator(f"#join-under-test .{press}").click()
    page.wait_for_function("window.holdNext === null")


def _release(page: Page, status: int, body: dict | None = None) -> None:
    """Answer the request held with `status` and `body`."""
    page.evaluate(f"window.release({status}, {json.dumps(body)})")


def _abort(page: Page, cancels: int) -> None:
    """Press `Abort` and wait for its `cancels`-th cancel to be sent."""
    page.locator("#join-under-test .join-abort").click()
    page.wait_for_function(f"window.cancels === {cancels}")


@pytest.mark.parametrize("kind", list(WAITS))
def test_a_wait_is_cancelled_and_the_dialog_stays(dialog: Page, kind: str) -> None:
    """While a dry run or a join waits, `Abort` sends the cancel and waits for its answer: a cancelled one brings the fields back, told plainly, the dialog open; `Cancel` and Esc do nothing meanwhile.

    A cancelled dry run leaves none, `Join` off; a cancelled join leaves the dry run before, `Join` on.
    """
    page = dialog
    _checked(page)
    assert _wait_state(page) == IDLE
    _hold(page, kind)
    spinner = SPINNERS[kind]
    assert _wait_state(page) == {**IDLE, "spinner": spinner, "abort": [False, False], "cancel": True}
    assert _check_state(page)["join"] is True
    page.keyboard.press("Escape")
    page.locator("#join-under-test .join-cancel").click(force=True)
    assert _wait_state(page)["open"] is True
    _abort(page, 1)
    assert _wait_state(page) == {
        **IDLE,
        "spinner": spinner,
        "text": "Aborting…",
        "abort": [False, True],
        "cancel": True,
    }
    _release(page, 409, {"detail": "cancelled"})
    expect(page.locator("#join-under-test .join-error")).to_have_text("Aborted.")
    assert _wait_state(page) == {**IDLE, "error": ["Aborted.", True]}
    state = _check_state(page)
    if kind == "check":
        assert {k: state[k] for k in ("hidden", "join", "save")} == {"hidden": True, "join": True, "save": True}
    else:
        assert state == SHOWN
    assert page.evaluate("window.joinDone") is None
    assert page.evaluate("window.answered") == 2


@pytest.mark.parametrize("kind", list(WAITS))
def test_a_wait_cancelled_too_late_ends_as_it_answers(dialog: Page, kind: str) -> None:
    """A dry run or a join that answers done after `Abort` was sent is taken as done: the dry run shows, the join closes the dialog."""
    page = dialog
    _checked(page)
    _hold(page, kind)
    _abort(page, 1)
    _release(page, 200)
    if kind == "check":
        expect(page.locator("#join-under-test .join-check-table")).to_be_visible()
        assert _check_state(page) == SHOWN
        assert _wait_state(page) == IDLE
    else:
        page.wait_for_function("window.joinDone !== null")
        assert _wait_state(page)["open"] is False


def test_a_cancel_the_server_did_not_take_may_be_sent_again(dialog: Page) -> None:
    """A cancel that does not reach the server gives `Abort` back; a refused wait then shows its reason in red."""
    page = dialog
    _checked(page)
    page.evaluate("window.cancelFails = true")
    _hold(page, "check")
    _abort(page, 1)
    expect(page.locator("#join-under-test .join-abort")).to_be_enabled()
    assert (_wait_state(page)["spinner"], _wait_state(page)["text"]) == ("Running the dry run", None)
    page.evaluate("window.cancelFails = false")
    _abort(page, 2)
    _release(page, 500, {"detail": "メモリが足りません"})
    expect(page.locator("#join-under-test .join-error")).to_have_text("メモリが足りません")
    assert _wait_state(page)["error"] == ["メモリが足りません", False]
    assert _check_state(page)["hidden"] is True


def _menu(page: Page) -> list[list]:
    """Return the save's menu in the dialog: each item's class, text, and whether it is checked (a radio) or disabled (a format)."""
    return page.evaluate(
        """() => [...document.querySelectorAll("#join-under-test > .data-menu > *, #join-under-test > .data-menu .data-menu-group > *")]
          .filter((e) => !e.classList.contains("data-menu-group"))
          .map((e) => [e.className, e.textContent,
            e.getAttribute("aria-checked") ?? (e.tagName === "BUTTON" ? e.disabled : null)])"""
    )


MENU = [
    ["scale-menu-heading", "Save row list", None],
    ["scale-menu-heading", "Columns", None],
    ["scale-menu-item data-menu-radio", "Key columns", "true"],
    ["scale-menu-item data-menu-radio", "All columns", "false"],
    ["scale-menu-separator", "", None],
    ["scale-menu-item", "CSV", False],
    ["scale-menu-item", "Parquet", False],
]


def test_the_rows_of_both_tables_are_saved_from_the_menu_of_the_save_button(dialog: Page) -> None:
    """The save button at the table's top right opens, in front of the dialog, the menu of the columns and the formats; Esc closes it alone; a format sends the columns picked to the save of the plot's data; `Dry run` and `Join` wait until it is written; each open starts at `Key columns` (Issue #451)."""
    page = dialog
    expect(page.locator("#join-under-test .join-rows-label")).to_have_count(0)
    _checked(page)
    save = page.locator("#join-under-test .join-rows-save")
    expect(save).to_have_attribute("title", "Save row list (CSV / Parquet)")
    save.click()
    assert _menu(page) == MENU
    box = page.locator("#join-under-test > .data-menu").bounding_box()
    front = "([x, y]) => document.elementFromPoint(x, y)?.closest('.data-menu') !== null"
    assert page.evaluate(front, [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2])
    page.keyboard.press("Escape")
    expect(page.locator("#join-under-test > .data-menu")).to_have_count(0)
    assert page.evaluate("document.getElementById('join-under-test').open")

    page.evaluate("window.holdSave = true")
    save.click()
    page.locator("#join-under-test > .data-menu").get_by_text("CSV").click()
    page.wait_for_function("window.saveStarts.length === 1")
    expect(page.locator("#join-under-test > .data-menu")).to_have_count(0)
    state = _check_state(page)
    assert (state["check"], state["join"]) == (True, True)
    page.evaluate("window.saveDone()")
    expect(page.locator("#join-under-test .join-run")).to_be_enabled()
    assert _check_state(page) == SHOWN
    page.evaluate("window.holdSave = false")
    save.click()
    page.locator("#join-under-test > .data-menu").get_by_text("All columns").click()
    page.locator("#join-under-test > .data-menu").get_by_text("Parquet").click()
    page.wait_for_function("window.saveStarts.length === 2")
    url = "/api/plot-data/join-rows"
    assert page.evaluate("window.saveStarts") == [
        ["csv", {"url": url, "fields": {"columns": "key"}}],
        ["parquet", {"url": url, "fields": {"columns": "all"}}],
    ]
    page.evaluate("window.joinDialog.open()")
    _checked(page)
    save.click()
    assert _menu(page) == MENU


def test_closing_the_dialog_or_dropping_the_dry_run_closes_the_save_menu(dialog: Page) -> None:
    """The save's menu does not outlive the dialog or the dry run: no popup is left open to take Ctrl+Z and Ctrl+J (Issue #451)."""
    page = dialog
    any_open = "async () => (await import('/static/js/popup.js')).Popup.anyOpen()"
    _checked(page)
    page.locator("#join-under-test .join-rows-save").click()
    assert page.evaluate(any_open) is True
    page.evaluate("window.joinDialog.keysEdited()")
    assert page.evaluate(any_open) is False
    _check(page)
    page.locator("#join-under-test .join-rows-save").click()
    page.evaluate("document.getElementById('join-under-test').close()")
    assert page.evaluate(any_open) is False


def test_dry_run_is_at_the_left_of_the_buttons_and_hidden_by_rows(dialog: Page) -> None:
    """`Dry run` is the first of the buttons at the bottom, before `Join` and `Cancel`; `Join by row order` hides it (Issue #451)."""
    page = dialog
    shown = """() => [...document.querySelectorAll("#join-under-test .join-buttons button")]
      .filter((b) => b.checkVisibility()).map((b) => b.textContent)"""
    assert page.evaluate(shown) == ["Dry run", "Join", "Cancel"]
    page.locator("#join-under-test .join-kinds input[value=rows]").check()
    assert page.evaluate(shown) == ["Join", "Cancel"]
