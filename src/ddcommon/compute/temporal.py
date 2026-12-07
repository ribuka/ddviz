"""The temporal types of polars: which kind a type is.

The kinds are named as ddviz's ``ddviz.shared.temporal.KINDS``; ddviz holds
a temporal column as numbers (``ddviz.compute.temporal``).
"""

from __future__ import annotations

import polars as pl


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
