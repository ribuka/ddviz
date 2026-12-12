"""The flags by expression in the child: their values, the check of their types and their parts (`ddviz.compute.flagexpr`, Issue #404)."""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_series_equal

from ddviz.compute.flagexpr import run_flag_check, run_flag_expression
from ddviz.compute.polarsexpr import flag_expression, kept_type
from ddviz.compute.temporal import listed_type
from ddviz.shared.flagallowed import (
    ALLOWED,
    DT_METHOD,
    LIST_METHOD,
    METHOD,
    PL_FUNCTION,
    STR_METHOD,
    STRUCT_METHOD,
    TYPE,
)
from ddviz.shared.manifest import read_manifest
from ddviz.shared.tasks import FlagCheckTask, FlagExpressionTask

HEAT = 'pl.when((pl.col("a") > 10) & (pl.col("b") == "x")).then(pl.lit("hot")).otherwise(pl.lit("cold"))'


def _parts(tmp_path: Path, columns: dict[str, list[list]], dtypes: dict[str, pl.DataType]) -> dict[str, list[str]]:
    """Write a part per column and file; return the parts of each column."""
    parts: dict[str, list[str]] = {}
    for column, files in columns.items():
        for i, values in enumerate(files):
            path = tmp_path / f"{column}{i}.parquet"
            pl.DataFrame({column: values}, schema={column: dtypes[column]}).write_parquet(path)
            parts.setdefault(column, []).append(str(path))
    return parts


def _written(tmp_path: Path, expr: str, sources: dict[str, list[str]]) -> tuple[list[pl.Series], dict]:
    """Write the parts of the flag `expr` named ``f``; return them and the manifest."""
    out = tmp_path / "out"
    out.mkdir()
    count = len(next(iter(sources.values())))
    parts = [str(tmp_path / f"f{i}.parquet") for i in range(count)]
    run_flag_expression(FlagExpressionTask(expr, "f", sources, parts), out, lambda _: None)
    return [pl.read_parquet(p)["f"] for p in parts], read_manifest(out)


def _write(tmp_path: Path, expr: str, sources: dict[str, list[str]]) -> tuple[list[list], dict]:
    """Write the parts of the flag `expr` named ``f``; return their values and the manifest."""
    parts, manifest = _written(tmp_path, expr, sources)
    return [p.to_list() for p in parts], manifest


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
    found, manifest = _write(tmp_path, '(pl.col("a") > 1)', sources)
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
        '.otherwise(pl.lit("other"))'
    )
    found, _ = _write(tmp_path, expr, sources)
    assert found == [["T", "50"]]


def test_a_value_that_fails_fails_the_task(tmp_path: Path) -> None:
    """A strict cast of a text that is no number fails on the value: the task raises polars' error."""
    sources = _parts(tmp_path, {"b": [["1", "x"]]}, {"b": pl.String})
    with pytest.raises(pl.exceptions.InvalidOperationError):
        _write(tmp_path, '(pl.col("b").cast(pl.Int64) > 0)', sources)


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
        ('((pl.col("a") > 1) & (pl.col("j") == "x"))', True, None),
        ('(pl.col("t") >= pl.datetime(2026, 1, 1))', True, None),
        ('(pl.col("t") >= "2026-01-01")', False, "cannot compare 'date/datetime/time' to a string value"),
        ('(pl.col("a") + pl.col("j"))', False, "arithmetic on dtypes f64 and str is not allowed"),
        ('pl.col("j").str.year()', False, "year"),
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
    found, _ = _write(tmp_path, 'pl.col("a").is_in([-1.5, 2.0])', sources)
    assert found == [["true", "true", "false"]]


