"""E2E: the Viewer's list of the columns offered by a column field shows in full, out of its dialog, below the field or above it when it does not fit below (Issue #573)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import viewer_opened

pytestmark = pytest.mark.e2e

# 12 columns: the list of all of them is taller than its 220px at most, so it scrolls.
COLUMNS = [f"c{i:02d}" for i in range(12)]
DIALOGS = {"Join…": ".viewer-join-dialog", "Flag duplicates…": ".viewer-duplicate-dialog"}
OPEN_LIST = ".viewer-column-list:popover-open"


@pytest.fixture
def viewer_page(page: Page, tmp_path: Path) -> Iterator[Page]:
    """Open the Viewer's page, as ``--port`` serves it, on a file of 3 rows and the 12 columns ``c00`` to ``c11``."""
    path = tmp_path / "table.parquet"
    pl.DataFrame({column: [1, 2, 3] for column in COLUMNS}).write_parquet(path)
    with viewer_opened(page, path, tmp_path) as opened:
        yield opened


def _open_dialog(page: Page, item: str) -> Locator:
    """Open the dialog of the `…` menu's `item` and return it."""
    page.get_by_role("button", name="Menu", exact=True).click()
    page.get_by_role("menuitem", name=item).click()
    dialog = page.locator(DIALOGS[item])
    expect(dialog).to_be_visible()
    return dialog


def _box(locator: Locator) -> dict:
    """Return the ``top`` and ``bottom`` of `locator` in the window, in CSS px."""
    return locator.evaluate("(e) => { const b = e.getBoundingClientRect(); return { top: b.top, bottom: b.bottom }; }")


@pytest.mark.parametrize("item", list(DIALOGS))
def test_the_list_shows_its_last_column_and_the_dialog_does_not_scroll(viewer_page: Page, item: str) -> None:
    """In a window 600px high, the first field's list of the 12 columns, scrolled to its end, shows its last column on top of all; the dialog does not scroll."""
    page = viewer_page
    page.set_viewport_size({"width": 1100, "height": 600})
    dialog = _open_dialog(page, item)
    dialog.locator("[data-field='column']").first.focus()
    options = page.locator(f"{OPEN_LIST} [role='option']")
    expect(options).to_have_count(len(COLUMNS))
    assert dialog.evaluate("(d) => d.scrollHeight <= d.clientHeight")
    page.locator(OPEN_LIST).evaluate("(list) => { list.scrollTop = list.scrollHeight; }")
    assert options.last.evaluate(
        """(option) => {
          const box = option.getBoundingClientRect();
          return document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) === option;
        }"""
    )


def test_the_list_opens_above_its_field_when_it_does_not_fit_below(viewer_page: Page) -> None:
    """In a window made low enough that the list of the 12 columns does not fit below the last key's field of Join…, but does above, it opens above the field, inside the window.

    The window's height comes from the layout measured, not from a fixed number, so that it holds with any font: the dialog stays centered, so the room below and above the field changes by half the change of the height.
    """
    page = viewer_page
    dialog = _open_dialog(page, "Join…")
    # Four more keys put the last one's field low in the dialog: only + Add key and the buttons are below it.
    # Each new key's field has the focus and its list open over + Add key: Escape closes it.
    for _ in range(4):
        dialog.get_by_role("button", name="+ Add key").click()
        expect(page.locator(OPEN_LIST)).to_have_count(1)
        page.keyboard.press("Escape")
        expect(page.locator(OPEN_LIST)).to_have_count(0)
    field = dialog.locator("[data-field='column']").nth(8)
    expect(field).to_be_focused()
    field.press("ArrowDown")
    expect(page.locator(f"{OPEN_LIST} [role='option']")).to_have_count(len(COLUMNS))
    size = page.viewport_size
    assert size is not None
    height = size["height"]
    shown = _box(page.locator(OPEN_LIST))
    needed = shown["bottom"] - shown["top"] + 2
    box = _box(field)
    # The height that leaves 20px less than the list needs below the field.
    low = round(height + 2 * (needed - 20 - (height - box["bottom"])))
    assert box["top"] + (low - height) / 2 >= needed + 10, "the dialog leaves no room above the field"
    page.set_viewport_size({"width": 1100, "height": low})
    box = _box(field)
    assert low - box["bottom"] < needed
    shown = _box(page.locator(OPEN_LIST))
    assert shown["bottom"] <= box["top"]
    assert shown["top"] >= 0
    assert shown["bottom"] - shown["top"] == pytest.approx(needed - 2)
