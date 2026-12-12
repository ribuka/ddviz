// Composites of a layer of series images (layers.js): every series' image
// (its tiles the panels) drawn on one image, 1:1 in the images' space, the
// bottom series first at its opacity, and kept while the images, the order
// and the opacities stay the same. The canvas then draws one tile per panel
// instead of one per panel and series: where it draws in software (no GPU),
// a cropped or scaled `drawImage` costs several times a whole image's 1:1,
// so a legend click or a pan step drawing every series' tiles took about
// 0.3 seconds (`docs/spec/rendering.md`, "画像の層の合成").

// Returns the key of a composite of `bitmaps` (an image per series, or null)
// drawn in `order` (series, bottom first) at `alpha(s)`: the images and the
// series drawn with their opacities, or null when none is drawn. `alpha(s)`
// is an opacity, or a list of [opacity, mask, inside] parts: the series is
// drawn once per part, only on the pixels of `mask` (an image of the images'
// size, by its alpha) with `inside`, or only off them without.
export function compositeKey(bitmaps, order, alpha) {
  const layers = [];
  for (const s of order) {
    if (!bitmaps[s]) continue;
    const value = alpha(s);
    for (const [opacity, mask, inside] of typeof value === "number" ? [[value, null, true]] : value) {
      if (opacity > 0) layers.push([s, opacity, mask, inside]);
    }
  }
  return layers.length ? { bitmaps, layers } : null;
}

// Returns whether two keys (`compositeKey`) make the same composite.
export function sameKey(a, b) {
  if (a === b) return true;
  if (!a || !b || a.bitmaps !== b.bitmaps || a.layers.length !== b.layers.length) return false;
  return a.layers.every((layer, i) => layer.every((item, j) => item === b.layers[i][j]));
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
// images' size) and returns the canvas. A masked part is cut out of its
// series' image on a scratch canvas first.
function paint({ bitmaps, layers }, canvas) {
  const { width, height } = bitmaps[layers[0][0]];
  const target = canvas?.width === width && canvas.height === height ? canvas : new OffscreenCanvas(width, height);
  const ctx = target.getContext("2d");
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, width, height);
  let scratch = null;
  for (const [s, opacity, mask, inside] of layers) {
    let image = bitmaps[s];
    if (mask) {
      scratch ??= new OffscreenCanvas(width, height);
      image = cut(scratch, image, mask, inside);
    }
    ctx.globalAlpha = opacity;
    ctx.drawImage(image, 0, 0);
  }
  if (scratch) scratch.width = 0;
  return target;
}

// Draws on `scratch` the pixels of `image` on those of `mask` with `inside`,
// or off them without, and returns it.
function cut(scratch, image, mask, inside) {
  const ctx = scratch.getContext("2d");
  ctx.globalCompositeOperation = "source-over";
  ctx.clearRect(0, 0, scratch.width, scratch.height);
  ctx.drawImage(image, 0, 0);
  ctx.globalCompositeOperation = inside ? "destination-in" : "destination-out";
  ctx.drawImage(mask, 0, 0);
  ctx.globalCompositeOperation = "source-over";
  return scratch;
}
