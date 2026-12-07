"""Tests of the columns by expression in the child: their values, the check of their types, and the table read with them (Issue #558)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_series_equal

from ddcommon.compute.flagexpr import kept_type
from ddviewer.compute.tasks import answer
from ddviewer.shared.tasks import ExpressionCheckTask, ExpressionWriteTask, TableTask
from ddviewer.shared.transforms import (
    Transform,
    cache_key,
    partial_file,
    transform_file,
)

START = dt.datetime(2026, 1, 1)  # noqa: DTZ001 - a naive datetime, as a Parquet one without a time zone


@pytest.fixture
def files(tmp_path: Path) -> tuple[str, ...]:
    """Write two files of 13 and 12 rows in row groups of 4: ``n`` 0 to 24, ``x`` with NaN and null, ``s`` text, ``t`` datetimes."""
    rows = list(range(25))
    frame = pl.DataFrame(
        {
            "n": rows,
            "x": [float("nan") if i % 5 == 0 else None if i % 7 == 0 else i / 2 for i in rows],
            "s": [None if i % 6 == 0 else f"v{i % 4}" for i in rows],
            "t": [START + dt.timedelta(hours=i) for i in rows],
        }
    )
    paths = (tmp_path / "a.parquet", tmp_path / "b.parquet")
    frame.slice(0, 13).write_parquet(paths[0], row_group_size=4)
    frame.slice(13).write_parquet(paths[1], row_group_size=4)
    return tuple(str(p) for p in paths)


def _expected(files: tuple[str, ...], expr: pl.Expr) -> pl.Series:
    """Return the values of `expr` over the files read as one, its float columns' NaN taken for null, of the type it keeps."""
    frame = pl.concat([pl.read_parquet(f) for f in files])
    frame = frame.with_columns(pl.col(pl.Float64).fill_nan(None))
    found = frame.select(expr.alias("e"))["e"]
    return found.cast(kept_type(found.dtype))


def _write(files: tuple[str, ...], tmp_path: Path, expr: str, name: str = "e", transform_id: int = 1) -> tuple[dict, Path]:
    """Write a column by expression and return the answer and its file."""
    path = transform_file(tmp_path / "cache", transform_id)
    return answer(ExpressionWriteTask(files, (), expr, name, str(path)).to_dict()), path


@pytest.mark.parametrize(
    ("expr", "direct", "dtype"),
    [
        ('pl.col("n") * 2 + 1', pl.col("n") * 2 + 1, pl.Int64),
        ('pl.col("x") * 2', pl.col("x") * 2, pl.Float64),
        ('pl.col("x").is_null()', pl.col("x").is_null(), pl.String),
        ('pl.col("s").str.to_uppercase()', pl.col("s").str.to_uppercase(), pl.String),
        ('pl.col("t") + pl.duration(days=1)', pl.col("t") + pl.duration(days=1), pl.Datetime("us")),
        ('pl.col("n") > 10', pl.col("n") > 10, pl.String),
        ('pl.when(pl.col("x") > 3).then(pl.col("n")).otherwise(None)', pl.when(pl.col("x") > 3).then(pl.col("n")).otherwise(None), pl.Int64),
    ],
    ids=["number", "float with NaN", "NaN as null", "string", "datetime", "boolean", "when"],
)
def test_the_values_are_those_of_polars_over_every_row_in_order(
    files: tuple[str, ...], tmp_path: Path, expr: str, direct: pl.Expr, dtype: pl.DataType
) -> None:
    """Every row of both files, in their order, has polars' value of the expression, of the type it keeps."""
    found, path = _write(files, tmp_path, expr)
    assert found == {"response": {}}
    written = pl.read_parquet(path)
    assert written.columns == ["e"]
    assert written["e"].dtype == dtype
    assert_series_equal(written["e"], _expected(files, direct))
    assert not partial_file(path).exists()


def test_an_expression_polars_cannot_build_is_refused_leaving_no_file(files: tuple[str, ...], tmp_path: Path) -> None:
    """A call the allow list lets through with arguments polars does not take is refused, not a failure of the child."""
    found, path = _write(files, tmp_path, 'pl.col("n").clip(1, 2, 3)')
    assert found["error"].startswith("Could not make the column: ")
    assert not path.exists()
    assert not partial_file(path).exists()


def test_a_value_that_fails_leaves_no_file(files: tuple[str, ...], tmp_path: Path) -> None:
    """A cast of a text that is no number fails on the rows, with polars' first paragraph."""
    found, path = _write(files, tmp_path, 'pl.col("s").cast(pl.Int64)')
    assert found["error"].startswith("Could not make the column: ")
    assert "\n\n" not in found["error"]
    assert not path.exists()
    assert not partial_file(path).exists()


@pytest.mark.parametrize(
    ("expr", "ok"),
    [
        ('pl.col("x") * 2', True),
        ('pl.col("s").str.len_chars()', True),
        ('pl.col("n").str.len_chars()', False),
        ('pl.col("t").dt.year() + pl.col("n")', True),
        ('pl.col("s") - 1', False),
        ('pl.col("n").clip(1, 2, 3)', False),
    ],
)
def test_the_types_are_checked_without_rows(files: tuple[str, ...], expr: str, ok: bool) -> None:
    """The check runs the expression on the types of the columns it reads; a mismatch tells polars' message."""
    found = answer(ExpressionCheckTask(files, (), expr).to_dict())
    if ok:
        assert found == {"response": {}}
    else:
        assert found["error"].startswith("Types do not match (polars): ")