def test_every_name_of_the_allow_list_is_one_of_polars() -> None:
    """Each function, type and method the allow list lists is one polars has (Issue #414): a method of an expression, or of ``pl.when`` for ``then``, ``when`` and ``otherwise``."""
    owners = {
        PL_FUNCTION: ((pl,), "pl."),
        TYPE: ((pl,), "pl."),
        METHOD: ((pl.col("a"), pl.when(True), pl.when(True).then(1)), "."),
        STR_METHOD: ((pl.col("a").str,), ".str."),
        LIST_METHOD: ((pl.col("a").list,), ".list."),
        STRUCT_METHOD: ((pl.col("a").struct,), ".struct."),
        DT_METHOD: ((pl.col("a").dt,), ".dt."),
    }
    for item in ALLOWED:
        if item.kind in owners:
            found, prefix = owners[item.kind]
            assert any(hasattr(owner, item.name.removeprefix(prefix)) for owner in found), item.name


# Expressions of the names Issue #414 added, with the columns of the two files.
# Expressions of the names Issue #414 added, with the same expression written
# with polars directly: the values are compared with those it gives.
PER_ROW = [
    ('(pl.col("a").ge(2) ^ pl.col("b").is_null())', pl.col("a").ge(2).xor(pl.col("b").is_null())),
    ('pl.col("a").clip(1, 3)', pl.col("a").clip(1, 3)),
    ('pl.col("s").replace({"x": "X", "y": None})', pl.col("s").replace({"x": "X", "y": None})),
    (
        'pl.col("s").replace_strict(["x", "y"], ["1", "2"], default=pl.col("s"))',
        pl.col("s").replace_strict(["x", "y"], ["1", "2"], default=pl.col("s")),
    ),
    ('pl.coalesce(pl.col("b"), pl.col("a"))', pl.coalesce(pl.col("b"), pl.col("a"))),
    ('pl.concat_str([pl.col("s"), pl.col("a")], separator="-")', pl.concat_str([pl.col("s"), pl.col("a")], separator="-")),
    ('pl.max_horizontal(pl.col("a"), pl.col("b"))', pl.max_horizontal(pl.col("a"), pl.col("b"))),
    (
        'pl.col("d").str.strptime(pl.Date, "%Y-%m-%d").dt.quarter()',
        pl.col("d").str.strptime(pl.Date, "%Y-%m-%d").dt.quarter(),
    ),
    ('pl.col("s").str.replace_all("x", "z")', pl.col("s").str.replace_all("x", "z")),
    ('pl.col("t").dt.truncate("1h")', pl.col("t").dt.truncate("1h")),
    ('(pl.col("t") + pl.duration(hours=1, minutes=30))', pl.col("t") + pl.duration(hours=1, minutes=30)),
]
FILES = [
    {"a": [1.0, 2.0, 3.0], "b": [None, 5.0, 1.0], "s": ["x", "y", "w"], "d": ["2026-01-02", "2026-05-06", None]},
    {"a": [4.0, 0.0], "b": [2.0, None], "s": ["y", None], "d": ["2026-12-31", "2026-07-01"]},
]
# A column without a zone.
TIMES = [
    [dt.datetime(2026, 1, 2, 3, 4), dt.datetime(2026, 1, 2, 5, 59), None],  # noqa: DTZ001
    [dt.datetime(2026, 2, 3, 4, 5), None],  # noqa: DTZ001
]
DTYPES = {"a": pl.Float64, "b": pl.Float64, "s": pl.String, "d": pl.String, "t": pl.Datetime}


@pytest.mark.parametrize(("expr", "direct"), PER_ROW)
def test_a_name_added_gives_the_values_of_polars_per_file(tmp_path: Path, expr: str, direct: pl.Expr) -> None:
    """A flag of a name Issue #414 added has, in each file, the values the same expression written with polars gives applied to that file alone, of the type it keeps (Issue #534)."""
    files = [{**f, "t": t} for f, t in zip(FILES, TIMES, strict=True)]
    columns = flag_expression(expr)[1]
    sources = _parts(tmp_path, {c: [f[c] for f in files] for c in columns}, DTYPES)
    found, _ = _write(tmp_path, expr, sources)
    frames = [pl.DataFrame({c: f[c] for c in columns}, schema={c: DTYPES[c] for c in columns}) for f in files]
    direct = direct.cast(kept_type(frames[0].select(direct).dtypes[0]))
    expected = [f.select(direct.alias("f"))["f"].to_list() for f in frames]
    assert found == expected


