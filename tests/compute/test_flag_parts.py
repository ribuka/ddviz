"""The parts of a flag column, written from the parts of the numeric column it cuts (`ddviz.compute.flags`, Issue #387)."""

from __future__ import annotations

import math
from pathlib import Path

import polars as pl
import pytest

from ddviz.compute.flags import run_flag
from ddviz.shared.flags import flag_texts
from ddviz.shared.manifest import read_manifest
from ddviz.shared.tasks import FlagTask

NAN = math.nan
INF = math.inf
#: The float column in 2 files: null and NaN are no value, ±inf compare as numbers.
FLOATS = [[5.0, 10.0, 15.0, None], [NAN, INF, -INF]]
#: The integer column in 2 files.
INTEGERS = [[5, 10], [15, None]]


def _parts(tmp_path: Path, files: list[list], dtype: pl.DataType) -> list[str]:
    """Write a part of the column ``t`` per file and return their paths."""
    parts = []
    for i, values in enumerate(files):
        path = tmp_path / f"t{i}.parquet"
        pl.DataFrame({"t": values}, schema={"t": dtype}).write_parquet(path)
        parts.append(str(path))
    return parts


def _run(tmp_path: Path, sources: list[str], op: str) -> tuple[list[pl.Series], dict]:
    """Write the parts of the flag of ``t`` by `op` and 10; return them and the manifest."""
    out = tmp_path / f"out-{op}"
    out.mkdir()
    parts = [str(tmp_path / f"flag-{op}-{i}.parquet") for i in range(len(sources))]
    task = FlagTask("t", "t_flag", op, 10.0, list(flag_texts(op, 10.0)), sources, parts)
    run_flag(task, out, lambda _: None)
    return [pl.read_parquet(p)["t_flag"] for p in parts], read_manifest(out)


@pytest.mark.parametrize("op", ["ge", "gt", "le", "lt"])
def test_a_float_column_is_flagged_by_the_condition(tmp_path: Path, op: str) -> None:
    """Each row takes its side of the condition; null and NaN take null; a part per file of its rows."""
    held, other = flag_texts(op, 10.0)
    expected = {
        "ge": [other, held, held, None, None, held, other],
        "gt": [other, other, held, None, None, held, other],
        "le": [held, held, other, None, None, other, held],
        "lt": [held, other, other, None, None, other, held],
    }[op]
    found, manifest = _run(tmp_path, _parts(tmp_path, FLOATS, pl.Float64), op)
    assert [len(s) for s in found] == [4, 3]
    assert all(s.dtype == pl.String for s in found)
    assert pl.concat(found).to_list() == expected
    assert sorted(manifest["nonnull"].values()) == [2, 3]


def test_the_values_of_ge_by_10(tmp_path: Path) -> None:
    """``ge`` by 10 gives the values of the Issue's example."""
    found, _ = _run(tmp_path, _parts(tmp_path, FLOATS, pl.Float64), "ge")
    assert pl.concat(found).to_list() == ["< 10", ">= 10", ">= 10", None, None, ">= 10", "< 10"]


@pytest.mark.parametrize("op", ["ge", "gt", "le", "lt"])
def test_an_integer_column_is_flagged_alike(tmp_path: Path, op: str) -> None:
    """An integer column follows the same rule: its null takes null."""
    floats, _ = _run(tmp_path / "f", _parts(_folder(tmp_path / "f"), [[5.0, 10.0], [15.0, None]], pl.Float64), op)
    integers, manifest = _run(tmp_path / "i", _parts(_folder(tmp_path / "i"), INTEGERS, pl.Int64), op)
    assert [s.to_list() for s in integers] == [s.to_list() for s in floats]
    assert sorted(manifest["nonnull"].values()) == [1, 2]


def _folder(path: Path) -> Path:
    path.mkdir()
    return path
