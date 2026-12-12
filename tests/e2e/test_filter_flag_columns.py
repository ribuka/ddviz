"""E2E: "Create flag…" in the "…" menu of a filter card makes a flag column of the card's condition, which colors the graph with the rows the card kept (Issue #680)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_color_levels import card
from tests.e2e.test_column_menu import item, open_menu
from tests.e2e.test_filter_cards import add_cards
from tests.e2e.test_scatter import (
    SETTLED,
    drawn_task,
    new_result,
    place,
    wait_idle,
    watch_errors,
)

pytestmark = pytest.mark.e2e

ROWS = 600
LEGEND_NAMES = "#legend .legend-item .legend-name"
FLAG = "g_in_g1_g2"


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write finite x and y and a categorical g of 4 levels, of unequal counts."""
    rng = np.random.default_rng(0)
    frame = pl.DataFrame(
        {
            "x": rng.normal(0, 1, ROWS),
            "y": rng.normal(0, 1, ROWS),
            "g": [f"g{min(i % 7, 3)}" for i in range(ROWS)],
        }
    )
    path = tmp_path / "cards.parquet"
    frame.write_parquet(path)
    return path


def _filtered_rows(page: Page, task: str) -> int:
    """Wait for a result after `task` drawn through the filter and return its rows, as the status tells them."""
    new_result(page, task)
    page.wait_for_function(SETTLED)
    status = page.locator("#status")
    expect(status).to_have_text(re.compile(r"[\d,]+ rows? \(filtered\)"))
    return int(status.inner_text().split()[0].replace(",", ""))


def _tick(page: Page, name: str, level: str) -> None:
    card(page, name).locator(".filter-level").filter(has=page.get_by_text(level, exact=True)).locator("input").check()


def test_a_flag_of_a_card_colors_the_rows_the_card_kept(app_page: Page) -> None:
    """g1 and g2 ticked keep N rows; "…" > "Create flag…" > Create makes ``g_in_g1_g2`` (its mark's title tells the condition); with the card removed, the flag on Color has the levels True and False, and a card keeping True keeps the same N rows."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="g")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    add_cards(page, "g")
    task = drawn_task(page)
    _tick(page, "g", "g1")
    _tick(page, "g", "g2")
    kept = _filtered_rows(page, task)

    card(page, "g").get_by_role("button", name="Card actions").click()
    entry = page.locator('.filter-card-actions [data-item="create-flag"]')
    expect(entry).to_be_enabled()
    expect(entry).to_have_attribute("title", "")
    entry.click()
    root = page.locator("#filter-flag")
    expect(root).to_be_visible()
    expect(root.get_by_role("textbox", name="Name")).to_have_attribute("placeholder", FLAG)
    root.get_by_role("button", name="Create").click()
    expect(root).not_to_be_visible()
    expect(page.locator("#toasts .toast").filter(has_text=f"Created flag column: {FLAG}")).to_have_count(1)
    row = page.locator("#columns .column").last
    expect(row).to_have_attribute("data-name", FLAG)
    expect(row.locator(".flag")).to_have_attribute("title", f"Filter: {FLAG}")

    task = drawn_task(page)
    card(page, "g").locator(".filter-card-remove").click()
    new_result(page, task)
    wait_idle(page)
    with page.expect_response("**/api/plot"):
        open_menu(page, FLAG)
        item(page, "Add to Color").click()
    wait_idle(page)
    expect(page.locator(LEGEND_NAMES)).to_have_text(["False", "True"])

    add_cards(page, FLAG)
    task = drawn_task(page)
    _tick(page, FLAG, "True")
    assert _filtered_rows(page, task) == kept
    assert errors == []