# Issue #444: the pieces of str.split and str.splitn in two files, with their
# values per file; a piece lacking is null (list.get raises in polars by
# default), the last field of splitn has the rest.
PATHS = [["a/b/c/d", "x/y", "/lead/z", "", None], ["p/q/r"]]
PIECES = [
    ('pl.col("p").str.split("/").list.get(2)', [["c", None, "z", None, None], ["r"]]),
    ('pl.col("p").str.split("/").list.get(-1)', [["d", "y", "z", "", None], ["r"]]),
    ('pl.col("p").str.split("/").list.get(-4)', [["a", None, None, None, None], [None]]),
    ('pl.col("p").str.split("/").list.first()', [["a", "x", "", "", None], ["p"]]),
    ('pl.col("p").str.split("/").list.last()', [["d", "y", "z", "", None], ["r"]]),
    ('pl.col("p").str.split("/").list.len()', [[4, 2, 3, 1, None], [3]]),
    ('pl.col("p").str.splitn("/", 3).struct.field("field_2")', [["c/d", None, "z", None, None], ["r"]]),
    ('pl.col("p").str.splitn("/", 3).struct.field("field_1")', [["b", "y", "lead", None, None], ["q"]]),
    (
        'pl.when(pl.col("p").str.split("/").list.len() > 2).then(pl.col("p").str.split("/").list.get(1)).otherwise(pl.lit("short"))',
        [["b", "short", "lead", "short", "short"], ["q"]],
    ),
]


@pytest.mark.parametrize(("expr", "expected"), PIECES)
def test_a_piece_of_a_split_per_file(tmp_path: Path, expr: str, expected: list[list]) -> None:
    """A piece of ``str.split`` or ``str.splitn`` is taken per row; one the row lacks is null, and the flag is made."""
    sources = _parts(tmp_path, {"p": PATHS}, {"p": pl.String})
    found, _ = _write(tmp_path, expr, sources)
    assert found == expected


def test_the_type_of_a_piece_is_checked(tmp_path: Path) -> None:
    """``str.split`` of a float column is told by the check, as polars tells it when run (its type alone resolves without an error)."""
    found = _check(tmp_path, 'pl.col("a").str.split("/").list.get(0)')
    assert found["ok"] is False
    assert "expected `String`, got `f64`" in found["message"]


# ---- the type a flag by expression keeps (Issue #534) ----

