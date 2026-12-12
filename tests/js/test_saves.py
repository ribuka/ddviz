"""JS: saves.js words a save's state and fills its bar; notice.js holds a save's toast until it ends (Issue #194)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Returns [text in the toast, text in the history, bar] of each save state.
STATES = """async (saves) => {
  const { saveText, savePercent } = await import("/static/js/saves.js");
  return saves.map((s) => {
    const save = { format: "csv", done: 0, total: 0, received: 0, transferTotal: 0, ...s };
    if (save.ended) save.ended = new Date(2026, 10, 15, 9, 5);
    return [saveText(save, true), saveText(save, false), savePercent(save)];
  });
}"""


def test_a_saves_state_in_words_and_its_bar(js_page: Page) -> None:
    """The export fills the bar to 90%, the transfer the rest; the sizes share the larger's unit."""
    states = js_page.evaluate(
        STATES,
        [
            {"state": "preparing", "step": "rows"},
            {"state": "writing", "done": 12_000_000, "total": 100_000_000},
            {"state": "writing", "done": 0, "total": 0},
            {"state": "transfer"},
            {"state": "transfer", "received": 500_000, "transferTotal": 1_400_000},
            {"state": "transfer", "received": 1_200_000_000, "transferTotal": 1_400_000_000},
            {"state": "transfer", "received": 1_200_000_000},
            {"state": "transfer", "received": 512, "transferTotal": 900, "cancelling": True},
            {"state": "transfer", "received": 500_000, "transferTotal": -1},
            {"state": "saved", "name": "a.csv", "size": 1_234_567, "ended": True},
            {"state": "saved", "name": "a.csv", "size": 999, "ended": True},
            {"state": "browser", "name": "a.csv", "ended": True},
            {"state": "error", "error": "x", "ended": True},
            {"state": "cancelled", "ended": True},
            {"state": "cancelled", "name": "a.csv", "ended": True},
            {"state": "missing", "name": "a.csv", "ended": True},
        ],
    )
    toast, row, bar = zip(*states, strict=True)
    assert list(toast[:9]) == [
        "Choosing the rows to write…",
        "Writing data (12,000,000 / 100,000,000 rows)",
        "Writing data (0 / 0 rows)",
        "Saving…",
        "Saving (0.5 / 1.4 MB)",
        "Saving (1.2 / 1.4 GB)",
        "Saving (1.2 GB)",
        "Aborting…",
        # A negative size is not known.
        "Saving (500.0 KB)",
    ]
    assert bar[0] is None
    assert bar[1] == pytest.approx(10.8)
    assert bar[2] == 90
    assert bar[3] == 90
    assert bar[4] == pytest.approx(90 + 10 * 500 / 1400)
    assert bar[6] == 90
    assert bar[8] == 90
    assert list(toast[9:]) == [
        "Saved to Downloads (a.csv)",
        "Saved to Downloads (a.csv)",
        "Started the download (a.csv)",
        "Could not save: x",
        "Aborted the save",
        "Aborted the save (a.csv)",
        "Saved to Downloads (a.csv)",
    ]
    assert list(row[9:]) == [
        "1.2 MB · 09:05",
        "999 B · 09:05",
        "Browser download · 09:05",
        "Failed: x",
        "Aborted",
        "Aborted",
        "Moved or deleted",
    ]


def test_each_step_of_the_export_in_words_and_its_bar(js_page: Page) -> None:
    """Before the rows are written, each step says its name, and the rows or batches done in the steps that count; only writing fills the bar, and a wait's words come first."""
    states = js_page.evaluate(
        STATES,
        [
            {"state": "preparing", "step": "rows"},
            {"state": "preparing", "step": "cut", "done": 120_000, "total": 500_000},
            {"state": "preparing", "step": "ranges"},
            {"state": "preparing", "step": "batches", "done": 12, "total": 79},
            {"state": "writing", "step": "write", "done": 250_000, "total": 500_000},
            {"state": "preparing", "step": "rows", "waiting": "Waiting for free memory… (3 s)"},
            {"state": "preparing", "step": "cut", "done": 1, "total": 2, "cancelling": True},
        ],
    )
    toast, row, bar = zip(*states, strict=True)
    assert list(toast) == [
        "Choosing the rows to write…",
        "Finding where to split the output (120,000 / 500,000 rows)",
        "Finding the intervals in X order…",
        "Reordering columns (12 / 79 batches)",
        "Writing data (250,000 / 500,000 rows)",
        "Waiting for free memory… (3 s)",
        "Aborting…",
    ]
    # The history's rows say the same.
    assert row == toast
    assert list(bar) == [None, None, None, None, pytest.approx(45), None, None]


def test_a_progress_message_sets_the_step_of_the_export(js_page: Page) -> None:
    """Each step's message sets the save's step, and its counts; ``write`` writes, the others prepare; a wait keeps the step."""
    seen = js_page.evaluate(
        """async () => {
          const { Saves, saveText, savePercent } = await import("/static/js/saves.js");
          const save = { id: "e1", format: "csv", state: "preparing", step: "rows", done: 0, total: 0 };
          const saves = { exporting: save, update() {} };
          const seen = [];
          for (const message of [
            { type: "progress", stage: "export", export: "e1", step: "rows" },
            { type: "progress", stage: "export", export: "e1", step: "cut", done: 3, total: 9 },
            { type: "progress", stage: "export", export: "e1", step: "write", done: 0, total: 9 },
            { type: "progress", stage: "export", export: "e1", step: "write", done: 9, total: 9 },
          ]) {
            Saves.prototype.exportProgress.call(saves, message);
            seen.push([save.state, saveText(save, true), savePercent(save)]);
          }
          return seen;
        }"""
    )
    assert seen == [
        ["preparing", "Choosing the rows to write…", None],
        ["preparing", "Finding where to split the output (3 / 9 rows)", None],
        ["writing", "Writing data (0 / 9 rows)", 0],
        ["writing", "Writing data (9 / 9 rows)", 90],
    ]


def test_a_held_toast_stays_until_it_settles(clock_page: Page) -> None:
    """A save's toast does not leave while held; settled, it leaves after its kind's time, and its close is told."""
    page = clock_page
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    page.evaluate(
        """async () => {
          const { Toasts } = await import("/static/js/notice.js");
          window.box = document.createElement("div");
          document.body.append(window.box);
          window.toasts = new Toasts(window.box);
          window.closes = 0;
          window.held = window.toasts.hold(document.createElement("span"), () => window.closes++);
        }"""
    )
    shown = "() => window.box.querySelectorAll('.toast:not(.toast-leaving)').length"
    page.clock.run_for(60000)
    assert page.evaluate(shown) == 1
    assert page.evaluate("window.toasts.settle(window.held, 'error')") is True
    assert page.evaluate("window.held.getAttribute('role')") == "alert"
    page.clock.run_for(9900)
    assert page.evaluate(shown) == 1
    page.clock.run_for(200)
    assert page.evaluate(shown) == 0
    assert page.evaluate("window.closes") == 1
    # Closed, it cannot settle: the save shows its end in a new toast.
    assert page.evaluate("window.toasts.settle(window.held, 'success')") is False
