"""The parts of a flag of a card of the local filter, written from the parts of the columns its condition reads (`ddviz.compute.filterflags`, Issue #680)."""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import polars as pl
import pytest

from ddviz.compute.filterflags import run_filter_flag
from ddviz.compute.rowfilter import filter_conditions
from ddviz.compute.scan import scan_columns
from ddviz.shared.manifest import read_manifest
from ddviz.shared.scatter import (
    ExpressionFilter,
    Filter,
    LocalFilter,
    filter_reads,
    read_column,
)
from ddviz.shared.tasks import FilterFlagTask

NAN = math.nan
INF = math.inf
UTC = dt.UTC


def _ms(day: int) -> float:
    """Return 2026-01-<day> 00:00 UTC as the number a datetime column is filtered by (milliseconds)."""
    return dt.datetime(2026, 1, day, tzinfo=UTC).timestamp() * 1000


def _day(day: int) -> dt.datetime:
    return dt.datetime(2026, 1, day, tzinfo=UTC)


#: The columns in 2 source files: a float with null, NaN and ±inf, an
#: integer with null, a datetime with null and a string with null.
FILES = [
    {
        "f": [1.0, None, NAN, 5.0],
        "i": [1, 2, 3, None],
        "d": [_day(1), _day(2), None, _day(3)],
        "s": ["a", "b", None, "abc"],
    },
    {
        "f": [INF, -INF, 10.0],
        "i": [10, 20, 30],
        "d": [_day(4), None, _day(5)],
        "s": ["b", "Abc", None],
    },
]
SCHEMA = {"f": pl.Float64, "i": pl.Int64, "d": pl.Datetime("us", "UTC"), "s": pl.String}
ROWS = [4, 3]

#: Each kind of condition of a card: the levels, the range (integer,
#: float, datetime), the text, with and without the (null) row, the missing
#: rows alone, the rows not missing, and expressions.
CONDITIONS: dict[str, LocalFilter] = {
    "levels": Filter("s", levels=["a", "b"]),
    "levels-or-null": Filter("s", levels=["b"], nulls=True),
    "is-null": Filter("s", nulls=True),
    "contains": Filter("s", contains="ab"),
    "contains-or-null": Filter("s", contains="ab", nulls=True),
    "float-range": Filter("f", range=[0.0, 10.0]),
    "float-range-or-null": Filter("f", range=[-INF, 5.0], nulls=True),
    "float-not-null": Filter("f"),
    "integer-range": Filter("i", range=[2.0, 20.0]),
    "integer-range-or-null": Filter("i", range=[2.0, 20.0], nulls=True),
    "datetime-range": Filter("d", range=[_ms(2), _ms(4)]),
    "datetime-not-null": Filter("d"),
    "expression": ExpressionFilter('pl.col("s").str.contains("b") & (pl.col("i") > 1)', ["s", "i"]),
    "expression-datetime": ExpressionFilter('pl.col("d").is_null()', ["d"]),
}

#: The rows some conditions keep, worked out by hand, both files one after another.
BY_HAND = {
    "levels": [True, True, False, False, True, False, False],
    "levels-or-null": [False, True, True, False, True, False, True],
    "float-range": [True, False, False, True, False, False, True],
    "float-range-or-null": [True, True, True, True, False, True, False],
    "expression": [False, True, False, False, True, True, False],
}


@pytest.fixture
def sources(tmp_path: Path) -> dict[str, list[str]]:
    """Return the parts of each column, one per source file, as the column cache holds them."""
    found: dict[str, list[str]] = {}
    for i, values in enumerate(FILES):
        for column, held in values.items():
            path = tmp_path / f"{column}{i}.parquet"
            pl.DataFrame({column: held}, schema={column: SCHEMA[column]}).write_parquet(path)
            found.setdefault(column, []).append(str(path))
    return found


def _kept(sources: dict[str, list[str]], condition: LocalFilter) -> list[bool]:
    """Return whether the local filter keeps each row, both files one after another: polars' ``filter`` of every row by the condition."""
    reads = filter_reads([condition])
    frame = scan_columns({c: sources[read_column(c)] for c in reads}, row_index="row")
    kept = set(frame.filter(filter_conditions([condition])[0]).select("row").collect()["row"].to_list())
    return [row in kept for row in range(sum(ROWS))]


def _run(tmp_path: Path, sources: dict[str, list[str]], condition: LocalFilter, labels: list[str]) -> tuple[list[pl.DataFrame], dict]:
    """Write the parts of the flag ``flag`` of `condition` with `labels`; return them and the manifest."""
    out = tmp_path / "out"
    out.mkdir()
    parts = [str(tmp_path / f"flag{i}.parquet") for i in range(len(ROWS))]
    files = {c: sources[read_column(c)] for c in filter_reads([condition])}
    run_filter_flag(FilterFlagTask(condition, files, "flag", labels, parts), out, lambda _: None)
    return [pl.read_parquet(p) for p in parts], read_manifest(out)


@pytest.mark.parametrize("case", list(CONDITIONS))
def test_the_flag_holds_the_first_value_where_the_filter_keeps_the_row(
    tmp_path: Path, sources: dict[str, list[str]], case: str
) -> None:
    """Each part has its file's rows, a string column without null, ``True`` where the local filter keeps the row (polars' ``filter`` of every row) and ``False`` elsewhere; the manifest counts every row as not null."""
    condition = CONDITIONS[case]
    written, manifest = _run(tmp_path, sources, condition, ["True", "False"])
    assert [len(p) for p in written] == ROWS
    assert all(p.schema == pl.Schema({"flag": pl.String}) for p in written)
    assert all(p["flag"].null_count() == 0 for p in written)
    values = [v for p in written for v in p["flag"].to_list()]
    kept = _kept(sources, condition)
    assert values == ["True" if k else "False" for k in kept]
    if case in BY_HAND:
        assert kept == BY_HAND[case]
    assert manifest["nonnull"] == {str(tmp_path / f"flag{i}.parquet"): n for i, n in enumerate(ROWS)}


def test_the_values_given_are_written_as_they_are(tmp_path: Path, sources: dict[str, list[str]]) -> None:
    """The values given, non-ASCII and with white space, are the values of the rows kept and of the others."""
    written, _ = _run(tmp_path, sources, CONDITIONS["levels"], ["東京 ", "other"])
    values = [v for p in written for v in p["flag"].to_list()]
    assert values == ["東京 " if k else "other" for k in BY_HAND["levels"]]
