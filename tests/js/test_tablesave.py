"""JS: tablesave.js, the dialog of the save of the whole table (Issue #634): the rows picked, Save off while an export runs, and the save started."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def test_save_waits_for_an_export_and_starts_the_rows_picked(js_page: Page) -> None:
    """While an export runs, Save is off with its note and does nothing; once it ends, Save closes the dialog and starts the rows picked, kept for the next opening."""
    found = js_page.evaluate(
        """async () => {
          const { TableSaveDialog, WAIT_NOTE } = await import("/static/js/tablesave.js");
          const element = document.createElement("dialog");
          document.body.append(element);
          const saves = { running: true };
          const started = [];
          const dialog = new TableSaveDialog(element, { saves, start: (rows) => started.push(rows) });
          const save = element.querySelector(".table-save");
          const note = element.querySelector(".table-save-note");
          const radios = [...element.querySelectorAll('input[type="radio"]')];
          const state = () => ({
            open: element.open,
            off: save.disabled,
            note: note.hidden ? null : note.textContent,
            checked: radios.filter((r) => r.checked).map((r) => r.value),
          });
          const states = [];
          dialog.open();
          states.push(state());
          dialog.save();
          states.push({ ...state(), started: [...started] });
          saves.running = false;
          dialog.update();
          states.push(state());
          radios[1].click();
          save.click();
          states.push({ ...state(), started: [...started] });
          dialog.open();
          states.push(state());
          element.close();
          element.remove();
          return { states, note: WAIT_NOTE };
        }"""
    )
    states = found["states"]
    assert states[0] == {"open": True, "off": True, "note": found["note"], "checked": ["filtered"]}
    assert states[1]["open"] is True
    assert states[1]["started"] == []
    assert states[2] == {"open": True, "off": False, "note": None, "checked": ["filtered"]}
    assert states[3]["open"] is False
    assert states[3]["started"] == ["all"]
    assert states[4]["checked"] == ["all"]
