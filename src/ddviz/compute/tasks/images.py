"""The series images of a plot or a selection layer, all in one file of the task."""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO

import numpy as np
import polars as pl

from ddviz.compute.lines import LinePixels, stroke
from ddviz.compute.png import encode_levels, encode_mask
from ddviz.compute.raster import atlas, by_series, pixels, series_layer
from ddviz.compute.shapes import spread, spread_top
from ddviz.shared.keys import BinGrid
from ddviz.shared.manifest import IMAGES
from ddviz.shared.shapes import marker


def write_images(
    out: Path,
    keys: np.ndarray,
    grid: BinGrid,
    ncol: int,
    colors: list[str],
    shapes: list[str | None],
    sizes: list[int],
) -> list[list[int] | None]:
    """Write one PNG per series into the images file; return where each lies.

    One PNG per series holds all its panels as tiles: the page decodes 5
    images instead of 500 (about 45ms instead of 120ms for 10 x 10 panels).
    All PNGs go into one file: the first read of each freshly written file
    costs about 0.6ms on Windows (the virus scan, we assume).

    Parameters
    ----------
    out : pathlib.Path
        Directory of the task.
    keys : numpy.ndarray
        Keys of the non-empty bins.
    grid : BinGrid
        Key space of the bins.
    ncol : int
        Panels to a row of tiles.
    colors : list of str
        Color of each series.
    shapes : list of str or None
        Shape of the markers: each pixel of series ``s`` spreads into item
        ``s % len(shapes)``, the shape of its symbol level, or into a
        filled circle for None, without a symbol
        (`ddviz.shared.shapes.marker`,
        `ddviz.shared.scatter.ScatterSpec.marker_shapes`).
    sizes : list of int
        Size of the markers in pixels: series ``s`` takes item
        ``s % len(sizes)``, one per symbol level
        (`ddviz.shared.scatter.ScatterSpec.marker_sizes`).

    Returns
    -------
    list
        ``[offset, length]`` of each series' PNG in the file, or None for a
        series without bins.
    """
    with open(out / IMAGES, "wb") as file:
        return _write_masks(file, keys, grid, ncol, colors, shapes, sizes)


def write_outliers(
    out: Path,
    keys: np.ndarray,
    grid: BinGrid,
    ncol: int,
    shapes: list[str | None],
    sizes: list[int],
) -> list[list[int] | None]:
    """Append the masks of the outliers of box plots over points to the images file, one per series; return where each lies.

    A mask covers the markers of the bins holding an outlier, as the
    points' images draw them (`write_images`): the page draws those pixels
    of the points at their opacity, the rest faded under the boxes.

    Parameters
    ----------
    out : pathlib.Path
        Directory of the task, whose images file the points' images were
        written into (`write_images`, `write_gradient`).
    keys : numpy.ndarray
        Keys of the bins holding an outlier.
    grid, ncol, shapes, sizes
        As `write_images` takes them.

    Returns
    -------
    list
        ``[offset, length]`` of each series' PNG in the file, or None for a
        series without outliers.
    """
    with open(out / IMAGES, "ab") as file:
        return _write_masks(
            file, keys, grid, ncol, ["#000000"] * grid.n_series, shapes, sizes
        )


def _write_masks(
    file: BinaryIO,
    keys: np.ndarray,
    grid: BinGrid,
    ncol: int,
    colors: list[str],
    shapes: list[str | None],
    sizes: list[int],
) -> list[list[int] | None]:
    """Write a mask PNG per series of `keys` at the end of `file` (`write_images`); return where each lies."""
    images: list[list[int] | None] = [None] * grid.n_series
    pixel = pixels(keys, grid)
    offset = file.tell()
    for s, at in by_series(keys, grid):
        layer = spread(
            series_layer(pixel[at], grid),
            marker(shapes[s % len(shapes)], sizes[s % len(sizes)]),
        )
        png = encode_mask(atlas(layer, ncol), colors[s])
        file.write(png)
        images[s] = [offset, len(png)]
        offset += len(png)
    return images


def gradient_grays(values: pl.Series, color_range: tuple[float, float]) -> np.ndarray:
    """Return the gray of each value of a gradient's color column, from 1 to 255 over `color_range`.

    Parameters
    ----------
    values : polars.Series
        Color values.
    color_range : tuple of float
        Values of gray 1 and gray 255; the middle gray for all when empty.

    Returns
    -------
    numpy.ndarray
        uint8 grays; a missing value (null or NaN) takes the middle gray,
        but its series is drawn in a color of its own (`write_gradient`).
    """
    lo, hi = color_range
    scaled = np.nan_to_num(values.cast(pl.Float64).to_numpy(), nan=(lo + hi) / 2)
    scaled = (scaled - lo) / (hi - lo) if hi > lo else np.full_like(scaled, 0.5)
    return 1 + np.rint(np.clip(scaled, 0, 1) * 254).astype(np.uint8)


