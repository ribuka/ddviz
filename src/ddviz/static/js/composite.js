// Composites of a layer of series images (layers.js): every series' image
// (its tiles the panels) drawn on one image, 1:1 in the images' space, the
// bottom series first at its opacity, and kept while the images, the order
// and the opacities stay the same. The canvas then draws one tile per panel
// instead of one per panel and series: where it draws in software (no GPU),
// a cropped or scaled `drawImage` costs several times a whole image's 1:1,
// so a legend click or a pan step drawing every series' tiles took about
// 0.3 seconds (`docs/spec.md`, "画像の層の合成").

// Returns the key of a composite of `bitmaps` (an image per series, or null)
// drawn in `order` (series, bottom first) at `alpha(s)`: the images and the
// series drawn with their opacities, or null when none is drawn.
export function compositeKey(bitmaps, order, alpha) {
  const layers = [];
  for (const s of order) {
    const opacity = alpha(s);
    if (bitmaps[s] && opacity > 0) layers.push([s, opacity]);
  }
  return layers.length ? { bitmaps, layers } : null;
}

// Returns whether two keys (`compositeKey`) make the same composite.
export function sameKey(a, b) {
  if (a === b) return true;
  if (!a || !b || a.bitmaps !== b.bitmaps || a.layers.length !== b.layers.length) return false;
  return a.layers.every(([s, opacity], i) => s === b.layers[i][0] && opacity === b.layers[i][1]);
}

// The composites of a drawing, one per slot (a layer it draws: the lines,
// the points, ...), each rebuilt when its key changes.
export class Composites {
  #slots = new Map();
  #taken = new Set();

  // Returns the composite of slot `name` for `key` (`compositeKey`): an
  // OffscreenCanvas of the images' size, or null for a null key.
  take(name, key) {
    this.#taken.add(name);
    const slot = this.#slots.get(name);
    if (!key) {
      this.#drop(name);
      return null;
    }
    if (slot && sameKey(slot.key, key)) return slot.canvas;
    const canvas = paint(key, slot?.canvas);
    if (slot && slot.canvas !== canvas) this.#drop(name);
    this.#slots.set(name, { key, canvas });
    return canvas;
  }

  // Frees the composites of the slots not taken since the last call.
  prune() {
    for (const name of [...this.#slots.keys()]) {
      if (!this.#taken.has(name)) this.#drop(name);
    }
    this.#taken.clear();
  }

  #drop(name) {
    const slot = this.#slots.get(name);
    // A zero size frees the pixels now, not when the canvas is collected.
    if (slot) slot.canvas.width = 0;
    this.#slots.delete(name);
  }
}

// Draws the composite of `key` on `canvas` (made, or made again, at the
// images' size) and returns the canvas.
function paint({ bitmaps, layers }, canvas) {
  const { width, height } = bitmaps[layers[0][0]];
  const target = canvas?.width === width && canvas.height === height ? canvas : new OffscreenCanvas(width, height);
  const ctx = target.getContext("2d");
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, width, height);
  for (const [s, opacity] of layers) {
    ctx.globalAlpha = opacity;
    ctx.drawImage(bitmaps[s], 0, 0);
  }
  return target;
}
