"""The file of the statistics of a plot's box plots and bar charts: a row for each box or bar, its levels and its statistics.

A row is a group of the box plots and bar charts (a facet cell, an x level
and a series) of a pair of axis columns that draws either, in the order of
the y columns, of the x columns, then of the groups, as the figure lays
them out. Its key columns are the levels of the group, under the columns
of their roles: the facet row, the facet column (or wrap), the x column,
the color (but a gradient) and the symbol, then ``y_column``, the y
column. A column on two roles is one key column; a role without a column,
and the one band as X, has none. Its statistics are those of the box
(`BOX_COLUMNS`) and of the bar (`bar_columns`); a column a box and a bar
both have (``n``, and the bar's ``mean`` or ``median``) is the box's, the
same value. A statistic whose name a key column has takes ``_2``,
``_3``, ... (`ddviz.compute.savefile.numbered`).

The levels are the values of their columns, of their type, read from the
data: the plot holds them as text. Those of a numeric column cut into
intervals stay the intervals' text; the missing level is null. The
statistics of a y column of dates, times or durations are of that type
when every y column of the file is of the same kind (`as_temporal`);
otherwise numbers, as the plot holds them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from ddviz.compute.aggregate import Statistics, statistics
from ddviz.compute.progress import Emit, ExportProgress
from ddviz.compute.savefile import numbered, write_tables
from ddviz.compute.scan import scan_columns
from ddviz.compute.temporal import as_number, from_number, temporal_kind
from ddviz.shared.manifest import write_manifest
from ddviz.shared.missing import MISSING
from ddviz.shared.scatter import BOX_STATS, ONE_BAND, Bars, Boxes, ScatterSpec
from ddviz.shared.tasks import StatisticsTask

# The key column of the y column, after those of the levels.
Y_COLUMN = "y_column"
# The columns of a box, in the order of the file, and its value of each
# (`ddviz.shared.scatter.BOX_STATS`).
BOX_COLUMNS = {
    "n": "n",
    "outliers": "outliers",
    "min": "min",
    "whisker_low": "low",
    "q1": "q1",
    "median": "median",
    "q3": "q3",
    "whisker_high": "high",
    "max": "max",
    "mean": "mean",
}
# The statistics counted, integers whatever the y column.
COUNTS = frozenset({"n", "outliers", "count"})


def bar_columns(bars: Bars) -> list[str]:
    """Return the columns of a bar chart: ``n``, its statistic, and the ends of its error bar when it has them (``<error>_low``, ``<error>_high``)."""
    ends = [] if bars.error == "none" else [f"{bars.error}_low", f"{bars.error}_high"]
    return ["n", bars.stat, *ends]


def _bar_values(bars: Bars, values: list) -> dict:
    """Return the values of a bar (``[n, value, low, high]``) by the columns of `bar_columns`."""
    n, value, low, high = values
    found = {"n": n, bars.stat: n if bars.stat == "count" else value}
    if bars.error != "none":
        found[f"{bars.error}_low"], found[f"{bars.error}_high"] = low, high
    return found


@dataclass(frozen=True)
class _Pair:
    """A pair of axis columns that draws box plots, bar charts or both."""

    x: str
    y: str
    boxes: Boxes | None
    bars: Bars | None

    def groups(self) -> Iterator[tuple[tuple[int, int, int, int], dict]]:
        """Yield each group of the pair, ``(row, col, level, series)``, in order, with its statistics by column."""
        found: dict[tuple[int, int, int, int], dict] = {}
        if self.bars is not None:
            for row, col, level, series, *values in self.bars.values:
                found[int(row), int(col), int(level), int(series)] = _bar_values(
                    self.bars, values
                )
        if self.boxes is not None:
            for row, col, level, series, *box in self.boxes.stats:
                key = int(row), int(col), int(level), int(series)
                # The box's values first: those it shares with the bar are
                # the same.
                values = {c: box[BOX_STATS.index(k)] for c, k in BOX_COLUMNS.items()}
                found[key] = {**found.get(key, {}), **values}
        yield from sorted(found.items())


def _pairs(spec: ScatterSpec, stats: Statistics) -> list[_Pair]:
    """Return the pairs that draw box plots or bar charts, in the order of the y columns, then of the x columns."""
    boxes_of = {(b.x, b.y): b for b in stats.boxes}
    bars_of = {(b.x, b.y): b for b in stats.bars}
    return [
        _Pair(x, y, boxes_of.get((x, y)), bars_of.get((x, y)))
        for y in spec.y
        for x in spec.x
        if (x, y) in boxes_of or (x, y) in bars_of
    ]


@dataclass(frozen=True)
class _Level:
    """Where a key column's value of a group comes from: a role's drawn levels as text, and how a level's text becomes a value."""

    column: str
    levels: list
    # How the text of a level is its value: "text" for a value of its
    # column (`_values`), "number" for a level of a value of its own of a
    # numeric column cut into intervals (its break, `_numbers`), "interval"
    # for an interval, whose text stays.
    kind: str
    # The break of each level, for "number".
    breaks: dict[str, float]