def write_gradient(
    out: Path,
    keys: np.ndarray,
    values: pl.Series,
    rows: np.ndarray,
    grid: BinGrid,
    ncol: int,
    color_range: tuple[float, float],
    shapes: list[str | None],
    sizes: list[int],
    solid: dict[int, str] | None = None,
) -> list[list[int] | None]:
    """Write the PNGs of a gradient into the images file, one per series; return where each lies.

    Each pixel's gray is its representative row's color value over
    `color_range`, from 1 to 255 (0 is an empty pixel); the page maps the
    grays to the colors of its color scale. A gradient has a single color,
    so its series are the symbol levels, or one without a symbol; then
    again for the missing level of the color column
    (`ddviz.shared.missing.MISSING`), whose series are masks in one color
    (`solid`), as `write_images` draws them, never grays.

    Parameters
    ----------
    out : pathlib.Path
        Directory of the task.
    keys : numpy.ndarray
        Keys of the non-empty bins.
    values : polars.Series
        Color value of each bin's representative row.
    rows : numpy.ndarray
        Index of each bin's representative row.
    grid : BinGrid
        Key space of the bins.
    ncol : int
        Panels to a row of tiles.
    color_range : tuple of float
        Values of gray 1 and gray 255.
    shapes : list of str or None
        Shape of the markers, as in `write_images`.
    sizes : list of int
        Size of the markers, as in
        `write_images`; where the markers of a series overlap, the point of
        the largest row is on top (`ddviz.compute.shapes.spread_top`).
    solid : dict of int to str, optional
        Series drawn as masks in a color, by their index: those of the
        missing color level.

    Returns
    -------
    list
        ``[offset, length]`` of each series' PNG, or None for one without
        bins.
    """
    grays = gradient_grays(values, color_range)
    images: list[list[int] | None] = [None] * grid.n_series
    pixel = pixels(keys, grid)
    offset = 0
    with open(out / IMAGES, "wb") as file:
        for s, at in by_series(keys, grid):
            shape = marker(shapes[s % len(shapes)], sizes[s % len(sizes)])
            if solid and s in solid:
                layer = spread(series_layer(pixel[at], grid), shape)
                png = encode_mask(atlas(layer, ncol), solid[s])
            else:
                layer = spread_top(
                    pixel[at],
                    grays[at],
                    rows[at],
                    (grid.n_panels, grid.height, grid.width),
                    shape,
                )
                png = encode_levels(atlas(layer, ncol))
            file.write(png)
            images[s] = [offset, len(png)]
            offset += len(png)
    return images


def write_lines(
    out: Path,
    lines: LinePixels,
    grid: BinGrid,
    ncol: int,
    n_layers: int,
    line_width: int,
    colors: dict[int, str],
    grays: np.ndarray | None = None,
) -> list[list[int] | None]:
    """Append the PNGs of the lines to the images file, one per color level; return where each lies.

    Parameters
    ----------
    out : pathlib.Path
        Directory of the task, whose images file the points' images were
        written into (`write_images`, `write_gradient`).
    lines : LinePixels
        The pixels the lines cover, one pixel wide (`ddviz.compute.lines`).
    grid : BinGrid
        Key space of the bins: the panels and their pixels.
    ncol : int
        Panels to a row of tiles.
    n_layers : int
        The color levels.
    line_width : int
        Width of the lines in pixels (`ddviz.compute.lines.stroke`).
    colors : dict of int to str
        Color of the lines of each color level drawn as a mask.
    grays : numpy.ndarray, optional
        For a gradient, the gray from 1 to 255 of the row of each rank
        (item ``r - 1``), as `write_gradient` writes them; the color levels
        not in `colors` are drawn in these grays, the color of the last
        segment on top where several cover a pixel.

    Returns
    -------
    list
        ``[offset, length]`` of each color level's PNG, or None for one
        without lines.
    """
    shape = (grid.n_panels, grid.height, grid.width)
    pen = stroke(line_width)
    found: list[list[int] | None] = [None] * n_layers
    with open(out / IMAGES, "ab") as file:
        offset = file.tell()
        for layer in np.unique(lines.layer):
            at = lines.layer == layer
            pixel = lines.pixel[at]
            if int(layer) in colors or grays is None:
                dense = np.zeros(int(np.prod(shape)), dtype=bool)
                dense[pixel] = True
                mask = spread(dense.reshape(shape), pen)
                png = encode_mask(atlas(mask, ncol), colors[int(layer)])
            else:
                rank = lines.rank[at]
                order = np.argsort(rank, kind="stable")
                top = np.zeros(int(np.prod(shape)), dtype=np.int64)
                # The last assignment to a pixel stays: the largest rank.
                top[pixel[order]] = rank[order]
                top = spread(top.reshape(shape), pen)
                lookup = np.concatenate([np.zeros(1, dtype=np.uint8), grays])
                png = encode_levels(atlas(lookup[top], ncol))
            file.write(png)
            found[int(layer)] = [offset, len(png)]
            offset += len(png)
    return found
