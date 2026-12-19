"""E2E: the window's `File → Save table as Parquet…` saves the whole table, with the table of every row over the whole builder (Issue #634).

The page's side and the server: the file comes as the page's plain download,
which the window would save to Downloads (``ddviz.desktop.downloads``, not in
these tests). The rows and values of the file are checked against the input
in ``tests/server/test_table_data.py``.
"""

from __future__ import annotations

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect
from polars.testing import assert_frame_equal

from ddviz.desktop.pages import CHOOSER, LOADING
from tests.e2e.test_app_menu import FILE_ITEMS, GEOMETRY, open_item, popups
from tests.e2e.test_preferences import _serve_page

pytestmark = pytest.mark.e2e

SAVE_TABLE = "Save table as Parquet…"


@pytest.fixture
def desktop() -> bool:
    """Serve the page as the desktop window does."""
    return True


def open_dialog(page: Page) -> Locator:
    """Open the dialog from `File` of `…` and return it."""
    open_item(page, "File", SAVE_TABLE)
    dialog = page.locator("#table-save")
    expect(dialog).to_be_visible()
    return dialog


def saved(page: Page, dialog: Locator) -> pl.DataFrame:
    """Press Save and return the file downloaded."""
    with page.expect_download() as info:
        dialog.get_by_role("button", name="Save").click()
    expect(dialog).to_be_hidden()
    return pl.read_parquet(info.value.path())


def test_the_table_is_saved_from_the_menu_while_it_covers_the_builder(
    loaded_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """With the Table tab shown, its table of every row over the whole builder, `File` has the item below `Save drawing settings as…`; its dialog picks `All filtered rows` first, and either choice writes a Parquet file of every column."""
    page = loaded_page
    page.add_init_script(GEOMETRY)
    page.reload()
    expect(page.locator("#table")).to_be_visible()
    expect(page.locator('#titlebar [role="tab"]').first).to_have_attribute("aria-selected", "true")
    open_item(page, "File")
    assert popups(page)[1] == FILE_ITEMS
    assert FILE_ITEMS[-2] == SAVE_TABLE
    expect(page.locator(".titlebar-popup .titlebar-item").filter(has_text=SAVE_TABLE)).to_be_enabled()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")

    dialog = open_dialog(page)
    expect(dialog.get_by_role("radio", name="All filtered rows")).to_be_checked()
    expect(dialog.get_by_role("button", name="Save")).to_be_focused()
    frame = saved(page, dialog)
    assert frame.columns == ["index", *scatter_frame.columns]
    assert frame["index"].to_list() == list(range(scatter_frame.height))
    assert_frame_equal(frame.drop("index"), scatter_frame)
    toast = page.locator("#toasts .toast-save").first
    expect(toast.locator(".save-status")).to_have_text("Saving…")

    dialog = open_dialog(page)
    # The rows picked stay; Cancel closes without saving.
    dialog.get_by_role("radio", name="All rows").check()
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
    dialog = open_dialog(page)
    expect(dialog.get_by_role("radio", name="All rows")).to_be_checked()
    assert saved(page, dialog).height == scatter_frame.height


@pytest.mark.parametrize("html", [CHOOSER, LOADING], ids=["chooser", "starting"])
def test_the_item_is_disabled_before_the_data_is_loaded(page: Page, html: str) -> None:
    """On the chooser and while starting, no data is loaded: the item is disabled."""
    _serve_page(page, html)
    open_item(page, "File")
    expect(page.locator(".titlebar-popup .titlebar-item").filter(has_text=SAVE_TABLE)).to_be_disabled()
