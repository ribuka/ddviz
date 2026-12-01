"""Write a part of the column cache under a temporary name, then rename it to its final name.

A part is written as the file name with `ddviz.shared.cache.PARTIAL` appended
and renamed with `os.replace` once complete, so only a renamed file is a
finished part. A part left half written by a crash keeps its temporary name,
and `ddviz.shared.cache` deletes it at the next Load. The conversion, the flags,
the flags by expression, and the join write their parts here.
"""

from __future__ import annotations

import os
from pathlib import Path

import polars as pl

from ddviz.shared.cache import PARTIAL


def _partial(file: str) -> Path:
    """Return the temporary name of the part `file`, with its directory created."""
    partial = Path(file + PARTIAL)
    partial.parent.mkdir(parents=True, exist_ok=True)
    return partial


def sink_part(frame: pl.LazyFrame, file: str, *, engine: str = "auto") -> None:
    """Sink a part under a temporary name, then rename it to `file`.

    Parameters
    ----------
    frame : polars.LazyFrame
        The columns of the part.
    file : str
        The final name of the part. Its directory is created if missing.
    engine : str, default "auto"
        The engine `polars.LazyFrame.sink_parquet` runs on.
    """
    partial = _partial(file)
    frame.sink_parquet(partial, engine=engine)
    os.replace(partial, file)


def write_part(frame: pl.DataFrame, file: str) -> None:
    """Write a part under a temporary name, then rename it to `file`.

    Parameters
    ----------
    frame : polars.DataFrame
        The columns of the part.
    file : str
        The final name of the part. Its directory is created if missing.
    """
    partial = _partial(file)
    frame.write_parquet(partial)
    os.replace(partial, file)