# Two files: an Int64 ``a``, a Float64 ``x`` with NaN, null and inf, a
# Datetime ``t`` and ``t0``, one with a time zone ``z``, and a string ``s``.
TYPED_FILES = [
    {
        "a": [1, None, 3],
        "x": [1.5, math.nan, None],
        "t": [dt.datetime(2026, 3, 31, 12), None, dt.datetime(2026, 11, 2)],  # noqa: DTZ001 - a column without a zone
        "t0": [dt.datetime(2026, 3, 30), dt.datetime(2026, 1, 1), None],  # noqa: DTZ001
        "z": [dt.datetime(2026, 1, 1, 23), None, dt.datetime(2026, 7, 1)],  # noqa: DTZ001 - given its zone below
        "s": ["p/q", None, "r"],
    },
    {
        "a": [-4, 5],
        "x": [math.inf, -2.0],
        "t": [dt.datetime(2026, 12, 31, 23, 59), dt.datetime(2026, 5, 5)],  # noqa: DTZ001
        "t0": [dt.datetime(2026, 12, 31), dt.datetime(2026, 5, 6)],  # noqa: DTZ001
        "z": [dt.datetime(2026, 2, 28, 15), dt.datetime(2026, 12, 31, 20)],  # noqa: DTZ001
        "s": ["s/t/u", ""],
    },
]
TYPED_DTYPES = {
    "a": pl.Int64,
    "x": pl.Float64,
    "t": pl.Datetime("us"),
    "t0": pl.Datetime("us"),
    "z": pl.Datetime("ms", "Asia/Tokyo"),
    "s": pl.String,
}
# The expression, the type of its parts, and how the schema lists it.
TYPED = [
    ('pl.col("a") * 2', pl.Int64, {"dtype": "Int64", "numeric": True, "temporal": None}),
    ('pl.col("x") / 2', pl.Float64, {"dtype": "Float64", "numeric": True, "temporal": None}),
    ('pl.col("x") * 0', pl.Float64, {"dtype": "Float64", "numeric": True, "temporal": None}),
    ('pl.col("t").dt.quarter()', pl.Int8, {"dtype": "Int8", "numeric": True, "temporal": None}),
    (
        'pl.col("t").dt.offset_by("1d")',
        pl.Datetime("us"),
        {"dtype": "Datetime(time_unit='us', time_zone=None)", "numeric": True, "temporal": "datetime"},
    ),
    (
        'pl.col("z").dt.offset_by("1d")',
        pl.Datetime("ms", "Asia/Tokyo"),
        {"dtype": "Datetime(time_unit='ms', time_zone='Asia/Tokyo')", "numeric": True, "temporal": "datetime"},
    ),
    ('pl.col("t").dt.date()', pl.Date, {"dtype": "Date", "numeric": True, "temporal": "date"}),
    ('pl.col("t").dt.time()', pl.Time, {"dtype": "Time", "numeric": True, "temporal": "time"}),
    (
        '(pl.col("t") - pl.col("t0"))',
        pl.Duration("us"),
        {"dtype": "Duration(time_unit='us')", "numeric": True, "temporal": "duration"},
    ),
    ('(pl.col("a") > 2)', pl.String, {"dtype": "String", "numeric": False, "temporal": None}),
    ('pl.when(pl.col("x") > 1).then(pl.lit("hot")).otherwise(pl.lit("cold"))', pl.String, {"dtype": "String", "numeric": False, "temporal": None}),
    ('pl.col("s").str.split("/").list.get(1)', pl.String, {"dtype": "String", "numeric": False, "temporal": None}),
    ('pl.when(pl.col("a") > 0).then(pl.lit(None))', pl.String, {"dtype": "String", "numeric": False, "temporal": None}),
]


def _typed_check(tmp_path: Path, expr: str, sources: dict[str, list[str]]) -> dict:
    """Check `expr` against the types of the first part of each column it reads."""
    out = tmp_path / "check"
    out.mkdir()
    schemas = {c: [paths[0], c] for c, paths in sources.items()}
    run_flag_check(FlagCheckTask(expr, schemas, []), out, lambda _: None)
    return read_manifest(out)


@pytest.mark.parametrize(("expr", "dtype", "listed"), TYPED, ids=[t[0] for t in TYPED])
def test_a_number_or_a_time_keeps_its_type_and_the_check_tells_it(
    tmp_path: Path, expr: str, dtype: pl.DataType, listed: dict
) -> None:
    """A result that is a number or temporal keeps its type (its unit and zone too), any other is a string; the parts have the values polars gives each file, its floats' NaN taken for null first (inf times 0 is NaN), and the check answers the type of the parts, as the schema lists a column of the input of that type."""
    columns = flag_expression(expr)[1]
    sources = _parts(tmp_path, {c: [f[c] for f in TYPED_FILES] for c in columns}, TYPED_DTYPES)
    parts, _ = _written(tmp_path, expr, sources)
    direct = flag_expression(expr)[0]
    for part, f in zip(parts, TYPED_FILES, strict=True):
        frame = pl.DataFrame({c: f[c] for c in columns}, schema={c: TYPED_DTYPES[c] for c in columns})
        frame = frame.with_columns(pl.col("x").fill_nan(None)) if "x" in columns else frame
        assert part.dtype == dtype
        assert_series_equal(part, frame.select(direct.cast(dtype).alias("f"))["f"])
    assert _typed_check(tmp_path, expr, sources) == {"kind": "flag-check", "ok": True, **listed}
    assert listed_type(dtype) == listed


