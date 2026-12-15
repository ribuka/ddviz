"""Columns of dates, times and durations as numbers, so that they are binned, cut and filtered as numeric columns are.

A ``Datetime`` or ``Date`` column becomes the milliseconds since the epoch,
a ``Time`` column the milliseconds since midnight, and a ``Duration`` column
its seconds, all as Float64. A ``Datetime`` with a time zone is taken at its
wall-clock time in that zone: plotly's date axis has no time zone. The kinds
are named as `ddviz.shared.temporal.KINDS`; a temporal column is listed as
numeric (`listed_type`).
"""

from __future__ import annotations

import polars as pl

from ddviz.shared.scatter import is_as_read

# Units of a time unit per millisecond.
_PER_MS = {"ns": 1_000_000, "us": 1_000, "ms": 1}
_MS_PER_DAY = 86_400_000


def temporal_kind(dtype: pl.DataType) -> str | None:
    """Return the kind of a temporal type, or None for another type.

    Parameters
    ----------
    dtype : polars.DataType
        The type.

    Returns
    -------
    str or None
        ``"datetime"``, ``"date"``, ``"time"`` or ``"duration"``.
    """
    if isinstance(dtype, pl.Datetime):
        return "datetime"
    if isinstance(dtype, pl.Duration):
        return "duration"
    if dtype == pl.Date:
        return "date"
    if dtype == pl.Time:
        return "time"
    return None


def listed_type(dtype: pl.DataType) -> dict:
    """Return how the schema lists a column of type `dtype` (``/api/columns``).

    Parameters
    ----------
    dtype : polars.DataType
        The type.

    Returns
    -------
    dict
        ``{"dtype", "numeric", "temporal"}``: its text, whether it is a
        number or temporal, and its temporal kind (`temporal_kind`) or None.
    """
    kind = temporal_kind(dtype)
    return {"dtype": str(dtype), "numeric": dtype.is_numeric() or kind is not None, "temporal": kind}


def as_number(column: str, dtype: pl.DataType) -> pl.Expr:
    """Return a temporal column as Float64 numbers.

    Parameters
    ----------
    column : str
        The column.
    dtype : polars.DataType
        Its type, temporal (`temporal_kind`).

    Returns
    -------
    polars.Expr
        Milliseconds for a datetime, date or time; seconds for a duration.
        The value is computed in the column's own unit, so that no date
        overflows a finer one.
    """
    value = pl.col(column)
    kind = temporal_kind(dtype)
    if kind == "datetime":
        if dtype.time_zone is not None:
            value = value.dt.replace_time_zone(None)
        unit = dtype.time_unit
        return value.dt.epoch(unit).cast(pl.Float64) / _PER_MS[unit]
    if kind == "date":
        return value.cast(pl.Int64).cast(pl.Float64) * _MS_PER_DAY
    if kind == "time":
        # A time is held as nanoseconds since midnight.
        return value.cast(pl.Int64).cast(pl.Float64) / _PER_MS["ns"]
    if kind == "duration":
        unit = dtype.time_unit
        return value.cast(pl.Int64).cast(pl.Float64) / (_PER_MS[unit] * 1_000)
    raise ValueError(f"not a temporal type: {dtype}")


def with_numbers(frame: pl.LazyFrame) -> pl.LazyFrame:
    """Return a frame with its temporal columns as numbers (`as_number`), named as before.

    The columns an expression filter reads (`ddviz.shared.scatter.as_read`)
    keep their values: the expression compares dates and times.

    Parameters
    ----------
    frame : polars.LazyFrame
        The frame.

    Returns
    -------
    polars.LazyFrame
        The frame itself when it has no temporal column.
    """
    numbers = [
        as_number(name, dtype).alias(name)
        for name, dtype in frame.collect_schema().items()
        if temporal_kind(dtype) is not None and not is_as_read(name)
    ]
    return frame.with_columns(numbers) if numbers else frame


def from_number(value: pl.Expr, dtype: pl.DataType) -> pl.Expr:
    """Return numbers of a temporal column (`as_number`) as values of its kind: the inverse of `as_number`.

    Parameters
    ----------
    value : polars.Expr
        The numbers, Float64: milliseconds for a datetime, date or time,
        seconds for a duration.
    dtype : polars.DataType
        The column's type, temporal (`temporal_kind`).

    Returns
    -------
    polars.Expr
        A datetime of the column's unit and time zone (its wall-clock
        time), a datetime of milliseconds for a date (a statistic of dates,
        such as a median between two, need not be a whole day), a time, or
        a duration of the column's unit; rounded to the unit.
    """
    kind = temporal_kind(dtype)
    if kind == "datetime":
        unit = dtype.time_unit
        moment = (value * _PER_MS[unit]).round().cast(pl.Int64).cast(pl.Datetime(unit))
        if dtype.time_zone is None:
            return moment
        return moment.dt.replace_time_zone(
            dtype.time_zone, ambiguous="earliest", non_existent="null"
        )
    if kind == "date":
        return value.round().cast(pl.Int64).cast(pl.Datetime("ms"))
    if kind == "time":
        return (value * _PER_MS["ns"]).round().cast(pl.Int64).cast(pl.Time)
    if kind == "duration":
        unit = dtype.time_unit
        return (value * (_PER_MS[unit] * 1_000)).round().cast(pl.Int64).cast(pl.Duration(unit))
    raise ValueError(f"not a temporal type: {dtype}")
