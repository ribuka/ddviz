"""E2E: the outliers of box plots over points keep the points' opacity, the points within the whiskers fade (Issue #604)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_scatter import PAINTED_PIXEL, place, wait_idle

pytestmark = pytest.mark.e2e

# The alpha of the image layers' canvas at the CSS px `dx` right of the
# center of band `level`, at y `value`.
ALPHA_AT = """([level, value, dx]) => {
  const full = document.getElementById("plot")._fullLayout;
  const canvas = document.querySelector("canvas.image-layers");
  const dpr = canvas.width / full.width;
  const x = full.xaxis._offset + full.xaxis.l2p(level) + dx;
  const y = full.yaxis._offset + full.yaxis.l2p(value);
  const { data } = canvas.getContext("2d").getImageData(Math.floor(x * dpr), Math.floor(y * dpr), 1, 1);
  return data[3];
}"""
OUTLIER = 20.0
# Within the whiskers (-1..1), over the box (-0.5..0.5).
INLIER = 0.9


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write one level of y from -1 to 1 by 0.04 and one outlier at 20."""
    ys = [*np.linspace(-1, 1, 51).tolist(), OUTLIER]
    path = tmp_path / "boxes.parquet"
    pl.DataFrame({"g": ["a"] * len(ys), "y": ys}).write_parquet(path)
    return path


def alpha_at(page: Page, value: float, dx: float) -> int:
    """Return the canvas's alpha at y `value`, `dx` CSS px right of the band's center."""
    return page.evaluate(ALPHA_AT, [0, value, dx])


def test_the_outlier_keeps_its_opacity_when_the_box_plots_come_and_go(
    app_page: Page,
) -> None:
    """Under box plots the outlier's marker stays at full opacity while the points within the whiskers fade to 0.3; without the box plots both are at full opacity again."""
    page = app_page
    place(page, "g", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)
    box = page.locator('#elements .element[data-element="box"]')
    box.click()
    expect(box).to_have_attribute("aria-pressed", "true")
    wait_idle(page)
    # 2 CSS px right of the center: on the 5 px markers, off the whisker.
    assert alpha_at(page, OUTLIER, 0) == 255
    assert alpha_at(page, INLIER, 2) == pytest.approx(0.3 * 255, abs=2)
    box.click()
    expect(box).to_have_attribute("aria-pressed", "false")
    wait_idle(page)
    assert alpha_at(page, OUTLIER, 0) == 255
    assert alpha_at(page, INLIER, 2) == 255
