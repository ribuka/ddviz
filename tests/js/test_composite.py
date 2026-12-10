"""JS: composite.js composites a layer's series images and keeps the composite while its key holds (Issues #427, #428)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


# Makes series images of 4 × 2 pixels: series 0 red, 1 blue, 2 none (null),
# 3 green over the left half only. `window.composite` holds them, the module,
# a `Composites` and a count of the series images the composites drew.
SETUP = """async () => {
  const module = await import("/static/js/composite.js");
  const image = async (color, width = 4) => {
    const canvas = new OffscreenCanvas(4, 2);
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = color;
    ctx.fillRect(0, 0, width, 2);
    return createImageBitmap(canvas);
  };
  const bitmaps = [await image("#ff0000"), await image("#0000ff"), null, await image("#00ff00", 2)];
  const drawn = { count: 0 };
  const draw = OffscreenCanvasRenderingContext2D.prototype.drawImage;
  OffscreenCanvasRenderingContext2D.prototype.drawImage = function (...args) {
    if (args[0] instanceof ImageBitmap) drawn.count += 1;
    return draw.apply(this, args);
  };
  window.composite = { module, bitmaps, drawn, composites: new module.Composites(), draw };
}"""
TEARDOWN = """() => {
  OffscreenCanvasRenderingContext2D.prototype.drawImage = window.composite.draw;
  window.composite.bitmaps.forEach((bitmap) => bitmap?.close());
  delete window.composite;
}"""


@pytest.fixture
def page(js_page: Page) -> Iterator[Page]:
    """Return the shared page with the images and module of `SETUP`, undone after the test."""
    js_page.evaluate(SETUP)
    yield js_page
    js_page.evaluate(TEARDOWN)


# Takes slot `name` for the series `order` (bottom first) at `alphas`
# (pairs of a series and its opacity, 1 when missing), of the images `copy` (a new array of
# the same images) or the setup's; returns how many series images it drew,
# whether it returned the composite of the previous call (`window.last`),
# and its pixels [r, g, b, a] at (0, 0) and (3, 0), or null for none.
TAKE = """({ name, order, alphas = [], copy = false }) => {
  const { module, bitmaps, drawn, composites } = window.composite;
  const opacity = new Map(alphas);
  const images = copy ? [...bitmaps] : bitmaps;
  const before = drawn.count;
  const key = module.compositeKey(images, order, (s) => opacity.get(s) ?? 1);
  const canvas = composites.take(name, key);
  const same = canvas !== null && canvas === window.last;
  window.last = canvas;
  if (!canvas) return { drew: drawn.count - before, same, left: null, right: null };
  const { data } = canvas.getContext("2d").getImageData(0, 0, 4, 1);
  return {
    drew: drawn.count - before,
    same,
    left: Array.from(data.slice(0, 4)),
    right: Array.from(data.slice(12, 16)),
  };
}"""


def take(
    page: Page, name: str = "points", alphas: dict[int, float] | None = None, **kwargs: object
) -> dict:
    """Take slot `name` with `TAKE`; `alphas` maps a series to its opacity."""
    pairs = list((alphas or {}).items())
    return page.evaluate(TAKE, {"name": name, "alphas": pairs, **kwargs})


def test_the_series_are_drawn_bottom_first_at_their_opacities(page: Page) -> None:
    """The composite draws the series in order at their opacities, 1:1: the later one covers, a faded one lets the one under it show."""
    covered = take(page, order=[0, 1, 3])
    assert covered["left"] == [0, 255, 0, 255]
    assert covered["right"] == [0, 0, 255, 255]
    half = take(page, order=[0, 1], alphas={1: 0.5})
    # Blue at 0.5 over red; the rounding of a canvas leaves a step either way.
    assert half["right"][0] == pytest.approx(128, abs=2)
    assert half["right"][2] == pytest.approx(128, abs=2)
    assert half["right"][3] == 255


def test_the_same_key_keeps_the_composite_without_drawing(page: Page) -> None:
    """The same images, order and opacities return the same composite and draw no series again (a pan step)."""
    first = take(page, order=[0, 1], alphas={0: 0.15})
    assert first["drew"] == 2
    again = take(page, order=[0, 1], alphas={0: 0.15})
    assert again["same"]
    assert again["drew"] == 0


@pytest.mark.parametrize(
    "change",
    [
        {"order": [1, 0]},
        {"order": [0, 1], "alphas": {0: 0.5}},
        {"order": [0, 1, 3]},
        {"order": [0, 1], "copy": True},
    ],
    ids=["order", "opacity", "series", "images"],
)
def test_a_new_order_opacity_series_or_images_draws_again(
    page: Page, change: dict
) -> None:
    """Another order (a legend click), opacity (the inactive opacity, a selection), set of series or images (a new result, new colors) draws the composite again."""
    take(page, order=[0, 1])
    redrawn = take(page, **change)
    assert redrawn["drew"] == len(change["order"])


def test_series_without_an_image_or_opacity_are_not_in_the_key(page: Page) -> None:
    """A series without an image or at opacity 0 draws nothing, so it changes no key; with nothing to draw there is no composite."""
    take(page, order=[0, 1])
    kept = take(page, order=[0, 2, 1, 3], alphas={3: 0})
    assert kept["same"]
    assert kept["drew"] == 0
    assert take(page, order=[2, 3], alphas={3: 0})["left"] is None


def test_the_slots_keep_their_own_composites_and_prune_frees_the_unused(
    page: Page,
) -> None:
    """Each slot keeps its composite apart; `prune` frees the slots not taken since its last call."""
    take(page, "points", order=[0])
    take(page, "lines", order=[1])
    assert take(page, "points", order=[0])["drew"] == 0
    freed = page.evaluate(
        """() => {
          const { composites, module, bitmaps } = window.composite;
          const lines = composites.take("lines", module.compositeKey(bitmaps, [1], () => 1));
          composites.prune();
          composites.take("points", module.compositeKey(bitmaps, [0], () => 1));
          composites.prune();
          return lines.width;
        }"""
    )
    assert freed == 0
    assert take(page, "lines", order=[1])["drew"] == 1


# Takes slot "clipped" with series 0 drawn at opacity 1 inside a clip over
# the left half of the images (x 0..2) and at 0.5 inside one over the right
# half drawn as the whole image less the left half (the even-odd rule);
# `same` reuses the clips of the previous call, else new ones of the same
# shape are made. Returns as `TAKE` does.
CLIPPED = """({ same }) => {
  const { module, bitmaps, drawn, composites } = window.composite;
  if (!same || !window.clips) {
    const left = new Path2D();
    left.rect(0, 0, 2, 2);
    const right = new Path2D();
    right.rect(0, 0, 4, 2);
    right.rect(0, 0, 2, 2);
    window.clips = [left, right];
  }
  const [left, right] = window.clips;
  const before = drawn.count;
  const key = module.compositeKey(bitmaps, [0], () => [[1, left], [0.5, right]]);
  const canvas = composites.take("clipped", key);
  const again = canvas === window.last;
  window.last = canvas;
  const { data } = canvas.getContext("2d").getImageData(0, 0, 4, 1);
  return { drew: drawn.count - before, same: again, left: Array.from(data.slice(0, 4)), right: Array.from(data.slice(12, 16)) };
}"""


def test_a_series_is_drawn_once_per_clip_at_its_opacity(page: Page) -> None:
    """A series given [opacity, clip] pairs is drawn inside each clip (by the even-odd rule) at its opacity: red at 1 on the left half, at 0.5 on the right."""
    found = page.evaluate(CLIPPED, {"same": False})
    assert found["drew"] == 2
    assert found["left"] == [255, 0, 0, 255]
    assert found["right"][3] == pytest.approx(128, abs=2)


def test_the_same_clips_keep_the_composite_and_new_ones_draw_again(page: Page) -> None:
    """The key holds the clips themselves: the same paths keep the composite, new paths (a new result's) draw it again."""
    page.evaluate(CLIPPED, {"same": False})
    kept = page.evaluate(CLIPPED, {"same": True})
    assert kept["same"]
    assert kept["drew"] == 0
    assert page.evaluate(CLIPPED, {"same": False})["drew"] == 2
