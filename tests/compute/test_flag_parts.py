"""The parts of a flag column, written from the parts of the column it cuts (`ddviz.compute.flags`, Issue #387, #403)."""

from __future__ import annotations

import datetime as dt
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


def _run(
    tmp_path: Path, sources: list[str], op: str, value: float | list | str = 10.0, temporal: str | None = None
) -> tuple[list[pl.Series], dict]:
    """Write the parts of the flag of ``t`` by `op` and `value` with its default values; return them and the manifest."""
    out = tmp_path / f"out-{op}"
    out.mkdir()
    parts = [str(tmp_path / f"flag-{op}-{i}.parquet") for i in range(len(sources))]
    texts = flag_texts(op, tuple(value) if isinstance(value, list) else value, temporal)
    task = FlagTask("t", "t_flag", op, value, list(texts), sources, parts)
    run_flag(task, out, lambda _: None)
    return [pl.read_parquet(p)["t_flag"] for p in parts], read_manifest(out)


def _flags(tmp_path: Path, values: list, dtype: pl.DataType, op: str, value: float | list | str) -> list:
    """Return the flag of a column of `values` in one file by `op` and `value`, each row as held (True), not (False) or null (None)."""
    found, _ = _run(tmp_path, _parts(tmp_path, [values], dtype), op, value)
    texts = _texts(op, value)
    return [None if v is None else v == texts[0] for v in found[0].to_list()]


def _texts(op: str, value: float | list | str) -> tuple[str, str]:
    return flag_texts(op, tuple(value) if isinstance(value, list) else value)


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


# ---- ranges, temporal columns and categorical columns (Issue #403) ----


def test_a_range_holds_both_ends(tmp_path: Path) -> None:
    """``between`` holds the rows from the lower to the upper end, both in; null and NaN take null."""
    values = [0.5, 1.0, 5.0, 10.0, 10.5, None, NAN, INF]
    assert _flags(tmp_path, values, pl.Float64, "between", [1, 10]) == [False, True, True, True, False, None, None, False]


def test_a_range_of_one_value(tmp_path: Path) -> None:
    """A range whose ends are alike holds that value only."""
    assert _flags(tmp_path, [1, 2, 3], pl.Int64, "between", [2, 2]) == [False, True, False]


DAY_MS = 86_400_000.0
#: 2026-10-31 15:00, and its milliseconds since 1970 (as the wall-clock time).
AT = dt.datetime(2026, 10, 31, 15, tzinfo=dt.UTC)
AT_MS = AT.timestamp() * 1000


@pytest.mark.parametrize(
    ("dtype", "values", "op", "value", "expected"),
    [
        (
            pl.Datetime("us"),
            [(AT - dt.timedelta(minutes=1)).replace(tzinfo=None), AT.replace(tzinfo=None), None],
            "ge",
            AT_MS,
            [False, True, None],
        ),
        (
            pl.Datetime("ns", "Asia/Tokyo"),
            [AT - dt.timedelta(hours=9), AT - dt.timedelta(hours=10)],
            "ge",
            AT_MS,
            [True, False],
        ),
        (pl.Date, [dt.date(1970, 1, 1), dt.date(1970, 1, 4), dt.date(1970, 1, 5)], "between", [DAY_MS, 3 * DAY_MS], [False, True, False]),
        (pl.Time, [dt.time(9), dt.time(15), dt.time(15, 0, 1)], "le", 15 * 3_600_000.0, [True, True, False]),
        (pl.Duration("ms"), [dt.timedelta(seconds=1), dt.timedelta(seconds=90), None], "gt", 60.0, [False, True, None]),
    ],
    ids=["datetime", "datetime-zoned-wall-clock", "date-range", "time", "duration-seconds"],
)
def test_a_temporal_column_compares_its_numbers(
    tmp_path: Path, dtype: pl.DataType, values: list, op: str, value: float | list, expected: list
) -> None:
    """A temporal column compares as the filter reads it: milliseconds of the wall-clock time, seconds for a duration."""
    assert _flags(tmp_path, values, dtype, op, value) == expected