def test_the_values_of_numbers_with_nan_null_and_inf(tmp_path: Path) -> None:
    """NaN of a float column read is null, inf stays; a NaN the expression makes stays NaN (inf times 0), as a float column read from a file."""
    found = {}
    for name, expr in (("half", 'pl.col("x") / 2'), ("zero", 'pl.col("x") * 0')):
        (tmp_path / name).mkdir()
        sources = _parts(tmp_path / name, {"x": [f["x"] for f in TYPED_FILES]}, TYPED_DTYPES)
        found[name] = _write(tmp_path / name, expr, sources)
    assert found["half"][0] == [[0.75, None, None], [math.inf, -1.0]]
    assert sorted(found["half"][1]["nonnull"].values()) == [1, 2]
    (first, (nan, minus)) = found["zero"][0]
    assert first == [0.0, None, None]
    assert math.isnan(nan)
    assert minus == 0.0


# ---- a column transformed (Issue #632) ----

# Two files: a Float64 ``t`` with null and NaN, an Int64 ``n`` with a null, a Float64 ``x``.
TRANSFORMED_FILES = [
    {"x": [0.0, 1.0, 2.0, 3.0], "t": [5.0, None, math.nan, 1.5], "n": [1, 2, None, 4]},
    {"x": [4.0, 5.0, 6.0], "t": [2.0, -1.0, math.nan], "n": [5, 6, 7]},
]
TRANSFORMED_DTYPES = {"x": pl.Float64, "t": pl.Float64, "n": pl.Int64}


@pytest.mark.parametrize(
    "expr",
    [
        'pl.col("t") * 2',
        'pl.col("n").cast(pl.String) + "x"',
        'pl.col("n") > 2',
        'pl.col("t").is_nan()',
        'pl.col("t") / pl.col("n")',
    ],
    ids=["number", "to-string", "to-bool", "nan", "of-other-columns"],
)
def test_a_column_transformed_holds_what_with_columns_of_polars_gives(tmp_path: Path, expr: str) -> None:
    """The parts of a column transformed (to another type, over NaN, of other columns) hold what ``with_columns`` of polars gives each file, NaN kept, in values and type; the check answers that type."""
    columns = flag_expression(expr)[1]
    sources = _parts(tmp_path, {c: [f[c] for f in TRANSFORMED_FILES] for c in columns}, TRANSFORMED_DTYPES)
    out = tmp_path / "out"
    out.mkdir()
    parts = [str(tmp_path / f"f{i}.parquet") for i in range(len(TRANSFORMED_FILES))]
    run_flag_expression(FlagExpressionTask(expr, "f", sources, parts, replace=True), out, lambda _: None)
    expected = [
        pl.DataFrame(f, schema=TRANSFORMED_DTYPES).with_columns(eval(expr, {"pl": pl}).alias("f"))["f"]
        for f in TRANSFORMED_FILES
    ]
    for part, direct in zip(parts, expected, strict=True):
        assert_series_equal(pl.read_parquet(part)["f"], direct)
    check = tmp_path / "check"
    check.mkdir()
    schemas = {c: [paths[0], c] for c, paths in sources.items()}
    run_flag_check(FlagCheckTask(expr, schemas, [], replace=True), check, lambda _: None)
    found = read_manifest(check)
    assert (found["ok"], found["dtype"]) == (True, str(expected[0].dtype))
