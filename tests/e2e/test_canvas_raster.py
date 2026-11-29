"""E2E: the tests' browser draws a 2D canvas the same before and after a readback (Issue #392).

The E2E tests that compare canvas pixels assume it: `layerMatch` in
test_plot_image_copy.py compares the series canvas with the copied PNG, and
`PAINTED_ALPHA` in test_preferences.py compares a first drawing with later
ones. Chrome draws 2D canvases on the GPU where there is one and goes on in
software once a canvas is read back, so on a PC with a GPU the first drawing
differed (both tests failed on Windows, not on CI). `tests/conftest.py` makes
the browser draw them in software; if this test fails, its launch argument
no longer takes effect (for example, Chrome no longer knows it).
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.e2e

# Draws the same lines and translucent boxes (at fractions of a pixel, as box
# plots are) `times` times on one canvas and returns the sum of its alpha
# after each drawing. With the GPU, the first sum differed from the rest.
DRAWN_ALPHA = """(times) => {
  const canvas = document.createElement("canvas");
  canvas.width = 785;
  canvas.height = 578;
  document.body.append(canvas);
  const ctx = canvas.getContext("2d");
  const draw = () => {
    ctx.globalAlpha = 1;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    for (let i = 0; i < 6; i++) {
      const left = 80.3 + i * 100.7;
      const top = 120.4 + i * 13.1;
      ctx.globalAlpha = 1;
      ctx.strokeStyle = "rgb(31, 119, 180)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(left + 30.2, top - 60.5);
      ctx.lineTo(left + 30.2, top);
      ctx.stroke();
      ctx.globalAlpha = 0.25;
      ctx.fillStyle = "rgb(255, 127, 14)";
      ctx.fillRect(left, top, 60.4, 200.3);
      ctx.globalAlpha = 1;
      ctx.strokeRect(left, top, 60.4, 200.3);
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.moveTo(left, top + 100.6);
      ctx.lineTo(left + 60.4, top + 100.6);
      ctx.stroke();
    }
  };
  const sums = [];
  for (let k = 0; k < times; k++) {
    draw();
    const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);
    let sum = 0;
    for (let i = 3; i < data.length; i += 4) sum += data[i];
    sums.push(sum);
  }
  canvas.remove();
  return sums;
}"""


def test_the_2d_canvas_draws_the_same_pixels_after_a_readback(page: Page) -> None:
    """The sum of a canvas's alpha is the same for every drawing of the same scene, the first one too."""
    sums = page.evaluate(DRAWN_ALPHA, 6)
    assert sums[0] > 0
    assert sums == [sums[0]] * len(sums), f"the drawings' alpha differ: {sums}"
