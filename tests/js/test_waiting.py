"""JS: waiting.js words a heavy task that waits for the machine, and the save's toast says so (Issue #409)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def test_a_waiting_task_says_what_it_waits_for_and_how_long(js_page: Page) -> None:
    """A slot or free memory, with the seconds waited; any other message has no words here."""
    texts = js_page.evaluate(
        """async (messages) => {
          const { waitingText } = await import("/static/js/waiting.js");
          return messages.map(waitingText);
        }""",
        [
            {"type": "progress", "stage": "waiting_slot", "seconds": 12},
            {"type": "progress", "stage": "waiting_memory", "seconds": 3},
            {"type": "progress", "stage": "bins"},
            {"type": "progress", "stage": "export", "export": "e1"},
        ],
    )
    assert texts == [
        "Waiting for other users' tasks… (12 s)",
        "Waiting for free memory… (3 s)",
        None,
        None,
    ]


def test_an_export_waiting_says_so_in_its_toast_until_it_runs(js_page: Page) -> None:
    """The save of an export that waits shows the wait; its next progress shows its step."""
    texts = js_page.evaluate(
        """async () => {
          const { Saves, saveText } = await import("/static/js/saves.js");
          const save = { id: "e1", format: "csv", state: "preparing", step: "rows", done: 0, total: 0 };
          const saves = { exporting: save, update() {} };
          const seen = [];
          for (const message of [
            { type: "progress", stage: "waiting_slot", seconds: 2, export: "e1" },
            { type: "progress", stage: "waiting_memory", seconds: 5, export: "e1" },
            { type: "progress", stage: "waiting_slot", seconds: 1, export: "other" },
            { type: "progress", stage: "export", export: "e1", step: "rows" },
          ]) {
            Saves.prototype.exportProgress.call(saves, message);
            seen.push(saveText(save, true));
          }
          return seen;
        }"""
    )
    assert texts == [
        "Waiting for other users' tasks… (2 s)",
        "Waiting for free memory… (5 s)",
        "Waiting for free memory… (5 s)",
        "Choosing the rows to write…",
    ]
