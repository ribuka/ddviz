"""The reader of `awesome_datatable_large` without the copy of the table it makes for sorted reads.

From v0.2.1 the reader makes, in a background thread, a copy of the whole
table with small row groups, which its sorted reads read from (about the
size of the input: 28 GiB on 100 million rows by 60 columns; docs/spec.md,
"大規模用の部品の並べ替えた順の写し"). Whether ddviz and the Viewer make it
is not decided yet (#587), so both read as with v0.2.0: sorted reads read
the table itself. The reader stops the copy when ``close`` is called, and
then never starts it again.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence

import polars as pl
from awesome_datatable_large.reader import LargeTableReader


def reader_without_copy(
    source: pl.LazyFrame | Sequence[str | os.PathLike[str]],
    *,
    cache_dir: str | os.PathLike[str],
    cache_key: str | None = None,
    compile_expression: Callable[[str], pl.Expr] | None = None,
) -> LargeTableReader:
    """Return a reader whose sorted reads read the table itself, never a copy of it.

    Parameters
    ----------
    source : polars.LazyFrame or Sequence[str | os.PathLike[str]]
        The table, as `LargeTableReader` takes it.
    cache_dir : str or os.PathLike[str]
        The folder of the caches of sorts and filters.
    cache_key : str or None
        The key of the data of a lazy frame; None with a list of files.
    compile_expression : callable or None
        Turns the text of a view's expression filter into a polars
        expression, as `LargeTableReader` takes it; None rejects every
        expression filter.

    Returns
    -------
    awesome_datatable_large.reader.LargeTableReader
        The reader, whose copy was stopped (``close``) before it was
        written: a sorted read then reads the table itself.
    """
    reader = LargeTableReader(source, cache_dir=cache_dir, cache_key=cache_key, compile_expression=compile_expression)
    # `prebuild_copy=False` would make the copy in the first sorted read;
    # after `close`, no read makes it (the component's README, "close").
    reader.close()
    return reader
