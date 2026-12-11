"""Write the rows of a plot's file to save in the order of its X (`write_in_key_order`): a range of the values of the first X column after another.

The rows are sorted by the key, the first X column (a categorical one in
the natural order of its levels, as its bands), rows of the same key by
row index; rows without a value of the key (null, NaN, an infinity) come
last, in row order. polars 2.1.0 sorts in memory, even into a streaming
sink: sorting every row held about 4 times the file. So the rows are cut
into segments, each read with one scan of the columns, filtered to its
rows and sorted alone (`_read`). Segments are runs of ranges of the key
within the bytes of a chunk of `ddviz.compute.savefile` (`_segments`):
the ranges are cut at bounds from a sample of the key (`_bounds`), and the
bytes of their rows counted (`_groups`); a range too large for a segment
is cut again at bounds of its own rows (`_refined`). The rows of one value
of the key, or of no value, too many for a segment, need no sort and are
cut by row index (`_split`). Reading the rows by their row indices instead
(`ddviz.compute.rowsread`) was 4 to 5 times slower: the rows of a chunk in
the key's order spread over every row of the input.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import polars as pl

from ddcommon.compute.temporal import temporal_kind
from ddcommon.shared.natural import natural_key
from ddviz.compute.aggregate import INDEX
from ddviz.compute.progress import ExportProgress
from ddviz.compute.rowscan import scan_source
from ddviz.compute.rowsread import ColumnReader, joined_found
from ddviz.compute.savefile import (
    VALUE_BYTES,
    chunk_budget,
    index_name,
    value_bytes,
    write_tables,
)
from ddviz.compute.scan import scan_columns
from ddviz.compute.temporal import as_number
from ddviz.shared.joined import MAP_COLUMN
from ddviz.shared.scatter import is_as_read
from ddviz.shared.tasks import PlotDataTask

# Values of the key sampled at most (`_bounds`), and bounds taken from them:
# the bytes of the rows between two bounds are counted together.
SAMPLE_ROWS = 2**16
BOUNDS = 4096
# Times a range of the key too large for a segment is cut again at most
# (`_refined`).
REFINE_DEPTH = 4
# Blocks of row indices a segment holds at least, for a value of the key
# too large for one (`_split`).
BLOCKS_PER_SEGMENT = 4
# Names of the columns of the counts (`_counts`): the bin or the block is
# added to the rows, replacing a column of the input of its name, after the
# conditions have read them; the others are the counts' own.
_BIN = "__ddviz_bin"
_ROWS = "__ddviz_rows"
_BYTES = "__ddviz_bytes"
_MOST = "__ddviz_most"
_FIRST = "__ddviz_first"
_LAST = "__ddviz_last"
_BLOCK = "__ddviz_block"


@dataclass(frozen=True)
class Names:
    """Names of the columns read beside the input's: none of the input's columns starts with `prefix`."""

    prefix: str

    @classmethod
    def apart_from(cls, columns: Iterable[str]) -> Names:
        """Return the names apart from `columns`."""
        prefix = "__ddviz_"
        while any(c.startswith(prefix) for c in columns):
            prefix += "_"
        return cls(prefix)

    def out(self, i: int) -> str:
        """Return the name of the `i`-th column of the file while it is read beside the columns of the conditions."""
        return f"{self.prefix}out_{i}"

    @property
    def key(self) -> str:
        """Return the name of a temporal key's physical value."""
        return f"{self.prefix}key"

    @property
    def map(self) -> str:
        """Return the name of the map of the join."""
        return f"{self.prefix}map"


@dataclass(frozen=True)
class Key:
    """The key of the order on the scan of a plot's rows.

    Parameters
    ----------
    value : polars.Expr
        The value rows are sorted by: the key's number (a temporal one's
        physical value), or a categorical level's place in the natural
        order.
    missing : polars.Expr
        Whether a row has no value: null, NaN or an infinity.
    dtype : polars.DataType
        The type of `value`.
    levels : int or None
        The levels of a categorical key among the rows; None for another.
    """

    value: pl.Expr
    missing: pl.Expr
    dtype: pl.DataType
    levels: int | None


@dataclass(frozen=True)
class _Edge:
    """An end of a range of the key.

    Parameters
    ----------
    value : object
        Its value; None for no end.
    closed : bool
        Whether the range holds the value.
    """

    value: object
    closed: bool


