"""The kinds of the temporal types of polars (`ddcommon.compute.temporal`)."""

from __future__ import annotations

import polars as pl
import pytest

from ddcommon.compute.temporal import temporal_kind


@pytest.mark.parametrize(
    ("dtype", "kind"),
    [
        (pl.Datetime("ns"), "datetime"),
        (pl.Datetime("us", "Asia/Tokyo"), "datetime"),
        (pl.Date, "date"),
        (pl.Time, "time"),
        (pl.Duration("ms"), "duration"),
        (pl.Float64, None),
        (pl.String, None),
    ],
)
def test_temporal_kind(dtype: pl.DataType, kind: str | None) -> None:
    """Datetime, Date, Time and Duration have a kind; other types none."""
    assert temporal_kind(dtype) == kind
