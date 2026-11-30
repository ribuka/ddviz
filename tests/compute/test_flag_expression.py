"""The flags by expression in the child: their values, the check of their types and their parts (`ddviz.compute.flagexpr`, Issue #404)."""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import polars as pl
import pytest

from ddviz.compute.flagexpr import run_flag_check, run_flag_expression
from ddviz.shared.manifest import read_manifest
from ddviz.shared.tasks import FlagCheckTask, FlagExpressionTask

HEAT = 'pl.when((pl.col("a") > 10) & (pl.col("b") == "x")).then(pl.lit("hot")).otherwise(pl.lit("cold")).alias("heat")'


def _parts(tmp_path: Path, columns: dict[str, list[list]], dtypes: dict[str, pl.DataType]) -> dict[str, list[str]]:
    """Write a part per column and file; return the parts of each column."""
    parts: dict[str, list[str]] = {}
    for column, files in columns.items():
        for i, values in enumerate(files):
            path = tmp_path / f"{column}{i}.parquet"
            pl.DataFrame({column: values}, schema={column: dtypes[column]}).write_parquet(path)
            parts.setdefault(column, []).append(str(path))
    return parts


def _write(tmp_path: Path, expr: str, sources: dict[str, list[str]]) -> tuple[list[list], dict]:
    """Write the parts of the flag `expr` named ``f``; return their values and the manifest."""
    out = tmp_path / "out"
    out.mkdir()
    count = len(next(iter(sources.values())))
    parts = [str(tmp_path / f"f{i}.parquet") for i in range(count)]
    run_flag_expression(FlagExpressionTask(expr, "f", sources, parts), out, lambda _: None)
    return [pl.read_parquet(p)["f"].to_list() for p in parts], read_manifest(out)


def test_a_flag_by_expression_combines_columns_per_file(tmp_path: Path) -> None:
    """The expression reads every column of the same file; a part per file of its rows, strings, with its non-null values."""
    sources = _parts(
        tmp_path,
        {"a": [[5.0, 15.0, 15.0], [20.0, None]], "b": [["x", "x", "y"], ["x", "x"]]},
        {"a": pl.Float64, "b": pl.String},
    )
    found, manifest = _write(tmp_path, HEAT, sources)
    assert found == [["cold", "hot", "cold"], ["hot", "cold"]]
    assert sorted(manifest["nonnull"].values()) == [2, 3]


def test_nan_is_null_and_the_result_a_string(tmp_path: Path) -> None:
    """NaN of a float column is null before the expression, so ``NaN > 1`` is null, not true; a Boolean result is ``true`` or ``false``; a null result is null."""
    sources = _parts(tmp_path, {"a": [[0.0, 2.0, math.nan, None]]}, {"a": pl.Float64})
    found, manifest = _write(tmp_path, '(pl.col("a") > 1).alias("f")', sources)
    assert found == [["false", "true", None, None]]
    assert list(manifest["nonnull"].values()) == [2]


def test_dates_texts_and_numbers(tmp_path: Path) -> None:
    """A datetime compares with ``pl.datetime``, text by its namespace, a number cast to a string as written."""
    sources = _parts(
        tmp_path,
        {
            "t": [[dt.datetime(2026, 10, 30), dt.datetime(2026, 11, 1)]],  # noqa: DTZ001 - a column without a zone
            "s": [["Tokyo", "osaka"]],
            "n": [[1, 25]],
        },
        {"t": pl.Datetime("us"), "s": pl.String, "n": pl.Int64},
    )
    expr = (
        'pl.when(pl.col("t") >= pl.datetime(2026, 10, 31)).then(pl.col("n") * 2)'
        '.when(pl.col("s").str.to_lowercase().str.starts_with("tok")).then(pl.lit("T"))'
        '.otherwise(pl.lit("other")).alias("f")'
    )
    found, _ = _write(tmp_path, expr, sources)
    assert found == [["T", "50"]]


def test_a_value_that_fails_fails_the_task(tmp_path: Path) -> None:
    """A strict cast of a text that is no number fails on the value: the task raises polars' error."""
    sources = _parts(tmp_path, {"b": [["1", "x"]]}, {"b": pl.String})
    with pytest.raises(pl.exceptions.InvalidOperationError):
        _write(tmp_path, '(pl.col("b").cast(pl.Int64) > 0).alias("f")', sources)


def _check(tmp_path: Path, expr: str) -> dict:
    """Check `expr` against ``a`` (a float), ``t`` (a datetime) and ``j`` (a string without a schema file)."""
    schema = tmp_path / "schema.parquet"
    pl.DataFrame(schema={"a": pl.Float64, "t": pl.Datetime("us")}).write_parquet(schema)
    out = tmp_path / "check"
    out.mkdir(exist_ok=True)
    found = {c: [str(schema), c] for c in ("a", "t") if f'"{c}"' in expr}
    run_flag_check(FlagCheckTask(expr, found, ["j"] if '"j"' in expr else []), out, lambda _: None)
    return read_manifest(out)


@pytest.mark.parametrize(
    ("expr", "ok", "message"),
    [
        ('((pl.col("a") > 1) & (pl.col("j") == "x")).alias("f")', True, None),
        ('(pl.col("t") >= pl.datetime(2026, 1, 1)).alias("f")', True, None),
        ('(pl.col("t") >= "2026-01-01").alias("f")', False, "cannot compare 'date/datetime/time' to a string value"),
        ('(pl.col("a") + pl.col("j")).alias("f")', False, "arithmetic on dtypes f64 and str is not allowed"),
        ('pl.col("j").str.year().alias("f")', False, "year"),
    ],
    ids=["ok", "datetime", "datetime-text", "number-text", "no-method"],
)
def test_the_types_are_checked_without_rows(tmp_path: Path, expr: str, ok: bool, message: str | None) -> None:
    """The check reads the columns' types only and answers polars' message, its first paragraph, for an expression of the wrong types."""
    found = _check(tmp_path, expr)
    assert found["ok"] is ok
    if message is not None:
        assert message in found["message"]
        assert "\n\n" not in found["message"]


def test_a_set_of_signed_numbers(tmp_path: Path) -> None:
    """``is_in`` takes negative numbers of its list (a unary minus of a constant)."""
    sources = _parts(tmp_path, {"a": [[-1.5, 2.0, 1.5]]}, {"a": pl.Float64})
    found, _ = _write(tmp_path, 'pl.col("a").is_in([-1.5, 2.0]).alias("f")', sources)
    assert found == [["true", "true", "false"]]
