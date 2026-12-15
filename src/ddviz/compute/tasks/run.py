"""Runs a task the UI server described: makes its directory and calls its function.

The functions are imported by type of task, when a task of the type comes, so
that a worker given its task while it starts imports only what the task uses
(`preload` imports the rest ahead while the worker waits for its task).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

# Every task uses polars: the standby has it loaded before its task comes.
import polars  # noqa: F401

from ddviz.compute.progress import Emit
from ddviz.shared.tasks import (
    ConvertTask,
    DuplicateFlagTask,
    FilterFlagTask,
    FlagCheckTask,
    FlagExpressionTask,
    FlagTask,
    JoinConvertTask,
    JoinEqualTask,
    JoinRowsTask,
    JoinSummaryTask,
    JoinTask,
    LargeTableTask,
    LevelIndexTask,
    LevelSearchTask,
    NonnullTask,
    PlotDataTask,
    PlotTask,
    SchemaTask,
    SelectionFlagTask,
    SelectionTask,
    StatisticsTask,
    SummaryTask,
    Task,
    task_from_dict,
)

# Called with the task, the directory to write into and the receiver of
# progress messages.
Runner = Callable[[Any, Path, Emit], None]
# Imports a module of tasks and returns the function of each type of task in it.
Loader = Callable[[], dict[type, Runner]]


def _plot() -> dict[type, Runner]:
    """Import the plot's tasks."""
    from ddviz.compute.tasks.plot import run_plot, run_selection

    return {
        PlotTask: lambda t, out, emit: run_plot(t.spec, out, emit),
        SelectionTask: lambda t, out, emit: run_selection(t.spec, out, emit),
    }


def _columns() -> dict[type, Runner]:
    """Import the tasks of the columns' schema, non-null counts and summary."""
    from ddviz.compute.tasks.columns import run_nonnull, run_schema, run_summary

    return {
        SchemaTask: lambda t, out, emit: run_schema(t.paths, out, emit),
        NonnullTask: lambda t, out, emit: run_nonnull(t.paths, t.names, t.generated, out, emit),
        SummaryTask: lambda t, out, emit: run_summary(t.parts, t.columns, out, emit),
    }


def _convert() -> dict[type, Runner]:
    """Import the conversion of columns."""
    from ddviz.compute.convert import convert_columns

    return {ConvertTask: lambda t, _out, emit: convert_columns(t, emit)}


def _levels() -> dict[type, Runner]:
    """Import the tasks of a column's levels."""
    from ddviz.compute.tasks.levels import run_level_index, run_level_search

    return {
        LevelIndexTask: lambda t, out, emit: run_level_index(t.parts, t.column, t.index, t.query, t.order, out, emit),
        LevelSearchTask: lambda t, out, emit: run_level_search(t.index, t.query, t.order, out, emit),
    }


def _large_table() -> dict[type, Runner]:
    """Import the large table's reading."""
    from ddviz.compute.tasks.largetable import run_large_table

    return {LargeTableTask: run_large_table}


def _plot_data() -> dict[type, Runner]:
    """Import the saving of a plot's data."""
    from ddviz.compute.tasks.plotdata import run_plot_data

    return {PlotDataTask: run_plot_data}


def _statistics() -> dict[type, Runner]:
    """Import the saving of the statistics of a plot's box plots and bar charts."""
    from ddviz.compute.statstable import run_statistics

    return {StatisticsTask: run_statistics}


def _flags() -> dict[type, Runner]:
    """Import the flag columns."""
    from ddviz.compute.flags import run_flag

    return {FlagTask: run_flag}


def _flag_expressions() -> dict[type, Runner]:
    """Import the flags by expression and their check."""
    from ddviz.compute.flagexpr import run_flag_check, run_flag_expression

    return {FlagCheckTask: run_flag_check, FlagExpressionTask: run_flag_expression}


def _selection_flags() -> dict[type, Runner]:
    """Import the flags of a range selection."""
    from ddviz.compute.selectionflags import run_selection_flag

    return {SelectionFlagTask: run_selection_flag}


def _duplicate_flags() -> dict[type, Runner]:
    """Import the flags of duplicates."""
    from ddviz.compute.duplicateflags import run_duplicate_flag

    return {DuplicateFlagTask: run_duplicate_flag}


def _filter_flags() -> dict[type, Runner]:
    """Import the flags of the cards of the local filter."""
    from ddviz.compute.filterflags import run_filter_flag

    return {FilterFlagTask: run_filter_flag}


def _join() -> dict[type, Runner]:
    """Import the join, its conversion and its comparison of columns."""
    from ddviz.compute.join import run_join, run_join_convert, run_join_equal

    return {JoinTask: run_join, JoinConvertTask: run_join_convert, JoinEqualTask: run_join_equal}


def _join_summary() -> dict[type, Runner]:
    """Import the dry run of a join."""
    from ddviz.compute.joinsummary import run_join_summary

    return {JoinSummaryTask: run_join_summary}


def _join_rows() -> dict[type, Runner]:
    """Import the saving of a dry run's rows."""
    from ddviz.compute.joinrows import run_join_rows

    return {JoinRowsTask: run_join_rows}


# The loader of each type of task's function, in the order `preload` imports
# them: the plot's first.
RUNNERS: dict[type, Loader] = {
    PlotTask: _plot,
    SelectionTask: _plot,
    SchemaTask: _columns,
    NonnullTask: _columns,
    SummaryTask: _columns,
    ConvertTask: _convert,
    LevelIndexTask: _levels,
    LevelSearchTask: _levels,
    LargeTableTask: _large_table,
    PlotDataTask: _plot_data,
    StatisticsTask: _statistics,
    FlagTask: _flags,
    FlagCheckTask: _flag_expressions,
    FlagExpressionTask: _flag_expressions,
    SelectionFlagTask: _selection_flags,
    DuplicateFlagTask: _duplicate_flags,
    FilterFlagTask: _filter_flags,
    JoinTask: _join,
    JoinConvertTask: _join,
    JoinEqualTask: _join,
    JoinSummaryTask: _join_summary,
    JoinRowsTask: _join_rows,
}


def preload(stop: Callable[[], bool]) -> None:
    """Import the modules of every type of task, one at a time, until `stop` says to.

    Parameters
    ----------
    stop : callable
        Asked before each module; True ends the preloading (the task came).
    """
    for load in dict.fromkeys(RUNNERS.values()):
        if stop():
            return
        load()


def run_task(data: dict, emit: Emit) -> None:
    """Run a task described by the UI server.

    Parameters
    ----------
    data : dict
        The task (`ddviz.shared.tasks.task_to_dict`) and ``"out"``, the
        directory to write its result into.
    emit : callable
        Receives progress messages.

    Raises
    ------
    ValueError
        For an unknown kind.
    """
    out = Path(data["out"])
    out.mkdir(parents=True, exist_ok=True)
    task: Task = task_from_dict(data)
    kind = type(task)
    RUNNERS[kind]()[kind](task, out, emit)