# No end.
_NONE = _Edge(None, False)


@dataclass(frozen=True)
class _Group:
    """Rows of the file counted together.

    Parameters
    ----------
    low, high : _Edge
        The ends of their range of the key.
    kind : str
        ``"range"`` for a range, ``"value"`` for one value, ``"missing"``
        for the rows of no value.
    rows : int
        The rows.
    bytes : int
        Their bytes.
    most : int
        The bytes of the largest.
    first, last : int
        Their first and last row index.
    """

    low: _Edge
    high: _Edge
    kind: str
    rows: int
    bytes: int
    most: int
    first: int
    last: int


@dataclass(frozen=True)
class _Size:
    """The bytes of a row of the file, as `ddviz.compute.savefile` counts them.

    Parameters
    ----------
    fixed : int
        The bytes of every row.
    variable : polars.Expr or None
        The bytes of a row's values of variable size besides; None
        without such values.
    """

    fixed: int
    variable: pl.Expr | None


@dataclass(frozen=True)
class _Segment:
    """Rows of the file read and sorted together.

    Parameters
    ----------
    condition : polars.Expr
        Picks its rows among those of the file.
    first, last : int
        The row indices its rows are between.
    rows : int
        Its rows.
    most : int
        The bytes of its largest row.
    by_key : bool
        Whether its rows differ in the key, sorted by it before the row
        index.
    """

    condition: pl.Expr
    first: int
    last: int
    rows: int
    most: int
    by_key: bool


def _condition_files(task: PlotDataTask, read: list[str]) -> dict[str, list[str]]:
    """Return the files of the key and of the columns `read` the conditions read."""
    spec = task.spec
    return spec.scan_files([spec.x[0], *read])


def scan_conditions(
    task: PlotDataTask, read: list[str], at: Names, shared: dict[str, str] | None = None
) -> pl.LazyFrame:
    """Return every row of the input from the column cache: the row index, the key and the columns `read` as the conditions read them, and a temporal key's physical value.

    A temporal key is sorted by its physical value (``at.key``): the
    conditions' number (milliseconds as Float64) loses the nanoseconds of a
    datetime.

    Parameters
    ----------
    task : PlotDataTask
        The spec, whose first X column is not the empty band, and the parts
        of the columns in the column cache.
    read : list of str
        The columns the conditions read.
    at : Names
        The names of the columns read beside the input's.
    shared : dict of str to str, optional
        Columns of the file in the column cache read with the same scan,
        each under the name given: their values as they are.

    Returns
    -------
    polars.LazyFrame
        The row index (`INDEX`), the columns, then those of `shared`.
    """
    shared = shared or {}
    spec = task.spec
    conditions = _condition_files(task, read)
    frame = scan_columns(
        {**conditions, **{c: task.parts[c] for c in shared}}, INDEX, numbers=False
    )
    schema = frame.collect_schema()
    numbers = [
        as_number(c, schema[c]).alias(c)
        if temporal_kind(schema[c]) is not None and not is_as_read(c)
        else pl.col(c)
        for c in conditions
    ]
    x = spec.x[0]
    if temporal_kind(schema[x]) is not None and x not in spec.categorical:
        numbers.append(pl.col(x).to_physical().alias(at.key))
    return frame.select(INDEX, *numbers, *(pl.col(c).alias(n) for c, n in shared.items()))


def _scan(task: PlotDataTask, read: list[str], joined: list[str], at: Names) -> pl.LazyFrame:
    """Return every row of the input: the row index, the key and the columns `read` as the conditions read them, a temporal key's physical value, the file's columns as `at` names them, and the map of the join.

    The file's columns in the column cache share the scan of the
    conditions' columns (`scan_conditions`), the others are read from the
    source files (`ddviz.compute.rowscan.scan_source`), beside them row for
    row.
    """
    conditions = _condition_files(task, read)
    names = {c: at.out(i) for i, c in enumerate(task.columns)}
    cached = [c for c in task.columns if c in task.parts]
    shared = [c for c in cached if conditions.get(c, task.parts[c]) == task.parts[c]]
    apart = [c for c in cached if c not in shared]
    frames = [scan_conditions(task, read, at, {c: names[c] for c in shared})]
    if apart:
        frames.append(
            scan_columns({c: task.parts[c] for c in apart}, numbers=False).select(
                pl.col(c).alias(names[c]) for c in apart
            )
        )
    others = [c for c in task.columns if c not in task.parts and c not in joined]
    if others:
        frames.append(
            scan_source(task.source, others).select(pl.col(c).alias(names[c]) for c in others)
        )
    if joined and task.source.joined.maps:
        frames.append(
            scan_columns({MAP_COLUMN: task.source.joined.maps}, numbers=False).select(
                pl.col(MAP_COLUMN).cast(pl.UInt64).alias(at.map)
            )
        )
    return frames[0] if len(frames) == 1 else pl.concat(frames, how="horizontal")


