"""Tests of the stacks of a categorical axis that do not fit their band, in a plot task's result: points at the center, their hover, the plot's data and the selection layer."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute.tasks.plot import run_plot, run_selection
from ddviz.compute.tasks.plotdata import run_plot_data
from ddviz.server.derive import selection_spec
from ddviz.server.hover import HoverIndex
from ddviz.shared.manifest import SelectionManifest, read_manifest
from ddviz.shared.scatter import ScatterSpec, Selection
from ddviz.shared.tasks import PlotDataTask, SourceFiles

# Rows of the two stacks, far more than a band holds.
SMALL = 100
LARGE = 10_000


@pytest.fixture
def stack_frame() -> pl.DataFrame:
    """Return stacks of `SMALL` and `LARGE` equal rows at one level, beside rows alone."""
    return pl.DataFrame(
        {
            "g": ["a"] * (SMALL + LARGE + 50),
            "y": [1.0] * SMALL + [2.0] * LARGE + list(np.linspace(3, 9, 50)),
        }
    )


@pytest.fixture
def stack_spec(tmp_path: Path, stack_frame: pl.DataFrame) -> ScatterSpec:
    """Return a spec of `stack_frame` with g on x as a categorical axis."""
    path = tmp_path / "stacks.parquet"
    stack_frame.write_parquet(path, row_group_size=1000)
    return ScatterSpec(
        files={c: [str(path)] for c in stack_frame.columns},
        x=["g"],
        y=["y"],
        color=None,
        symbol=None,
        row=None,
        col=None,
        width=400,
        height=300,
        hover=["g", "y"],
        categorical=["g"],
    )


@pytest.fixture
def index(tmp_path: Path, stack_spec: ScatterSpec) -> Iterator[HoverIndex]:
    """Run the plot task of `stack_spec` and open its result."""
    out = tmp_path / "task"
    out.mkdir()
    run_plot(stack_spec, out, lambda _: None)
    opened = HoverIndex(out)
    yield opened
    opened.close()


def _bins_at(index: HoverIndex, x: float, y: float) -> tuple[float, float]:
    """Return where value (x, y) lies in bins of the first panel."""
    (x0, x1), (y0, y1) = index.manifest.x_ranges[0], index.manifest.y_ranges[0]
    grid = index.grid
    return (x - x0) / (x1 - x0) * grid.width, (y - y0) / (y1 - y0) * grid.height


def test_a_stack_past_its_band_hovers_as_points_at_the_center(
    index: HoverIndex, stack_frame: pl.DataFrame
) -> None:
    """Every row is drawn, only the hover files are written, and the center of the large stack shows its last row and all its rows."""
    assert index.manifest.rows == stack_frame.height
    written = {f.name for f in index.out.glob("*.npy")}
    hover = {"keys.npy", "count.npy", "index.npy", "occupancy.npy"}
    assert written == hover | {c.file for c in index.manifest.columns}
    fx, fy = _bins_at(index, 0.0, 2.0)
    hit = index.lookup(0, fx, fy, 1.0, 1.0, [0])
    assert hit["row"] == SMALL + LARGE - 1
    assert hit["pixel_count"] == LARGE
    assert hit["values"] == {"g": "a", "y": 2.0}


def test_the_plot_data_holds_the_rows_at_the_center_once(
    tmp_path: Path, index: HoverIndex, stack_spec: ScatterSpec, stack_frame: pl.DataFrame
) -> None:
    """The drawn rows saved are every row once, those overlaid at the center too, as the plot counts them."""
    out = tmp_path / "data"
    out.mkdir()
    task = PlotDataTask(
        "parquet",
        "drawn",
        list(stack_spec.files),
        dict(stack_spec.files),
        SourceFiles([], [], "", {}, {}),
        "token",
        index.manifest.spec,
    )
    run_plot_data(task, out, lambda _: None)
    saved = pl.read_parquet(out / read_manifest(out)["file"])
    assert saved.drop("index").equals(stack_frame)
    assert saved.height == index.manifest.rows


@pytest.mark.parametrize(
    ("x_range", "rows"), [([-0.05, 0.05], LARGE), ([0.1, 0.3], 0)]
)
def test_a_box_around_the_center_selects_every_row_overlaid_there(
    tmp_path: Path, index: HoverIndex, x_range: list[float], rows: int
) -> None:
    """A box around the center of the large stack selects all its rows; one beside it, none."""
    selection = Selection(x="g", y="y", x_range=x_range, y_range=[1.5, 2.5])
    out = tmp_path / "layer"
    out.mkdir()
    run_selection(selection_spec(index.manifest, selection), out, lambda _: None)
    assert SelectionManifest.read(out).rows == rows
