"""Shared fixtures: a small scatter dataset as a Parquet file, columns of times with a time zone and no time zone data of the OS, links to folders, and the launch arguments of the tests' browser.

`TEST_SHARD` (`<i>/<n>`, CI's matrix of the Test jobs) keeps one shard of the
tests marked neither `e2e` nor `js` (`tests/shards.py`).

The browser of the E2E and JS tests (pytest-playwright's session `browser`)
draws 2D canvases in software (`CANVAS_ARGUMENT`), as on CI, whose runners
have no GPU (Issue #392).
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import zoneinfo
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.shared.scatter import ScatterSpec
from tests.shards import keep_shard

# Chrome draws 2D canvases on the GPU where there is one, and a canvas read
# back with `getImageData` goes on in software: the first drawing's pixels
# differ from the later ones' and from CI's. The tests that compare canvas
# pixels assume software drawing (`tests/e2e/test_canvas_raster.py`).
CANVAS_ARGUMENT = "--disable-accelerated-2d-canvas"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Keep one shard of the tests marked neither `e2e` nor `js` when `TEST_SHARD` is `<i>/<n>` (CI's matrix)."""
    keep_shard(config, items, "TEST_SHARD", lambda item: not item.get_closest_marker("e2e") and not item.get_closest_marker("js"))


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args: dict) -> dict:
    """Return pytest-playwright's launch arguments with `CANVAS_ARGUMENT` after its own `args`.

    Here and not in `tests/e2e/conftest.py`: the session's `browser` is made
    once, by the first test that asks for it, which may be a JS test.
    """
    return {**browser_type_launch_args, "args": [*browser_type_launch_args.get("args", []), CANVAS_ARGUMENT]}


@pytest.fixture(params=["symlink", "junction"])
def folder_link(request: pytest.FixtureRequest) -> Callable[[Path, Path], None]:
    """Return what makes a link to a folder: a symbolic link, then a junction (Issue #590).

    The test is skipped where the link cannot be made: a symbolic link on
    Windows without the right to make one, a junction outside Windows.
    """

    def make(link: Path, target: Path) -> None:
        if request.param == "symlink":
            try:
                os.symlink(target, link, target_is_directory=True)
            except OSError as error:
                pytest.skip(f"cannot make a symbolic link: {error}")
        elif sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            pytest.skip("junctions are only on Windows")

    return make


@pytest.fixture
def no_os_time_zones() -> Iterator[None]:
    """Hide the OS's IANA time zone data while the test runs; put it back after.

    `zoneinfo` then finds a time zone only in the ``tzdata`` package, as on
    Windows, which has no such data: a test of a column with a time zone
    fails without the package on Linux too (Issue #567).
    """
    zoneinfo.reset_tzpath(to=[])
    zoneinfo.ZoneInfo.clear_cache()
    yield
    zoneinfo.reset_tzpath()
    zoneinfo.ZoneInfo.clear_cache()


@pytest.fixture
def time_zone_frame() -> pl.DataFrame:
    """Return two columns of times with a time zone: ``tokyo`` (us, Asia/Tokyo) and ``new_york`` (ms, America/New_York).

    Each has 2026-01-01 00:00:00 UTC and a null; a table shows the first as
    the time on the column's zone's clock: 2026-01-01 09:00:00 and
    2025-12-31 19:00:00.
    """
    utc = pl.Series([dt.datetime(2026, 1, 1, tzinfo=dt.UTC), None])
    return pl.DataFrame(
        {
            "tokyo": utc.dt.convert_time_zone("Asia/Tokyo"),
            "new_york": utc.dt.cast_time_unit("ms").dt.convert_time_zone("America/New_York"),
        }
    )


@pytest.fixture
def scatter_frame() -> pl.DataFrame:
    """Return 2000 rows with x, y, a label column and two categorical columns, plus a few invalid rows."""
    rng = np.random.default_rng(0)
    n = 2000
    frame = pl.DataFrame(
        {
            "x": rng.normal(0, 1, n),
            "y": rng.normal(0, 1, n),
            "label": [f"r{i}" for i in range(n)],
            "color": rng.choice(["a", "b", "c"], n),
            "facet": rng.choice(["p", "q"], n),
        }
    )
    invalid = pl.DataFrame(
        {
            "x": [None, float("inf"), 0.0],
            "y": [0.0, 0.0, 0.0],
            "label": ["null-x", "inf-x", "null-color"],
            "color": ["a", "a", None],
            "facet": ["p", "p", "p"],
        }
    )
    return pl.concat([frame, invalid])


@pytest.fixture
def scatter_path(tmp_path: Path, scatter_frame: pl.DataFrame) -> Path:
    """Write `scatter_frame` to a Parquet file with several row groups."""
    path = tmp_path / "scatter.parquet"
    scatter_frame.write_parquet(path, row_group_size=500)
    return path


@pytest.fixture
def scatter_spec(scatter_path: Path) -> ScatterSpec:
    """Return a spec plotting `scatter_path` colored by color and faceted by facet."""
    return ScatterSpec(
        files={c: [str(scatter_path)] for c in ["x", "y", "label", "color", "facet"]},
        x=["x"],
        y=["y"],
        color="color",
        row=None,
        col="facet",
        width=400,
        height=300,
        hover=["x", "y", "label", "color", "facet"],
    )


@pytest.fixture
def folder_parts(scatter_frame: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """Return `scatter_frame` split into three files whose columns differ.

    ``n`` is Int32 in the first file and Int64 in the second; the second
    lacks ``label``; the third lacks ``n``. Natural order puts part-10 last.
    """
    n = pl.int_range(pl.len()).alias("n")
    return {
        "part-1.parquet": scatter_frame[:700].with_columns(n.cast(pl.Int32)),
        "part-2.parquet": scatter_frame[700:1400]
        .drop("label")
        .with_columns(n.cast(pl.Int64)),
        "part-10.parquet": scatter_frame[1400:],
    }


@pytest.fixture
def folder_frame(folder_parts: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """Return the rows of `folder_path` as one table, in reading order."""
    return pl.concat(folder_parts.values(), how="diagonal_relaxed")


@pytest.fixture
def folder_path(tmp_path: Path, folder_parts: dict[str, pl.DataFrame]) -> Path:
    """Write `folder_parts` into a folder with a file that is not Parquet."""
    path = tmp_path / "folder"
    path.mkdir()
    for name, part in folder_parts.items():
        part.write_parquet(path / name, row_group_size=300)
    (path / "_SUCCESS").write_bytes(b"")
    return path