def _role_level(spec: ScatterSpec, stats: Statistics, role: str) -> _Level | None:
    """Return where a role's key column comes from, None without one: no column, or the color of a gradient."""
    column = getattr(spec, role)
    if column is None or (role == "color" and spec.gradient):
        return None
    levels = stats.levels[role]
    if role not in spec.binned:
        return _Level(column, levels, "text", {})
    cuts = stats.cuts[role]
    if not cuts["values"]:
        return _Level(column, levels, "interval", {})
    every = stats.all_levels[role]
    breaks = {v: cuts["breaks"][every.index(v)] for v in levels if v != MISSING}
    return _Level(column, levels, "number", breaks)


class _Keys:
    """The key columns of the file: the levels of each group, as values of their columns."""

    def __init__(self, spec: ScatterSpec, stats: Statistics, pairs: list[_Pair]) -> None:
        self._row = _role_level(spec, stats, "row")
        self._col = _role_level(spec, stats, "col")
        self._color = _role_level(spec, stats, "color")
        self._symbol = _role_level(spec, stats, "symbol")
        self._n_symbols = len(stats.levels["symbol"])
        self._x = {
            p.x: _Level(p.x, stats.axis_levels[p.x], "text", {})
            for p in pairs
            if p.x != ONE_BAND
        }
        every = [self._row, self._col, *self._x.values(), self._color, self._symbol]
        self.sources = [s for s in every if s is not None]
        self.columns = list(dict.fromkeys(s.column for s in self.sources))

    def of(self, x: str, group: tuple[int, int, int, int]) -> list[tuple[_Level, int]]:
        """Return the sources of the key columns of a group of a pair of the x column `x`, each with the index of its level."""
        row, col, level, series = group
        found = [
            (self._row, row),
            (self._col, col),
            (self._x.get(x), level),
            (self._color, series // self._n_symbols),
            (self._symbol, series % self._n_symbols),
        ]
        return [(s, i) for s, i in found if s is not None]


def _values(spec: ScatterSpec, column: str, texts: set[str], numbers: set[float]) -> tuple[dict, dict, pl.DataType]:
    """Return the values of a column whose text is one of `texts`, and those whose number is one of `numbers`, by their text and number, and the column's type.

    The text and the number of a value are those the plot reads: a
    temporal value is a number (`ddviz.compute.temporal.as_number`).
    """
    frame = scan_columns(spec.scan_files([column]), numbers=False)
    dtype = frame.collect_schema()[column]
    number = as_number(column, dtype) if temporal_kind(dtype) is not None else pl.col(column)
    found = {}
    for key, wanted in (("text", texts), ("number", numbers)):
        if not wanted:
            found[key] = {}
            continue
        label = number.cast(pl.String) if key == "text" else number.cast(pl.Float64)
        values = (
            frame.select(label.alias("key"), pl.col(column).alias("value"))
            .filter(pl.col("key").is_in(list(wanted)))
            .group_by("key")
            .agg(pl.col("value").first())
            .collect(engine="streaming")
        )
        found[key] = dict(zip(values["key"].to_list(), values["value"].to_list(), strict=True))
    return found["text"], found["number"], dtype


def _column_values(
    spec: ScatterSpec, column: str, sources: list[_Level]
) -> tuple[Callable[[_Level, object], object], pl.DataType]:
    """Return how a level of a source of a key column becomes the column's value, and the column's type."""
    mine = [s for s in sources if s.column == column]
    if any(s.kind == "interval" for s in mine):
        # A column also cut into intervals: every level's text, as the plot
        # shows it.
        return lambda _source, level: str(level), pl.String()
    texts = {str(v) for s in mine if s.kind == "text" for v in s.levels if v != MISSING}
    numbers = {
        s.breaks[v] for s in mine if s.kind == "number" for v in s.levels if v != MISSING
    }
    by_text, by_number, dtype = _values(spec, column, texts, numbers)

    def value(source: _Level, level: object) -> object:
        if source.kind == "number":
            return by_number.get(source.breaks[level])
        return by_text.get(str(level))

    return value, dtype


def _key_columns(
    spec: ScatterSpec, keys: _Keys, rows: list[list[tuple[_Level, int]]]
) -> dict[str, pl.Series]:
    """Return the key columns of the rows, from the sources of each row's levels: null for a missing level, and for a column none of a row's roles has."""
    columns = {}
    for column in keys.columns:
        value, dtype = _column_values(spec, column, keys.sources)
        values = []
        for sources in rows:
            # The first role of the column gives the level; another role of
            # it has the same.
            found = next(((s, s.levels[i]) for s, i in sources if s.column == column), None)
            values.append(None if found is None or found[1] == MISSING else value(*found))
        columns[column] = pl.Series(column, values, dtype=dtype)
    return columns


def _y_type(spec: ScatterSpec, pairs: list[_Pair]) -> pl.DataType | None:
    """Return the temporal type the statistics take (`ddviz.compute.temporal.from_number`): that of the first y column when every y column of `pairs` is of its kind; None for numbers."""
    dtypes = [
        scan_columns(spec.scan_files([y]), numbers=False).collect_schema()[y]
        for y in dict.fromkeys(p.y for p in pairs)
    ]
    kinds = {temporal_kind(d) for d in dtypes}
    if len(kinds) != 1 or None in kinds:
        return None
    return dtypes[0]


def statistics_table(spec: ScatterSpec, stats: Statistics) -> pl.DataFrame:
    """Return the table of the statistics of the box plots and bar charts of a plot: a row for each group of a pair that draws either.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    stats : Statistics
        Its box plots and bar charts (`ddviz.compute.aggregate.statistics`).

    Returns
    -------
    polars.DataFrame
        The key columns, then ``y_column`` and the statistics.
    """
    pairs = _pairs(spec, stats)
    keys = _Keys(spec, stats, pairs)
    names = list(
        dict.fromkeys(
            [
                *(BOX_COLUMNS if any(p.boxes is not None for p in pairs) else []),
                *next((bar_columns(p.bars) for p in pairs if p.bars is not None), []),
            ]
        )
    )
    sources: list[list[tuple[_Level, int]]] = []
    ys: list[str] = []
    values: dict[str, list] = {n: [] for n in names}
    for pair in pairs:
        for group, found in pair.groups():
            sources.append(keys.of(pair.x, group))
            ys.append(pair.y)
            for n in names:
                values[n].append(found.get(n))
    temporal = _y_type(spec, pairs) if pairs else None
    stat_columns = []
    for n in names:
        if n in COUNTS:
            counts = [None if v is None else int(v) for v in values[n]]
            stat_columns.append(pl.Series(n, counts, dtype=pl.Int64))
            continue
        column = pl.Series(n, values[n], dtype=pl.Float64)
        if temporal is not None:
            column = pl.select(from_number(pl.lit(column), temporal)).to_series().alias(n)
        stat_columns.append(column)
    key_columns = _key_columns(spec, keys, sources)
    taken = set(key_columns)
    stat_frame = pl.DataFrame([pl.Series(Y_COLUMN, ys, dtype=pl.String), *stat_columns])
    renamed = {c: numbered(c, taken) for c in stat_frame.columns}
    return pl.DataFrame([*key_columns.values(), *stat_frame.rename(renamed)])


def run_statistics(task: StatisticsTask, out: Path, emit: Emit) -> None:
    """Write the table of the statistics of a plot's box plots and bar charts (`statistics_table`) as a CSV or Parquet file.

    The statistics are those of the task's spec: the overview's with the
    page's local filter. One that carries the overview's result
    (`ddviz.shared.scatter.ScatterSpec.carried`) takes its boxes and bars
    as they are; another filter's are found again, as a new overview
    would find them. Progress messages say ``rows``, then ``write``
    (`ddviz.compute.progress.ExportProgress`).

    Parameters
    ----------
    task : StatisticsTask
        The spec, the format and the page's token.
    out : pathlib.Path
        Directory to write the file into; the manifest names it.
    emit : callable
        Receives progress messages.
    """
    progress = ExportProgress(emit, task.export)
    progress.rows()
    table = statistics_table(task.spec, statistics(task.spec))
    progress.counted(table.height)
    file = f"data.{task.file_format}"
    write_tables([table], 1, table.height, None, out / file, task.file_format, progress.write)
    write_manifest(out, {"kind": "plot_data", "file": file})
