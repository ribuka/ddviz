"""Tests of writing a part of the column cache under a temporary name, then renaming it."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from ddviz.compute.parts import sink_part, write_part

_FRAME = pl.DataFrame({"x": [1.5, None, 3.0], "s": ["a", "b", None]})


@pytest.mark.parametrize("engine", ["auto", "streaming"])
def test_sink_part_writes_the_final_name_only(tmp_path: Path, engine: str) -> None:
    """`sink_part` makes the missing directories, writes the frame at the final name, and leaves no temporary file."""
    file = tmp_path / "cache" / "x" / "0.parquet"

    sink_part(_FRAME.lazy(), str(file), engine=engine)

    assert [p for p in tmp_path.rglob("*") if p.is_file()] == [file]
    assert_frame_equal(pl.read_parquet(file), _FRAME)


def test_write_part_writes_the_final_name_only(tmp_path: Path) -> None:
    """`write_part` makes the missing directories, writes the frame at the final name, and leaves no temporary file."""
    file = tmp_path / "cache" / "x" / "0.parquet"

    write_part(_FRAME, str(file))

    assert [p for p in tmp_path.rglob("*") if p.is_file()] == [file]
    assert_frame_equal(pl.read_parquet(file), _FRAME)
