"""The checks of a new join of the Viewer, and the joined table it reads (Issue #560).

As ddviz's join (`ddviz.server.join`): a join by keys (``"key"``) takes one
pair of keys or more, a join by rows (``"rows"``) none and the same rows in
both tables. A key of the table is a column of its files (not one a
transform added), and a column is used once per side. One join at a time:
a second one is refused until the first is removed. The checks that need
the columns' types or values (nested keys, keys of no common type,
duplicate keys, nothing to add) are the child's (`ddviewer.compute.join`).
Each check here raises `ValueError` with what the page is told.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from ddviewer.shared.transforms import Transform

#: The kinds of a join: by keys, by rows.
KINDS = ("key", "rows")
#: The refusal of a join before the joined table is read (409).
NO_SOURCE = "Choose the joined table first."


@dataclass(frozen=True)
class JoinSource:
    """The joined table read last (``POST /api/transforms/join/source``).

    Parameters
    ----------
    path : str
        The Parquet file or folder, as given.
    files : tuple of str
        Absolute paths of its Parquet files, in the order read as one table
        (`ddviewer.shared.dataset.dataset_files`).
    rows : int
        Its rows.
    columns : tuple of dict
        Its columns, ``{"name", "type"}``, in order, the types written as
        the table's.
    """

    path: str
    files: tuple[str, ...]
    rows: int
    columns: tuple[dict, ...]

    def told(self) -> dict:
        """Return the joined table as the page is told: ``{"path", "rows", "columns"}``."""
        return {"path": self.path, "rows": self.rows, "columns": [dict(c) for c in self.columns]}


def check_kind(kind: str, keys: Sequence[dict], transforms: Sequence[Transform]) -> None:
    """Refuse a join of an unknown kind, of keys not fitting its kind, or while another join is in the list.

    Raises
    ------
    ValueError
        ``Unknown kind: <kind>``, ``A join by keys needs keys.``, ``A join
        by rows takes no keys.``, or ``Remove the current join first.``
    """
    if kind not in KINDS:
        raise ValueError(f"Unknown kind: {kind}")
    if kind == "key" and not keys:
        raise ValueError("A join by keys needs keys.")
    if kind == "rows" and keys:
        raise ValueError("A join by rows takes no keys.")
    if any(t.kind == "join" for t in transforms):
        raise ValueError("Remove the current join first.")


def check_keys(keys: Sequence[dict], table: Collection[str], joined: Collection[str]) -> None:
    """Refuse keys used twice on a side, or not columns of their table.

    Parameters
    ----------
    keys : sequence of dict
        The pairs ``{"left", "right"}``, in order.
    table : collection of str
        The columns of the table's files: those a transform added are no
        keys.
    joined : collection of str
        The joined table's columns.

    Raises
    ------
    ValueError
        ``"<column>" of the table is used twice.``, ``"<column>" of the
        joined table is used twice.``, then ``Column not found: <column>``;
        in this order over all the pairs.
    """
    for side, name in (("left", "the table"), ("right", "the joined table")):
        seen: set[str] = set()
        for pair in keys:
            if pair[side] in seen:
                raise ValueError(f'"{pair[side]}" of {name} is used twice.')
            seen.add(pair[side])
    for pair in keys:
        for column, columns in ((pair["left"], table), (pair["right"], joined)):
            if column not in columns:
                raise ValueError(f"Column not found: {column}")


def check_rows(table: int, joined: int) -> None:
    """Refuse a join by rows of tables of different rows.

    Raises
    ------
    ValueError
        ``Row counts differ: <n> rows in the table, <m> rows in the joined
        table.``
    """
    if table != joined:
        raise ValueError(f"Row counts differ: {table:,} rows in the table, {joined:,} rows in the joined table.")