def order_key(task: PlotDataTask, rows: pl.LazyFrame, at: Names) -> Key:
    """Return the key of the rows `rows` of the file, read with the key's columns (`scan_conditions`), a categorical one's levels found among them.

    Parameters
    ----------
    task : PlotDataTask
        The spec, whose first X column is the key.
    rows : polars.LazyFrame
        The rows of the file.
    at : Names
        The names of the columns read beside the input's.

    Returns
    -------
    Key
        The key.
    """
    column = task.spec.x[0]
    if column in task.spec.categorical:
        # Levels as the bands name them (`ddviz.compute.foundlevels`).
        text = pl.col(column).cast(pl.String)
        found = rows.select(text.unique()).collect(engine="streaming").to_series()
        levels = sorted(found.drop_nulls().to_list(), key=natural_key)
        # The rank of a level: the physical value of an enum of the levels in
        # order. `replace_strict` with the ranks took 6.7GB on 100M rows of
        # texts, streaming; the enum 1.1GB. A text not among the levels, of a
        # row the conditions drop, has none.
        value = text.cast(pl.Enum(levels), strict=False).to_physical().cast(pl.UInt32)
        return Key(value, value.is_null(), pl.UInt32, len(levels))
    schema = rows.collect_schema()
    if at.key in schema:
        column = at.key
    value = pl.col(column)
    missing = value.is_null()
    dtype = schema[column]
    if dtype.is_float():
        missing = missing | ~value.is_finite()
    return Key(value, missing, dtype, None)


