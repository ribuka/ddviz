"""E2E: several Parquet files open as one table, in natural order."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from ddviz.server.app import create_app
from ddviz.server.settings import Settings
from ddviz.server.settings_store import SettingsStore
from tests.e2e.conftest import TOKEN, served
from tests.e2e.test_scatter import PAINTED_PIXEL, place

pytestmark = pytest.mark.e2e


@pytest.fixture
def app_url(tmp_path: Path, folder_path: Path) -> Iterator[str]:
    """Serve the files of `folder_path`, given out of order, as one input."""
    root = tmp_path / "run"
    root.mkdir()
    files = [
        folder_path / n for n in ("part-10.parquet", "part-2.parquet", "part-1.parquet")
    ]
    app = create_app(
        [str(f) for f in files],
        False,
        root,
        tmp_path / "cache",
        tmp_path / "history",
        SettingsStore(Settings()),
        TOKEN,
    )
    with served(app) as url:
        yield url


def test_several_files_load_draw_and_hover_as_one_table(
    app_page: Page, folder_frame: pl.DataFrame
) -> None:
    """The cast column is told, the points draw, and a hovered row's number is in natural order."""
    page = app_page
    casts = page.locator("#casts")
    expect(casts).to_be_visible()
    expect(casts.locator(".casts-text")).to_contain_text("across 3 files")
    expect(casts.locator("tbody tr")).to_have_count(1)
    casts.get_by_role("button", name="OK").click()
    expect(casts).to_be_hidden()

    place(page, "x", "x")
    place(page, "y", "y")
    pixel = page.wait_for_function(PAINTED_PIXEL).json_value()
    page.mouse.move(pixel["x"], pixel["y"])
    label = page.locator("#hover-label")
    expect(label).to_contain_text("Row: ")
    lines = dict(line.split(": ", 1) for line in label.inner_text().splitlines())
    row = folder_frame.row(int(lines["Row"]), named=True)
    for column in ["x", "y"]:
        assert float(lines[column]) == pytest.approx(row[column], rel=1e-5)
