"""Write the parts of a flag of a card of the local filter: the value of the rows its condition keeps, and that of the others (Issue #680).

The condition is the one the local filter keeps rows by
(`ddviz.compute.rowfilter.filter_conditions`), over the columns it reads as
the plot reads them (`ddviz.compute.scan.scan_columns`: a temporal column
as numbers, the columns of an expression as they are). It is never null,
so neither is the flag: a row whose value is missing takes the side its
card's ``(null)`` row puts it on.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl

from ddviz.compute.parts import sink_part
from ddviz.compute.progress import Emit
from ddviz.compute.rowfilter import filter_conditions
from ddviz.compute.scan import scan_columns
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import FilterFlagTask


def run_filter_flag(task: FilterFlagTask, out: Path, emit: Emit) -> None:
    """Write each part of a flag of a card of the local filter, from the parts of the same file of the columns its condition reads, and count its non-null values.

    A part is streamed to a temporary name, then renamed, so that it
    appears only once complete (`ddviz.compute.parts.sink_part`).

    Parameters
    ----------
    task : FilterFlagTask
        The flag and the parts to read and write.
    out : pathlib.Path
        Directory to write the result into: the manifest, with ``nonnull``,
        the non-null values of each part written (its rows).
    emit : callable
        Receives a ``progress`` message before each part, with ``done`` and
        ``total`` counts.
    """
    [condition] = filter_conditions([task.condition])
    held, other = task.labels
    flag = pl.when(condition).then(pl.lit(held)).otherwise(pl.lit(other)).alias(task.name)
    nonnull: dict[str, int] = {}
    total = len(task.parts)
    for done, part in enumerate(task.parts):
        emit({"type": "progress", "stage": "convert", "column": task.name, "done": done, "total": total})
        scan = scan_columns({c: [paths[done]] for c, paths in task.files.items()})
        sink_part(scan.select(flag), part)
        nonnull[part] = pl.scan_parquet(part).select(pl.len()).collect().item()
    write_manifest(out, {"kind": "flag", "nonnull": nonnull})
