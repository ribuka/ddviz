"""The checks of a new flag of duplicates of the Viewer, its default name and its values (Issue #559).

As ddviz's flags of duplicates (`ddviz.server.flags.new_duplicate_flag`):
one column or more, each once, among those a transform may read; two
values, without white space at either end, not empty and not alike; no
other flag of the same columns (in any order) and values; a blank name
takes the first free one of ``duplicated``, ``duplicated_2``, ...; at most
`MAX_ROWS` rows. Each check raises `ValueError` with what the page is told.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from ddcommon.shared.names import free_name
from ddviewer.shared.transforms import Transform

#: The name of a flag of duplicates when none is given, and the series of the next ones.
DUPLICATE_NAME = "duplicated"
#: The values of the rows duplicated and of the others when none are given.
DUPLICATE_LABELS = ("duplicated", "unique")
#: The most rows a flag of duplicates takes: the Viewer's polars numbers the
#: rows with 32 bits, and may panic past it (as ddviz's ``MAX_ROWS``).
MAX_ROWS = 2**32 - 1


def check_columns(columns: Sequence[str], taken: Collection[str], readable: Collection[str]) -> tuple[str, ...]:
    """Return the columns chosen, refusing those that cannot make a flag.

    Parameters
    ----------
    columns : sequence of str
        The columns chosen, in order.
    taken : collection of str
        The table's columns, those of the transforms included.
    readable : collection of str
        The columns a transform may read.

    Returns
    -------
    tuple of str
        The columns.

    Raises
    ------
    ValueError
        ``Choose one column or more.``, ``"<column>" is chosen twice.``,
        ``Column not found: <column>``, or that a column added by an
        expression or a flag of duplicates cannot be read; in this order
        over all the columns.
    """
    if not columns:
        raise ValueError("Choose one column or more.")
    seen: set[str] = set()
    for column in columns:
        if column in seen:
            raise ValueError(f'"{column}" is chosen twice.')
        seen.add(column)
    for column in columns:
        if column not in taken:
            raise ValueError(f"Column not found: {column}")
    for column in columns:
        if column not in readable:
            raise ValueError(f'"{column}" is a column added by an expression or a flag of duplicates and cannot be read.')
    return tuple(columns)


def check_labels(labels: Sequence[str] | None) -> tuple[str, str]:
    """Return the values of the rows duplicated and of the others: those sent without white space at either end, or `DUPLICATE_LABELS` for None.

    Raises
    ------
    ValueError
        ``The values must not be empty.``, then ``The two values must
        differ.``
    """
    if labels is None:
        return DUPLICATE_LABELS
    duplicated, unique = (label.strip() for label in labels)
    if not duplicated or not unique:
        raise ValueError("The values must not be empty.")
    if duplicated == unique:
        raise ValueError("The two values must differ.")
    return duplicated, unique


def check_new(subset: Sequence[str], labels: tuple[str, str], transforms: Sequence[Transform]) -> None:
    """Refuse a flag of duplicates whose columns (in any order) and values another one has.

    Raises
    ------
    ValueError
        ``The same flag of duplicates already exists: <its column>``.
    """
    for other in transforms:
        if other.kind != "duplicate":
            continue
        if set(other.definition["subset"]) == set(subset) and tuple(other.definition["labels"]) == labels:
            raise ValueError(f"The same flag of duplicates already exists: {other.columns[0]}")


def flag_name(name: str | None, taken: Collection[str]) -> str:
    """Return the name of a new flag: `name` as given, white space kept, or the first free one of `DUPLICATE_NAME` when it is None or blank (case counts)."""
    if name is None or not name.strip():
        return free_name(DUPLICATE_NAME, DUPLICATE_NAME, set(taken))
    return name


def check_rows(rows: int) -> None:
    """Refuse a flag of duplicates over more rows than `MAX_ROWS`.

    Raises
    ------
    ValueError
        ``A flag of duplicates takes at most 4,294,967,295 rows (<rows>
        rows).``
    """
    if rows > MAX_ROWS:
        raise ValueError(f"A flag of duplicates takes at most {MAX_ROWS:,} rows ({rows:,} rows).")
