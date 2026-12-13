"""Tasks that read the columns of the input: its schema, their non-null shares, a summary."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import polars_helpers as plh

from ddviz.compute.progress import Emit
from ddviz.compute.summary import summarize_column
from ddviz.compute.temporal import listed_type
from ddviz.shared.cache import SCHEMA
from ddviz.shared.generated import generated_names
from ddviz.shared.manifest import write_manifest


def run_schema(paths: list[str], out: Path, emit: Emit) -> None:
    """Write the columns of Parquet files read one after another as one table.

    The columns are those of every file, in the order they first appear. A
    column whose type differs between files gets the type all its types
    cast to (`polars_helpers.get_common_dtype`); such columns are listed as
    ``casts``, in the order their types first differ, with every type the
    files hold, so that the page can tell. A file lacking a column holds
    nulls in it. Two files or more add, after them, the String columns of
    each row's source file (`ddviz.shared.generated`), listed as
    ``generated``.

    Each file is scanned once and dropped before the next, so that only one
    footer is in memory.

    Parameters
    ----------
    paths : list of str
        Parquet files in reading order.
    out : pathlib.Path
        Directory to write the result into: the manifest, with ``columns``
        (``{"name", "dtype", "numeric", "temporal"}`` each: a temporal column
        is numeric, with its kind, `ddviz.compute.temporal.temporal_kind`),
        ``rows``, the rows of each file, ``generated``, the added columns
        with their kinds, and ``schema.parquet``, an empty file with the
        type of every column.
    emit : callable
        Receives a ``progress`` message before each file.
    """
    # The types of each column in the files, distinct by their text, in the
    # order first found; the columns in the order they first appear.
    found: dict[str, dict[str, pl.DataType]] = {}
    # The columns whose type differs, in the order it first does.
    varied: dict[str, None] = {}
    rows = []
    for done, path in enumerate(paths):
        emit({"type": "progress", "stage": "schema", "done": done, "total": len(paths)})
        scan = pl.scan_parquet(path)
        for name, dtype in scan.collect_schema().items():
            types = found.setdefault(name, {})
            types.setdefault(str(dtype), dtype)
            if len(types) > 1:
                varied[name] = None
        # The row count comes from the footer the scan has parsed.
        rows.append(scan.select(pl.len()).collect().item())
    # Only a column of several types asks for a common one: an input may
    # have 100k columns.
    dtypes = {name: next(iter(types.values())) for name, types in found.items()}
    for name in varied:
        try:
            dtypes[name] = plh.get_common_dtype(list(found[name].values()))
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from error
    generated = generated_names(dtypes, len(paths))
    dtypes.update(dict.fromkeys(generated, pl.String()))
    pl.DataFrame(schema=dtypes).write_parquet(out / SCHEMA)
    columns = [{"name": name, **listed_type(dtype)} for name, dtype in dtypes.items()]
    casts = [
        {"name": name, "dtypes": list(found[name]), "dtype": str(dtypes[name])}
        for name in varied
    ]
    write_manifest(
        out,
        {
            "kind": "schema",
            "columns": columns,
            "rows": rows,
            "casts": casts,
            "generated": generated,
        },
    )


def run_nonnull(
    paths: list[str], names: list[str], generated: list[str], out: Path, emit: Emit  # noqa: ARG001 - every task takes it
) -> None:
    """Write the non-null values of each column and the rows (`ddviz.compute.nonnull`).

    An added column (`ddviz.shared.generated`) has a value in every row.

    Parameters
    ----------
    paths : list of str
        Parquet files read as one table.
    names : list of str
        Column names, in schema order.
    generated : list of str
        The added columns among them.
    out : pathlib.Path
        Directory to write the result into.
    emit : callable
        Receives progress messages.
    """
    # Imported here, so that standby workers do not load pyarrow.
    from ddviz.compute.nonnull import nonnull_counts

    counts, rows = nonnull_counts(paths, names)
    added = set(generated)
    counts = [
        (rows or None) if name in added else count
        for name, count in zip(names, counts, strict=True)
    ]
    write_manifest(out, {"kind": "nonnull", "counts": counts, "rows": rows})


def run_summary(parts: list[list[str]], columns: list[str], out: Path, emit: Emit) -> None:
    """Write what the filter pane shows of columns (`ddviz.compute.summary`), one after another.

    A column whose summary fails is listed with its error; the others keep
    theirs.

    Parameters
    ----------
    parts : list of list of str
        The Parquet files holding each column, read one after another, in
        the order of `columns`.
    columns : list of str
        The columns.
    out : pathlib.Path
        Directory to write the result into: the manifest, with
        ``summaries``, the summary of each column summarized (its
        ``kind``, ``column`` and `summarize_column`'s fields), and
        ``errors``, the error of each other column as text.
    emit : callable
        Receives progress messages.
    """
    emit({"type": "progress", "stage": "summary"})
    summaries = {}
    errors = {}
    for files, column in zip(parts, columns, strict=True):
        try:
            summaries[column] = {"kind": "summary", "column": column, **summarize_column(files, column)}
        except Exception as error:  # noqa: BLE001 - one column's failure leaves the others' summaries
            errors[column] = f"{type(error).__name__}: {error}"
    write_manifest(out, {"kind": "summary", "summaries": summaries, "errors": errors})
