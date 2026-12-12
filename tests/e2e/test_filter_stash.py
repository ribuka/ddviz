"""E2E: "Stash" in the "…" menu of a filter card draws every row while the card stays, a tick takes the stash off, and undo goes back to the stash (Issue #679)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_color_levels import card
from tests.e2e.test_filter_cards import add_cards
from tests.e2e.test_scatter import SETTLED, drawn_task, new_result, place, wait_idle

pytestmark = pytest.mark.e2e

ROWS = 600


@pytest.fixture
def scatter_frame() -> pl.DataFrame:
    """Return finite x and y and a categorical g of 3 levels, of unequal counts."""
    rng = np.random.default_rng(0)
    return pl.DataFrame(
        {
            "x": rng.normal(0, 1, ROWS),
            "y": rng.normal(0, 1, ROWS),
            "g": [f"g{0 if i % 6 == 0 else 1 if i % 6 < 3 else 2}" for i in range(ROWS)],
        }
    )


@pytest.fixture
def scatter_path(tmp_path: Path, scatter_frame: pl.DataFrame) -> Path:
    """Write `scatter_frame`."""
    path = tmp_path / "stash.parquet"
    scatter_frame.write_parquet(path)
    return path


def _drawn(page: Page, task: str, text: str) -> None:
    """Wait for a result after `task` and check the status says `text`."""
    new_result(page, task)
    page.wait_for_function(SETTLED)
    expect(page.locator("#status")).to_have_text(text)


def _stash(page: Page) -> None:
    """Pick "Stash" in the "…" menu of g's card."""
    card(page, "g").get_by_role("button", name="Card actions").click()
    page.locator('.filter-card-actions [data-item="stash"]').click()


def test_stash_draws_every_row_and_undo_goes_back_to_it(app_page: Page, scatter_frame: pl.DataFrame) -> None:
    """g1 ticked draws its rows; Stash draws every row and keeps the tick, Stash again draws g1's rows; a tick of g2 on the stashed card takes the stash off and draws g1 and g2; undo puts the stash back with g1 alone."""
    page = app_page
    expect(page.locator("#columns .column").filter(has_text="g")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    add_cards(page, "g")
    g = card(page, "g")
    counts = scatter_frame["g"].value_counts()
    rows = dict(zip(counts["g"].to_list(), counts["count"].to_list(), strict=True))
    one = f"{rows['g1']:,} rows (filtered)"
    every = f"{ROWS:,} rows"

    def tick(level: str) -> None:
        g.locator(".filter-level").filter(has=page.get_by_text(level, exact=True)).locator("input").check()

    task = drawn_task(page)
    tick("g1")
    _drawn(page, task, one)
    expect(g).not_to_have_class("filter-card stashed")

    task = drawn_task(page)
    _stash(page)
    _drawn(page, task, every)
    expect(g).to_have_class("filter-card stashed")
    expect(g.locator(".filter-level input:checked")).to_have_count(1)

    task = drawn_task(page)
    _stash(page)
    _drawn(page, task, one)
    expect(g).to_have_class("filter-card")

    task = drawn_task(page)
    _stash(page)
    _drawn(page, task, every)
    task = drawn_task(page)
    tick("g2")
    _drawn(page, task, f"{rows['g1'] + rows['g2']:,} rows (filtered)")
    expect(g).to_have_class("filter-card")

    task = drawn_task(page)
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+z")
    _drawn(page, task, every)
    expect(g).to_have_class("filter-card stashed")
    expect(g.locator(".filter-level input:checked")).to_have_count(1)
    expect(g.locator(".filter-level").filter(has=page.locator("input:checked"))).to_contain_text("g1")


def _saved_stash(page: Page) -> bool:
    """Return the stash of g's card in the file of the drawing settings the window would save."""
    content = json.loads(page.evaluate("window.ddvizDrawFile()"))
    return next(card["stashed"] for card in content["settings"]["filters"] if card.get("name") == "g")


def test_a_stash_that_sends_nothing_while_a_plot_runs_is_saved(app_page: Page) -> None:
    """The card of g, without a condition, stashed while a plot (g put on Color) waits for its answer, sends nothing; once drawn, the drawing settings saved hold the stash; undo takes the plot off, then the stash."""
    page = app_page
    expect(page.locator("#columns .column").filter(has_text="g")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    add_cards(page, "g")
    wait_idle(page)
    assert _saved_stash(page) is False
    # The plot's answer comes 1.5s late: the stash is made while it waits.
    page.evaluate(
        """() => {
          const fetch = window.fetch;
          window.fetch = async (url, init) => {
            if (String(url).endsWith("/api/plot")) await new Promise((r) => setTimeout(r, 1500));
            return fetch(url, init);
          };
        }"""
    )
    plots: list[str] = []
    page.on("request", lambda r: plots.append(r.url) if r.url.endswith("/api/plot") else None)
    source = page.locator("#columns .column").filter(has=page.get_by_text("g", exact=True))
    source.drag_to(page.locator('.zone[data-role="color"]'))
    expect(page.locator("#plot")).to_have_class(re.compile(r"\bbusy\b"))
    _stash(page)
    expect(card(page, "g")).to_have_class("filter-card stashed")
    wait_idle(page)
    assert len(plots) == 1
    assert _saved_stash(page) is True
    # The stash is a step of its own, before the plot's: undo takes g off
    # Color, the card still stashed, then takes the stash off.
    color = page.locator('.zone[data-role="color"] .chip-name')
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+z")
    expect(color).to_have_count(0)
    wait_idle(page)
    expect(card(page, "g")).to_have_class("filter-card stashed")
    assert _saved_stash(page) is True
    page.keyboard.press("Control+z")
    expect(card(page, "g")).to_have_class("filter-card")
    wait_idle(page)
    assert _saved_stash(page) is False
