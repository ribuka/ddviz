"""The tasks the UI server hands to workers, one type per kind.

A task goes to the worker as JSON (`task_to_dict`): its fields and its
``"kind"``; the worker pool adds ``"out"``, the directory to write into.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import ClassVar

from ddviz.shared.scatter import LocalFilter, ScatterSpec, filter_from_dict


@dataclass(frozen=True)
class SourceFiles:
    """The source files of an input, for reading columns not in the column cache.

    Parameters
    ----------
    paths : list of str
        The Parquet files in reading order.
    rows : list of int
        The rows of each.
    schema : str
        Empty Parquet file with the input's type of every column.
    dtypes : dict of str to str
        The input's type of each column to read, as text.
    generated : dict of str to str
        The kind of each added column to read (`ddviz.shared.generated`).
    joined : JoinedFiles or None
        Where to read the columns a join added (`ddviz.shared.joined`),
        which are in none of `dtypes` and `generated`; None without such
        columns.
    """

    paths: list[str]
    rows: list[int]
    schema: str
    dtypes: dict[str, str]
    generated: dict[str, str]
    joined: JoinedFiles | None = None

    @classmethod
    def from_dict(cls, data: dict) -> SourceFiles:
        """Return the files from their JSON (`dataclasses.asdict`)."""
        joined = data.get("joined")
        if joined is not None:
            joined = JoinedFiles(**{**joined, "source": cls.from_dict(joined["source"])})
        return cls(**{**data, "joined": joined})


@dataclass(frozen=True)
class JoinedFiles:
    """Where to read columns a join added to an input, not converted yet (`ddviz.compute.joinread`).

    Parameters
    ----------
    columns : dict of str to str or None
        Per column to read, the column of the joined table it holds; None
        for ``_joined``.
    maps : list of str
        For a join by keys, the parts of the map, one per file of the
        input: each row's row of the joined table, or null
        (`ddviz.shared.joined.MAP_COLUMN`); empty for a join by rows, where
        a row of the input is the same row of the joined table.
    parts : dict of str to list of str
        The parts of columns of the joined table in its column cache.
    source : SourceFiles
        The joined table's files, for its other columns.
    """

    columns: dict[str, str | None]
    maps: list[str]
    parts: dict[str, list[str]]
    source: SourceFiles


@dataclass(frozen=True)
class SchemaTask:
    """Read the columns of Parquet files read one after another as one table.

    Parameters
    ----------
    paths : list of str
        The Parquet files in reading order.
    """

    KIND: ClassVar[str] = "schema"
    paths: list[str]


@dataclass(frozen=True)
class NonnullTask:
    """Count the non-null values of each column (`ddviz.compute.nonnull`).

    Parameters
    ----------
    paths : list of str
        The Parquet files read as one table.
    names : list of str
        Their columns, in schema order.
    generated : list of str
        The added columns among them (`ddviz.shared.generated`).
    """

    KIND: ClassVar[str] = "nonnull"
    paths: list[str]
    names: list[str]
    generated: list[str]


@dataclass(frozen=True)
class ConvertTask:
    """Convert columns of Parquet files into parts of the column cache (`ddviz.compute.convert`).

    Parameters
    ----------
    schema : str
        Empty Parquet file with the type of every column of the input
        (`ddviz.compute.tasks.columns.run_schema`).
    dtypes : dict of str to str
        The input's type of each column to convert, as text.
    sources : list of str
        Source files with parts to write.
    parts : list of dict of str to str
        Per source file, the part to write for each column.
    generated : dict of str to str
        The kind of each added column to convert (`ddviz.shared.generated`):
        its parts hold a value made from the source file, not read from it.
    """

    KIND: ClassVar[str] = "convert"
    schema: str
    dtypes: dict[str, str]
    sources: list[str]
    parts: list[dict[str, str]]
    generated: dict[str, str]


@dataclass(frozen=True)
class JoinTask:
    """Find each row's row of the joined table by keys, and write the map and ``_joined`` (`ddviz.compute.join`).

    Parameters
    ----------
    keys : list of dict of str to str
        The pairs of keys, ``{"left", "right"}``: a column of the input and
        one of the joined table.
    left : dict of str to list of str
        The parts of the input's keys in its column cache.
    right : dict of str to list of str
        The parts of the joined table's keys in its column cache.
    rows : list of int
        The rows of each file of the input.
    right_rows : int
        The rows of the joined table.
    maps : list of str
        Per file of the input, the part of the map to write
        (`ddviz.shared.joined.MAP_COLUMN`).
    indicator : str
        The name of ``_joined`` in the input (`ddviz.shared.names.joined_names`).
    indicators : list of str
        Per file of the input, the part of ``_joined`` to write.
    """

    KIND: ClassVar[str] = "join"
    keys: list[dict[str, str]]
    left: dict[str, list[str]]
    right: dict[str, list[str]]
    rows: list[int]
    right_rows: int
    maps: list[str]
    indicator: str
    indicators: list[str]


@dataclass(frozen=True)
class JoinSummaryTask:
    """Count the rows of both tables a join by keys matches, and the sets of keys that match none (`ddviz.compute.joinsummary`).

    Parameters
    ----------
    keys : list of dict of str to str
        The pairs of keys, ``{"left", "right"}``.
    left : dict of str to list of str
        The parts of the input's keys in its column cache.
    right : dict of str to list of str
        The parts of the joined table's keys in its column cache.
    maps : list of str
        Per file of the input, the part of the map the join task wrote
        (`ddviz.shared.joined.MAP_COLUMN`).
    left_rows : int
        The rows of the input.
    right_rows : int
        The rows of the joined table.
    """

    KIND: ClassVar[str] = "join_summary"
    keys: list[dict[str, str]]
    left: dict[str, list[str]]
    right: dict[str, list[str]]
    maps: list[str]
    left_rows: int
    right_rows: int


@dataclass(frozen=True)
class JoinConvertTask:
    """Write the parts of columns a join added, from the joined table's parts (`ddviz.compute.join`).

    Parameters
    ----------
    columns : dict of str to str
        Per column to write, the column of the joined table it holds.
    right : dict of str to list of str
        The parts of those columns of the joined table in its column cache.
    rows : list of int
        The rows of each file of the input.
    files : list of int
        The files of the input with parts to write, by position.
    maps : list of str
        For a join by keys, the part of the map of each of `files`; empty
        for a join by rows, where a file's part holds the joined table's
        rows from the rows of the files before.
    parts : list of dict of str to str
        Per file of `files`, the part to write for each column.
    """

    KIND: ClassVar[str] = "join_convert"
    columns: dict[str, str]
    right: dict[str, list[str]]
    rows: list[int]
    files: list[int]
    maps: list[str]
    parts: list[dict[str, str]]


@dataclass(frozen=True)
class FlagTask:
    """Write the parts of a flag column from the parts of the column it cuts (`ddviz.compute.flags`, `ddviz.shared.flags`).

    Parameters
    ----------
    column : str
        The column it cuts, as named in `sources`.
    name : str
        The flag column, as named in its parts.
    op : str
        The operator (`ddviz.shared.flags.OPS`).
    value : float or list of float or str
        The threshold, the range ``[lo, hi]`` or the text; a temporal
        column's as its number (`ddviz.compute.temporal.as_number`).
    texts : list of str
        The value of the rows the condition holds of, then that of the
        others.
    sources : list of str
        The parts of `column` of the files with parts to write.
    parts : list of str
        The part to write of each of `sources`.
    """

    KIND: ClassVar[str] = "flag"
    column: str
    name: str
    op: str
    value: float | list[float] | str
    texts: list[str]
    sources: list[str]
    parts: list[str]


# The empty Parquet file of the type of a column transformed that the check
# of its types writes into its output (`FlagCheckTask.replace`), its column
# named `CHECKED`.
CHECK_TYPES = "types.parquet"
CHECKED = "flag"


@dataclass(frozen=True)
class FlagCheckTask:
    """Check the types of a flag by expression against those of the columns it reads, reading no row (`ddviz.compute.flagexpr`).

    Parameters
    ----------
    expr : str
        The expression as written (`ddviz.shared.flagexpr`).
    schemas : dict of str to list of str
        Per column it reads, the Parquet file whose schema has its type and
        its name there.
    texts : list of str
        The columns it reads that are strings with no such file (a join's
        ``_joined``).
    replace : bool
        For a column transformed (Issue #632) and an expression filter
        (Issue #633): the result keeps the type the expression gives, not
        `ddviz.compute.polarsexpr.kept_type`. Either way the task writes
        an empty Parquet file of the result's type, `CHECK_TYPES` in its
        output, which a later check reads the column's type from.
    """

    KIND: ClassVar[str] = "flag-check"
    expr: str
    schemas: dict[str, list[str]]
    texts: list[str]
    replace: bool = False


@dataclass(frozen=True)
class FlagExpressionTask:
    """Write the parts of a flag by expression from the parts of the columns it reads (`ddviz.compute.flagexpr`).

    Parameters
    ----------
    expr : str
        The expression as written (`ddviz.shared.flagexpr`).
    name : str
        The flag column, as named in its parts.
    sources : dict of str to list of str
        Per column it reads, its parts of the files with parts to write.
    parts : list of str
        The part to write of each of those files.
    replace : bool
        For a column transformed (Issue #632): its values are those of
        ``with_columns`` of the expression, NaN kept and of the type the
        expression gives.
    """

    KIND: ClassVar[str] = "flag-expression"
    expr: str
    name: str
    sources: dict[str, list[str]]
    parts: list[str]
    replace: bool = False


@dataclass(frozen=True)
class SelectionFlagTask:
    """Write the parts of a flag of the selected rows: one step painted over the parts before it, or over the base (`ddviz.compute.selectionflags`, Issue #464).

    Parameters
    ----------
    name : str
        The flag column, as named in its parts.
    base : str
        The value of the rows no step painted.
    label : str
        The value the step paints its selected rows with.
    spec : ScatterSpec
        The spec of the step's selection layer, its ``files`` the parts of
        the columns it reads as the step read them (the flag itself as the
        steps before left it, `previous`).
    previous : list of str or None
        The parts of the flag before the step, one per source file; None for
        its first step, painted over the base.
    parts : list of str
        The part to write of each source file.
    rows : list of int
        The rows of each source file.
    """

    KIND: ClassVar[str] = "selection-flag"
    name: str
    base: str
    label: str
    spec: ScatterSpec
    previous: list[str] | None
    parts: list[str]
    rows: list[int]


@dataclass(frozen=True)
class DuplicateFlagTask:
    """Write the parts of a flag of duplicates: whether another row of every source file holds the same values of the columns chosen (`ddviz.compute.duplicateflags`, Issue #538).

    Parameters
    ----------
    sources : dict of str to list of str
        Per column chosen, in the order chosen, its parts, one per source
        file.
    name : str
        The flag column, as named in its parts.
    labels : list of str
        The value of the rows duplicated, then that of the others.
    parts : list of str
        The part to write of each source file.
    rows : list of int
        The rows of each source file.
    """

    KIND: ClassVar[str] = "duplicate_flag"
    sources: dict[str, list[str]]
    name: str
    labels: list[str]
    parts: list[str]
    rows: list[int]


@dataclass(frozen=True)
class FilterFlagTask:
    """Write the parts of a flag of a card of the local filter: one value for the rows its condition keeps, another for the others (`ddviz.compute.filterflags`, Issue #680).

    Parameters
    ----------
    condition : LocalFilter
        The card's condition (`ddviz.compute.rowfilter.filter_conditions`).
    files : dict of str to list of str
        The parts of each column of a scan the condition reads
        (`ddviz.shared.scatter.filter_reads`), one per source file to write.
    name : str
        The flag column, as named in its parts.
    labels : list of str
        The value of the rows the condition keeps, then that of the others.
    parts : list of str
        The part to write of each of those source files.
    """

    KIND: ClassVar[str] = "filter-flag"
    condition: LocalFilter
    files: dict[str, list[str]]
    name: str
    labels: list[str]
    parts: list[str]


@dataclass(frozen=True)
class JoinEqualTask:
    """Find the columns of the joined table named like the input's that hold the same values in the rows joined (`ddviz.compute.join`).

    Parameters
    ----------
    pairs : list of dict of str to str
        The columns to compare, ``{"left", "right"}``: a column of the input
        and the one of the joined table named alike.
    left : dict of str to list of str
        The parts of the input's columns in its column cache, one per file.
    right : dict of str to list of str
        The parts of the joined table's columns in its column cache.
    rows : list of int
        The rows of each file of the input.
    maps : list of str
        For a join by keys, the part of the map of each file of the input
        (`ddviz.shared.joined.MAP_COLUMN`); empty for a join by rows, where
        a file holds the joined table's rows from the rows of the files
        before.
    """

    KIND: ClassVar[str] = "join_equal"
    pairs: list[dict[str, str]]
    left: dict[str, list[str]]
    right: dict[str, list[str]]
    rows: list[int]
    maps: list[str]


@dataclass(frozen=True)
class PlotTask:
    """Aggregate a plot and write its images and hover files.

    Parameters
    ----------
    spec : ScatterSpec
        What to plot.
    """

    KIND: ClassVar[str] = "plot"
    spec: ScatterSpec


@dataclass(frozen=True)
class SelectionTask:
    """Aggregate the selected rows of a drawn result as a layer.

    Parameters
    ----------
    spec : ScatterSpec
        The result's spec with its view and a selection.
    """

    KIND: ClassVar[str] = "selection"
    spec: ScatterSpec


def every_row_spec(filters: list[LocalFilter], files: dict[str, list[str]]) -> ScatterSpec:
    """Return the spec of the table of every row (`LargeTableTask.spec`): no plot, no selection, the local filter.

    Parameters
    ----------
    filters : list of LocalFilter
        The page's local filter (`ddviz.server.plan.parse_filters`); the
        table shows the rows that pass it, every row without a condition.
    files : dict of str to list of str
        The parts in the column cache of the columns the conditions read.

    Returns
    -------
    ScatterSpec
        A spec of no axis, no role and no size, with `filters` and `files`.
    """
    return ScatterSpec(files=files, x=[], y=[], color=None, row=None, col=None, width=0, height=0, filters=filters)


@dataclass(frozen=True)
class LargeTableTask:
    """One request of the large table of the selected rows or of every row (`ddviz.compute.tasks.largetable`).

    Parameters
    ----------
    op : {"info", "read", "stats"}
        What to answer: the table's columns (``TableInfo``), cells
        (``ReadResponse``), or a column's summary over the rows shown
        (``ColumnStatsResponse``), as `awesome_datatable_large` has them.
    spec : ScatterSpec
        Whose condition picks the rows the table shows
        (`ddviz.compute.tableframe.row_condition`): a spec with a selection
        (the selected rows), or the spec of the table of every row
        (`every_row_spec`: the rows that pass the local filter).
    columns : list of str
        For ``"info"``, every column of the table in its order; for
        ``"read"``, the columns of the request's range of columns (positions
        ``request["columns"]`` of the table, cut at its end); for
        ``"stats"``, the request's column alone.
    dtypes : dict of str to str
        For ``"info"``, the type of each column as text (``str(dtype)``);
        empty otherwise.
    total_columns : int
        Columns of the table.
    parts : dict of str to list of str
        The parts in the column cache of the columns a join added and of the
        flag columns the request reads, converted first; the other columns
        are read from the source files.
    source : SourceFiles
        The source files, for the other columns.
    selected : str
        Name of the hidden boolean column of the rows shown, which no column
        of the table has; empty when the table shows every row (the table of
        every row without a condition), which needs no hidden column.
    request : dict
        The request as JSON (``ReadRequest`` or ``ColumnStatsRequest``), its
        view with the filter ``equals`` of `selected` to ``["true"]`` unless
        `selected` is empty; empty for ``"info"``.
    cache_dir : str
        Existing directory of the reader's caches of sorts and filters.
    version : int
        Version of the definitions of the columns (flag columns and joins),
        part of the caches' key.
    table : str
        What the table shows: ``"selection"``, or ``"all:<n>"`` for the
        table of every row of registration ``n``. A reader kept for a read
        answers only the reads of the same table
        (`ddviz.compute.tasks.largetable.read_reader`).
    """

    KIND: ClassVar[str] = "large_table"
    op: str
    spec: ScatterSpec
    columns: list[str]
    dtypes: dict[str, str]
    total_columns: int
    parts: dict[str, list[str]]
    source: SourceFiles
    selected: str
    request: dict
    cache_dir: str
    version: int
    table: str


@dataclass(frozen=True)
class SummaryTask:
    """Summarize columns for the filter pane (`ddviz.compute.summary`), one after another in one task.

    Parameters
    ----------
    parts : list of list of str
        The parts of each column in the column cache, in the order of `columns`.
    columns : list of str
        The columns.
    """

    KIND: ClassVar[str] = "summary"
    parts: list[list[str]]
    columns: list[str]


@dataclass(frozen=True)
class LevelIndexTask:
    """Write the index of a column's levels for the filter card's search (`ddviz.compute.levelindex`), then search it.

    Parameters
    ----------
    parts : list of str
        The parts of the column in the column cache.
    column : str
        The column.
    index : str
        Where the index goes.
    query : str
        The first search of the index.
    order : str
        Its order, ``"name"`` or ``"count"``.
    """

    KIND: ClassVar[str] = "level_index"
    parts: list[str]
    column: str
    index: str
    query: str
    order: str


@dataclass(frozen=True)
class LevelSearchTask:
    """Search the index of a column's levels (`ddviz.compute.levelindex.search_index`).

    Parameters
    ----------
    index : str
        The index.
    query : str
        The search input.
    order : str
        ``"name"`` or ``"count"``.
    """

    KIND: ClassVar[str] = "level_search"
    index: str
    query: str
    order: str


@dataclass(frozen=True)
class PlotDataTask:
    """Write the rows of a plot's result as a file to save (`ddviz.compute.tasks.plotdata`).

    Parameters
    ----------
    file_format : str
        ``"csv"`` or ``"parquet"``.
    rows : str
        ``"drawn"``: the rows the plot of `spec` draws; ``"filtered"``: the
        rows its local filter keeps; ``"selected"``: the rows its selection
        picks (`ddviz.compute.selection.selection_filter`).
    columns : list of str
        The columns of the file, in order, after the row index.
    parts : dict of str to list of str
        The parts of the columns in the column cache; the other columns are
        read from the source files.
    source : SourceFiles
        The source files.
    export : str
        Token the page gave, carried by the progress messages.
    spec : ScatterSpec
        The spec whose rows to write, as the server had it when asked: the
        overview's with the page's local filter for ``"drawn"`` and
        ``"filtered"`` rows, the selection layer's with its selection for
        ``"selected"`` ones, or for the whole table a spec of no plot with
        the page's local filter, or none, for ``"filtered"`` rows
        (`every_row_spec`). The worker reads no result's directory.
    """

    KIND: ClassVar[str] = "plot_data"
    file_format: str
    rows: str
    columns: list[str]
    parts: dict[str, list[str]]
    source: SourceFiles
    export: str
    spec: ScatterSpec


@dataclass(frozen=True)
class StatisticsTask:
    """Write the statistics of a plot's box plots and bar charts as a file to save (`ddviz.compute.statstable`).

    Parameters
    ----------
    file_format : str
        ``"csv"`` or ``"parquet"``.
    export : str
        Token the page gave, carried by the progress messages.
    spec : ScatterSpec
        The overview's spec with the page's local filter, as the server had
        it when asked; it carries the overview's result
        (`ScatterSpec.carried`) when the filter is the overview's. The
        worker reads no result's directory.
    """

    KIND: ClassVar[str] = "statistics"
    file_format: str
    export: str
    spec: ScatterSpec


@dataclass(frozen=True)
class JoinRowsTask:
    """Write the rows of both tables of a join by keys, as a full outer join with the state of each row, as a file to save (`ddviz.compute.joinrows`).

    Parameters
    ----------
    file_format : str
        ``"csv"`` or ``"parquet"``.
    columns : str
        ``"key"``: the keys of both tables, and their added columns
        (`ddviz.shared.generated`); ``"all"``: every column of both.
    keys : list of dict of str to str
        The pairs of keys, ``{"left", "right"}``.
    maps : list of str
        Per file of the input, the part of the map of the dry run
        (`ddviz.shared.joined.MAP_COLUMN`).
    left_columns : list of str
        Every column of the input, in its order.
    left_generated : dict of str to str
        The added columns of the input with their kinds.
    left_parts : dict of str to list of str
        The parts of the input's columns in its column cache.
    left_files : SourceFiles
        The input's files, for its other columns.
    right_columns : list of str
        Every column of the joined table, in its order.
    right_generated : dict of str to str
        The added columns of the joined table with their kinds.
    right_parts : dict of str to list of str
        The parts of the joined table's columns in its column cache.
    right_files : SourceFiles
        The joined table's files, for its other columns.
    export : str
        Token the page gave, carried by the progress messages.
    """

    KIND: ClassVar[str] = "join_rows"
    file_format: str
    columns: str
    keys: list[dict[str, str]]
    maps: list[str]
    left_columns: list[str]
    left_generated: dict[str, str]
    left_parts: dict[str, list[str]]
    left_files: SourceFiles
    right_columns: list[str]
    right_generated: dict[str, str]
    right_parts: dict[str, list[str]]
    right_files: SourceFiles
    export: str


Task = (
    SchemaTask
    | NonnullTask
    | ConvertTask
    | JoinTask
    | JoinSummaryTask
    | JoinConvertTask
    | JoinEqualTask
    | FlagTask
    | FlagCheckTask
    | FlagExpressionTask
    | SelectionFlagTask
    | DuplicateFlagTask
    | FilterFlagTask
    | PlotTask
    | SelectionTask
    | LargeTableTask
    | SummaryTask
    | LevelIndexTask
    | LevelSearchTask
    | PlotDataTask
    | StatisticsTask
    | JoinRowsTask
)
TASKS: dict[str, type[Task]] = {
    t.KIND: t
    for t in (
        SchemaTask,
        NonnullTask,
        ConvertTask,
        JoinTask,
        JoinSummaryTask,
        JoinConvertTask,
        JoinEqualTask,
        FlagTask,
        FlagCheckTask,
        FlagExpressionTask,
        SelectionFlagTask,
        DuplicateFlagTask,
        FilterFlagTask,
        PlotTask,
        SelectionTask,
        LargeTableTask,
        SummaryTask,
        LevelIndexTask,
        LevelSearchTask,
        PlotDataTask,
        StatisticsTask,
        JoinRowsTask,
    )
}


def task_to_dict(task: Task) -> dict:
    """Return a task as the JSON-ready dict a worker reads.

    Parameters
    ----------
    task : Task
        The task.

    Returns
    -------
    dict
        Its fields and its ``"kind"``.
    """
    return {"kind": task.KIND, **asdict(task)}


def task_from_dict(data: dict) -> Task:
    """Build a task from a dict like `task_to_dict`'s; other keys (``"out"``) are left out.

    Parameters
    ----------
    data : dict
        The task as JSON.

    Returns
    -------
    Task
        The task.

    Raises
    ------
    ValueError
        For an unknown kind.
    """
    cls = TASKS.get(data["kind"])
    if cls is None:
        raise ValueError(f"unknown task kind: {data['kind']}")
    values = {f.name: data[f.name] for f in fields(cls)}
    if values.get("spec") is not None:
        values["spec"] = ScatterSpec.from_dict(values["spec"])
    for key in ("source", "left_files", "right_files"):
        if key in values:
            values[key] = SourceFiles.from_dict(values[key])
    if values.get("condition") is not None:
        values["condition"] = filter_from_dict(values["condition"])
    return cls(**values)