def _bounds(rows: pl.LazyFrame, key: Key, count: int) -> pl.Series:
    """Return values of the key, ascending, among the rows `rows` (about `count`) with a value: `BOUNDS` at most from a sample of `SAMPLE_ROWS` at most."""
    every = max(1, count // SAMPLE_ROWS)
    sample = (
        rows.filter(~key.missing)
        .select(key.value)
        .gather_every(every)
        .collect(engine="streaming")
        .to_series()
        .sort()
    )
    if not len(sample):
        return sample
    picks = np.linspace(0, len(sample) - 1, min(BOUNDS, len(sample))).round().astype(np.int64)
    return sample.gather(picks).unique(maintain_order=True)


def _bin(key: Key, bounds: pl.Series) -> pl.Expr:
    """Return the bin of a row: ``2i + 1`` for the value of bound ``i``, ``2i`` for the values between bounds ``i - 1`` and ``i``, ``2 * len(bounds) + 1`` for no value."""
    if len(bounds):
        # Bounds at or below the value.
        below = key.value.bin_intervals(bounds, labels=False).cast(pl.Int64)
        place = 2 * below - key.value.is_in(bounds.implode()).cast(pl.Int64)
    else:
        place = pl.lit(0, pl.Int64)
    return pl.when(key.missing).then(pl.lit(2 * len(bounds) + 1, pl.Int64)).otherwise(place)


def _range(key: Key, low: _Edge, high: _Edge) -> pl.Expr:
    """Return whether a row has a value of the key between the edges."""
    condition = ~key.missing
    if low.value is not None:
        bound = pl.lit(low.value, key.dtype)
        condition &= key.value >= bound if low.closed else key.value > bound
    if high.value is not None:
        bound = pl.lit(high.value, key.dtype)
        condition &= key.value <= bound if high.closed else key.value < bound
    return condition


def _counts(rows: pl.LazyFrame, keys: list[str], size: _Size) -> pl.DataFrame:
    """Return the rows, their bytes, the bytes of the largest and the first and last row index of each group of `keys` of the rows `rows`, in order."""
    variable = pl.lit(0, pl.Int64) if size.variable is None else size.variable
    found = (
        rows.group_by(keys)
        .agg(
            pl.len().alias(_ROWS),
            variable.sum().alias(_BYTES),
            variable.max().alias(_MOST),
            pl.col(INDEX).min().alias(_FIRST),
            pl.col(INDEX).max().alias(_LAST),
        )
        .sort(keys)
        .collect(engine="streaming")
    )
    return found.with_columns(
        pl.col(_BYTES) + pl.col(_ROWS).cast(pl.Int64) * size.fixed,
        pl.col(_MOST) + size.fixed,
    )


def _counted(found: dict, low: _Edge, high: _Edge, kind: str) -> _Group:
    """Return the group of a row of `_counts`."""
    return _Group(
        low, high, kind, found[_ROWS], found[_BYTES], found[_MOST], found[_FIRST], found[_LAST]
    )


def _groups(
    rows: pl.LazyFrame, key: Key, bounds: pl.Series, edges: tuple[_Edge, _Edge], size: _Size
) -> list[_Group]:
    """Return the groups of the rows `rows`, between `edges`, by the bins of `bounds` (`_bin`), in order, the rows of no value last."""
    low, high = edges
    found = _counts(rows.with_columns(_bin(key, bounds).alias(_BIN)), [_BIN], size)
    groups = []
    for g in found.iter_rows(named=True):
        i, at = divmod(g[_BIN], 2)
        if i == len(bounds) and at:
            groups.append(_counted(g, _NONE, _NONE, "missing"))
        elif at:
            value = _Edge(bounds[i], True)
            groups.append(_counted(g, value, value, "value"))
        else:
            below = _Edge(bounds[i - 1], False) if i > 0 else low
            above = _Edge(bounds[i], False) if i < len(bounds) else high
            groups.append(_counted(g, below, above, "range"))
    return groups


def _fits(group: _Group, budget: tuple[int, int]) -> bool:
    """Return whether a group is within the bytes and the rows of `budget`."""
    most_bytes, most_rows = budget
    return group.bytes <= most_bytes and group.rows <= most_rows


def _refined(
    rows: pl.LazyFrame,
    key: Key,
    groups: list[_Group],
    size: _Size,
    budget: tuple[int, int],
    depth: int,
) -> list[_Group]:
    """Return the groups, a range too large for a segment cut again at bounds from a sample of its own rows, `depth` times at most."""
    found = []
    for g in groups:
        if g.kind != "range" or _fits(g, budget) or depth == 0:
            found.append(g)
            continue
        within = rows.filter(_range(key, g.low, g.high))
        inner = _groups(within, key, _bounds(within, key, g.rows), (g.low, g.high), size)
        found += _refined(rows, key, inner, size, budget, depth - 1)
    return found


def _runs(groups: list[_Group], budget: tuple[int, int]) -> Iterator[list[_Group]]:
    """Yield the groups in runs of groups one after another within `budget`, at least one group each."""
    run: list[_Group] = []
    held = rows = 0
    most_bytes, most_rows = budget
    for g in groups:
        if run and (held + g.bytes > most_bytes or rows + g.rows > most_rows):
            yield run
            run, held, rows = [], 0, 0
        run.append(g)
        held += g.bytes
        rows += g.rows
    if run:
        yield run


def _merged(condition: pl.Expr, groups: list[_Group], by_key: bool) -> _Segment:
    """Return the segment of the rows of `groups`."""
    return _Segment(
        condition,
        min(g.first for g in groups),
        max(g.last for g in groups),
        sum(g.rows for g in groups),
        max(g.most for g in groups),
        by_key,
    )


def _split(
    rows: pl.LazyFrame, key: Key, group: _Group, size: _Size, budget: tuple[int, int]
) -> list[_Segment]:
    """Return the segments of a group of one value of the key, or of no value: runs of blocks of row indices, in row order.

    A block holds 1 / `BLOCKS_PER_SEGMENT` of a segment's bytes at most,
    counted for the group's largest row.
    """
    most_bytes, most_rows = budget
    block = max(1, min(most_rows, most_bytes // max(1, group.most)) // BLOCKS_PER_SEGMENT)
    value = key.missing if group.kind == "missing" else _range(key, group.low, group.high)
    blocks = _counts(
        rows.filter(value).with_columns((pl.col(INDEX) // block).alias(_BLOCK)), [_BLOCK], size
    )
    found = [_counted(b, group.low, group.high, group.kind) for b in blocks.iter_rows(named=True)]
    return [
        _merged(value & pl.col(INDEX).is_between(run[0].first, run[-1].last), run, False)
        for run in _runs(found, budget)
    ]


def _apart(group: _Group, budget: tuple[int, int]) -> _Group | None:
    """Return a group read apart from the ones beside it, the rows of no value or a value too large for a segment; None for one read with them."""
    if group.kind == "missing" or (group.kind == "value" and not _fits(group, budget)):
        return group
    return None


def _segments(
    rows: pl.LazyFrame, key: Key, size: _Size, budget: tuple[int, int], total: int
) -> list[_Segment]:
    """Return the segments of the rows `rows` of the file, in the file's order.

    Runs of ranges and values of the key within `budget` make a segment;
    a value, or the rows of no value, too large for one, are cut by row
    index (`_split`). The rows of no value are never read with others:
    they are in row order.
    """
    if key.levels is not None:
        bounds = pl.Series(range(key.levels), dtype=pl.UInt32)
    else:
        bounds = _bounds(rows, key, total)
    groups = _groups(rows, key, bounds, (_NONE, _NONE), size)
    groups = _refined(rows, key, groups, size, budget, REFINE_DEPTH)
    segments: list[_Segment] = []
    for apart, run in itertools.groupby(groups, key=lambda g: _apart(g, budget)):
        if apart is None:
            for part in _runs(list(run), budget):
                one = len(part) == 1 and part[0].kind == "value"
                segments.append(_merged(_range(key, part[0].low, part[-1].high), part, not one))
        elif _fits(apart, budget):
            segments.append(_merged(key.missing, [apart], False))
        else:
            segments += _split(rows, key, apart, size, budget)
    return segments


def _read(
    frame: pl.LazyFrame, conditions: list[pl.Expr], key: Key, segment: _Segment
) -> pl.DataFrame:
    """Return the rows of a segment, in the file's order: by the key, then by row index.

    The in-memory engine reads them in row order, as `ddviz.compute.rowsread`
    reads a chunk's values; a stable sort by the key alone then keeps the
    rows of a value in row order. On 100M rows, a segment of 10M rows of
    3 columns peaked at about 2.7GB of commit so, against 4.4GB sorted by
    the key and the row index in the query (6.5GB with the streaming
    engine), in less time.
    """
    found = (
        frame.slice(segment.first, segment.last - segment.first + 1)
        .filter(*conditions, segment.condition)
        .collect()
    )
    return found.sort(key.value, maintain_order=True) if segment.by_key else found


def _sizes(
    task: PlotDataTask,
    frame: pl.LazyFrame,
    rows: pl.LazyFrame,
    joined: list[str],
    total: int,
    at: Names,
) -> tuple[_Size, int | None]:
    """Return the bytes of a row of the file but those of the values of variable size of the columns a join added, and the mean of those.

    The values a join added are read through the join (`ColumnReader`), so
    only for a sample of the rows: their mean, None without such values.
    """
    schema = frame.collect_schema()
    fixed = VALUE_BYTES * (len(task.columns) + 1)
    names = [at.out(i) for i, c in enumerate(task.columns) if c not in joined]
    sizes = [s for n in names if (s := value_bytes(pl.col(n), schema[n])) is not None]
    variable = pl.sum_horizontal(sizes).cast(pl.Int64) if sizes else None
    if not joined:
        return _Size(fixed, variable), None
    every = max(1, total // SAMPLE_ROWS)
    sample = rows.select(INDEX).gather_every(every).collect(engine="streaming")
    found = ColumnReader(task.source, {}, joined).read(sample[INDEX], measure=True)
    bytes_of = pl.concat(found, how="horizontal")
    if bytes_of.width == 0:
        return _Size(fixed, variable), None
    return _Size(fixed, variable), round(bytes_of.sum_horizontal().mean() or 0)


def _pieces(
    task: PlotDataTask,
    found: pl.DataFrame,
    joined: list[str],
    size: _Size,
    budget: tuple[int, int],
    at: Names,
) -> Iterator[pl.DataFrame]:
    """Yield the tables of the rows of a segment read, cut within `budget` by the bytes of each row, those of the values of variable size a join added counted for the row.

    A segment is planned for the mean of the values a join added
    (`_sizes`): long ones gathered at a few values of the key could take
    many times the budget in one table.
    """
    if not len(found):
        yield _table(task, found, joined, at)
        return
    rows = pl.col(at.map) if at.map in found.columns else pl.col(INDEX).cast(pl.UInt64)
    measured = joined_found(
        task.source, joined, found.select(INDEX, rows.alias(MAP_COLUMN)), measure=True
    ).drop(INDEX)
    each = pl.Series([size.fixed] * len(found), dtype=pl.Int64)
    if size.variable is not None:
        each = each + found.select(size.variable).to_series()
    if measured.width:
        each = each + measured.sum_horizontal().fill_null(0).cast(pl.Int64)
    ends = each.cum_sum().to_numpy()
    most_bytes, most_rows = budget
    start = 0
    while start < len(found):
        held = ends[start - 1] if start else 0
        end = int(np.searchsorted(ends, held + most_bytes, side="right"))
        end = min(max(end, start + 1), start + most_rows)
        yield _table(task, found.slice(start, end - start), joined, at)
        start = end


def _table(task: PlotDataTask, found: pl.DataFrame, joined: list[str], at: Names) -> pl.DataFrame:
    """Return the table of rows read of a segment: the row index, then the file's columns, those a join added read through it."""
    name = index_name(task.columns)
    names = {at.out(i): c for i, c in enumerate(task.columns) if c not in joined}
    # Columns picked by name keep their chunks, as `write_rows` writes them.
    table = found[[INDEX, *names]].rename({INDEX: name, **names})
    if joined:
        rows = pl.col(at.map) if at.map in found.columns else pl.col(INDEX).cast(pl.UInt64)
        values = joined_found(task.source, joined, found.select(INDEX, rows.alias(MAP_COLUMN)))
        table = pl.concat([table, values.drop(INDEX)], how="horizontal")
    return table[[name, *task.columns]]


def write_in_key_order(
    task: PlotDataTask,
    conditions: list[pl.Expr],
    read: list[str],
    path: Path,
    progress: ExportProgress,
) -> None:
    """Write the rows of a plot's file to save sorted by the first X column, then by row index, the rows without a value last.

    Parameters
    ----------
    task : PlotDataTask
        The spec, whose first X column is not the empty band, the columns
        and where to read them from.
    conditions : list of polars.Expr
        The conditions of the rows of the file, on the columns `read` of
        the column cache (temporal ones as numbers) and the row index.
    read : list of str
        The columns the conditions read.
    path : pathlib.Path
        The file to write.
    progress : ExportProgress
        Told when the ranges are found (``ranges``), then of the rows
        written (``write``).
    """
    added = task.source.joined.columns if task.source.joined is not None else {}
    joined = [c for c in task.columns if c not in task.parts and c in added]
    at = Names.apart_from([task.spec.x[0], *read, *task.columns])
    frame = _scan(task, read, joined, at)
    total = frame.select(pl.len()).collect().item()
    rows = frame.filter(*conditions) if conditions else frame
    progress.ranges()
    key = order_key(task, rows, at)
    size, joined_mean = _sizes(task, frame, rows, joined, total, at)
    # A CSV's chunk for either format: half of it for Parquet, as its
    # sink holds two chunks, read every row twice as often and took 2.3 to
    # 2.6 times the rows in row order on 100M rows (1.7 to 1.9 times with
    # a CSV's chunk, its peak 1.7 to 2.3GB above).
    budget = chunk_budget("csv")
    planned = size if joined_mean is None else replace(size, fixed=size.fixed + joined_mean)
    segments = _segments(rows, key, planned, budget, total) or [
        _Segment(pl.lit(False), 0, -1, 0, 0, False)
    ]
    written = sum(s.rows for s in segments)
    progress.counted(written)

    def tables() -> Iterator[pl.DataFrame]:
        """Yield the tables of each segment."""
        for segment in segments:
            found = _read(frame, conditions, key, segment)
            if joined_mean is None:
                yield _table(task, found, joined, at)
            else:
                yield from _pieces(task, found, joined, size, budget, at)

    # The largest row is unknown with values of variable size a join added:
    # a row group for each table, within the budget (`_pieces`).
    most = max(s.most for s in segments) if joined_mean is None else None
    write_tables(tables(), len(segments), written, most, path, task.file_format, progress.write)