@pytest.mark.parametrize(
    ("dtype", "values", "op", "value", "expected"),
    [
        (pl.String, ["Tokyo", "tokyo", "Osaka", None, ""], "eq", "Tokyo", [True, False, False, None, False]),
        (pl.String, ["Tokyo", "tokyo", "Osaka", None, ""], "ne", "Tokyo", [False, True, True, None, True]),
        (pl.String, ["a", ""], "eq", "", [False, True]),
        (pl.Boolean, [True, False, None], "eq", "true", [True, False, None]),
        (pl.Boolean, [True, False, None], "ne", "true", [False, True, None]),
        (pl.Int32, [1, 2], "eq", "1", [True, False]),
        (
            pl.String,
            ["New York City", "york new", "NEW YORK", "Newark", None],
            "contains",
            "york  NEW",
            [True, True, True, False, None],
        ),
    ],
    ids=["eq", "ne", "eq-empty", "eq-boolean", "ne-boolean", "eq-number-as-text", "contains-keywords"],
)
def test_a_categorical_column_compares_its_text(
    tmp_path: Path, dtype: pl.DataType, values: list, op: str, value: str, expected: list
) -> None:
    """``eq`` and ``ne`` compare the value as text exactly; ``contains`` holds every keyword, ignoring case, as the filter does."""
    assert _flags(tmp_path, values, dtype, op, value) == expected


def test_the_values_written_are_those_given(tmp_path: Path) -> None:
    """The flag takes the values of the task, not the defaults."""
    sources = _parts(tmp_path, [["Tokyo", "Osaka"]], pl.String)
    parts = [str(tmp_path / "flag.parquet")]
    out = tmp_path / "out"
    out.mkdir()
    run_flag(FlagTask("t", "hot", "eq", "Tokyo", ["east", "west"], sources, parts), out, lambda _: None)
    assert pl.read_parquet(parts[0])["hot"].to_list() == ["east", "west"]


#: Per kind of numeric or temporal column: its type, 4 values in order, and their numbers as a flag compares them.
KINDS = {
    "float": (pl.Float64, [1.0, 2.0, 3.0, 4.0], [1.0, 2.0, 3.0, 4.0]),
    "integer": (pl.Int64, [1, 2, 3, 4], [1, 2, 3, 4]),
    "datetime": (
        pl.Datetime("us"),
        [(AT + dt.timedelta(hours=k)).replace(tzinfo=None) for k in range(4)],
        [AT_MS + k * 3_600_000 for k in range(4)],
    ),
    "date": (pl.Date, [dt.date(1970, 1, 1 + k) for k in range(4)], [k * DAY_MS for k in range(4)]),
    "time": (pl.Time, [dt.time(k) for k in range(4)], [k * 3_600_000.0 for k in range(4)]),
    "duration": (pl.Duration("ms"), [dt.timedelta(seconds=k) for k in range(4)], [float(k) for k in range(4)]),
}
#: Per operator, whether a number holds of the condition with the value.
HOLDS = {
    "gt": lambda x, v: x > v,
    "ge": lambda x, v: x >= v,
    "lt": lambda x, v: x < v,
    "le": lambda x, v: x <= v,
    "between": lambda x, v: v[0] <= x <= v[1],
}


@pytest.mark.parametrize("op", list(HOLDS))
@pytest.mark.parametrize("kind", list(KINDS))
def test_every_kind_takes_every_operator(tmp_path: Path, kind: str, op: str) -> None:
    """Each numeric and temporal kind takes each of the 5 operators by its numbers, the 2nd value as the threshold and the 2nd to 3rd as the range; null takes null."""
    dtype, values, numbers = KINDS[kind]
    value = [numbers[1], numbers[2]] if op == "between" else numbers[1]
    expected = [HOLDS[op](x, value) for x in numbers] + [None]
    assert _flags(tmp_path, [*values, None], dtype, op, value) == expected