def _transform(files: tuple[str, ...], tmp_path: Path, expr: str, name: str, transform_id: int, readable: bool = False) -> Transform:
    """Write a column by expression and return its transform."""
    found, path = _write(files, tmp_path, expr, name, transform_id)
    assert found == {"response": {}}
    return Transform(transform_id, "expression", {"name": name, "expr": expr}, (name,), ("n",), str(path), readable)


def _table(files: tuple[str, ...], tmp_path: Path, op: str, request: dict, transforms: tuple[Transform, ...]) -> dict:
    """Return the response of a task of the table with `transforms`."""
    cache = tmp_path / "cache"
    cache.mkdir(exist_ok=True)
    found = answer(TableTask(op, files, str(cache), request, transforms).to_dict())
    assert "error" not in found, found
    return found["response"]


def test_the_table_has_the_added_column_after_the_files(files: tuple[str, ...], tmp_path: Path) -> None:
    """``info`` lists it last with its type; a read across the row groups and the files has its values."""
    added = (_transform(files, tmp_path, 'pl.col("n") * 10', "m", 1),)
    info = _table(files, tmp_path, "info", {}, added)
    assert info["total_rows"] == 25
    assert [(c["name"], c["type"]) for c in info["columns"]] == [("n", "i64"), ("x", "f64"), ("s", "str"), ("t", "datetime[μs]"), ("m", "i64")]
    read = _table(files, tmp_path, "read", {"seq": 1, "rows": [10, 16], "columns": [0, 5]}, added)
    assert read["cells"][0] == [str(i) for i in range(10, 16)]
    assert read["cells"][4] == [str(i * 10) for i in range(10, 16)]


def test_a_sort_a_filter_and_a_summary_of_the_added_column(files: tuple[str, ...], tmp_path: Path) -> None:
    """The added column sorts and filters the rows and has its summary, as polars finds them."""
    added = (_transform(files, tmp_path, '25 - pl.col("n")', "m", 1),)
    view = {"sort": {"column": "m", "descending": False}, "filters": {"ranges": {"m": ["3", "8"]}}}
    read = _table(files, tmp_path, "read", {"seq": 1, "rows": [0, 25], "columns": [0, 5], "view": view}, added)
    assert read["total_rows"] == 6
    assert read["cells"][4] == [str(i) for i in range(3, 9)]
    assert read["cells"][0] == [str(25 - i) for i in range(3, 9)]
    stats = _table(files, tmp_path, "stats", {"seq": 2, "column": 4}, added)
    assert (stats["rows"], stats["nulls"]) == (25, 0)
    assert (stats["histogram"]["minimum"], stats["histogram"]["maximum"]) == ("1", "25")


def test_a_column_by_expression_reads_a_readable_transform_s_column(files: tuple[str, ...], tmp_path: Path) -> None:
    """The columns it reads come from the table with the transforms, not from the files alone (a join's columns)."""
    joined = _transform(files, tmp_path, 'pl.col("n") + 100', "j", 1, readable=True)
    path = transform_file(tmp_path / "cache", 2)
    found = answer(ExpressionWriteTask(files, (joined,), 'pl.col("j") * 2', "e", str(path)).to_dict())
    assert found == {"response": {}}
    assert pl.read_parquet(path)["e"].to_list() == [(i + 100) * 2 for i in range(25)]
    checked = answer(ExpressionCheckTask(files, (joined,), 'pl.col("j").str.len_chars()').to_dict())
    assert checked["error"].startswith("Types do not match (polars): ")


def test_the_table_without_the_transform_is_the_files_again(files: tuple[str, ...], tmp_path: Path) -> None:
    """After a transform is removed, the table's tasks carry none: the files' columns only."""
    _transform(files, tmp_path, 'pl.col("n") * 10', "m", 1)
    info = _table(files, tmp_path, "info", {}, ())
    assert [c["name"] for c in info["columns"]] == ["n", "x", "s", "t"]


def test_the_cache_key_changes_with_the_transforms(files: tuple[str, ...], tmp_path: Path) -> None:
    """Adding, changing or removing a transform gives another key; the same list, the same key."""
    first = Transform(1, "expression", {"name": "m", "expr": 'pl.col("n")'}, ("m",), ("n",), str(tmp_path / "1.parquet"))
    other = Transform(1, "expression", {"name": "m", "expr": 'pl.col("n") + 1'}, ("m",), ("n",), str(tmp_path / "1.parquet"))
    second = Transform(2, "expression", {"name": "k", "expr": 'pl.col("n")'}, ("k",), ("n",), str(tmp_path / "2.parquet"))
    keys = {cache_key(files, t) for t in [(), (first,), (other,), (first, second), (second,)]}
    assert len(keys) == 5
    assert cache_key(files, (first,)) == cache_key(files, (first,))


def test_a_sort_of_the_table_with_transforms_does_not_use_the_cache_before_them(files: tuple[str, ...], tmp_path: Path) -> None:
    """The same sort, after the added column is made again with other values, reads the new values."""
    view = {"sort": {"column": "m", "descending": True}, "filters": {}}
    request = {"seq": 1, "rows": [0, 3], "columns": [0, 5], "view": view}
    first = (_transform(files, tmp_path, 'pl.col("n")', "m", 1),)
    assert _table(files, tmp_path, "read", request, first)["cells"][0] == ["24", "23", "22"]
    second = (_transform(files, tmp_path, '0 - pl.col("n")', "m", 2),)
    assert _table(files, tmp_path, "read", request, second)["cells"][0] == ["0", "1", "2"]


def test_an_unknown_task_is_refused() -> None:
    """A task of another ``op`` is an error, not a guess."""
    with pytest.raises(ValueError, match="unknown task: 'plot'"):
        answer({"op": "plot"})
