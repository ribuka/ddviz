"""The columns transformed: a column of the input or of a join whose values an expression replaces, and the checks of a new one and of its removal (Issue #632).

A transformation holds the values of one polars expression over columns of
the input (`ddviz.shared.flagexpr`, as a flag by expression reads them,
and the column itself) in place of the column's: the column keeps its name
and place, and every reader of it (plots, the tables, the filter, the
saves) reads the values of its last transformation. A column may be
transformed again: the new expression reads the values the one before left.
Removed (`Restore column`), the column holds the values before it again.

A column is transformed, or its last transformation removed, only while no
flag column and no transformation of another column reads it
(`readers_refusal`): each reads the column as it is now, so that its parts
are written alike whenever they are needed again, and so that the order
the file of the drawing settings makes them again in gives the same values.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from fastapi import HTTPException

from ddviz.server.flags import DuplicateFlag, ExpressionFlag, Flag, SelectionFlag
from ddviz.shared.flagexpr import ExpressionError, check_expression, close_name
from ddviz.shared.scatter import PSEUDO_COLUMNS


@dataclass(frozen=True, eq=False)
class Transform:
    """A transformation of a column, as ``POST /api/transforms`` made it.

    Attributes
    ----------
    column : str
        The column transformed.
    expr : str
        The expression as written (`ddviz.shared.flagexpr`).
    columns : tuple of str
        The columns it reads, in the order first written; the column itself
        among them is read as the transformations before left it.
    dtype, numeric, temporal
        The type of its values as the schema lists it: that of the
        expression's result, as the check of its types found it (`typed`).
    """

    column: str
    expr: str
    columns: tuple[str, ...]
    dtype: str = "Null"
    numeric: bool = False
    temporal: str | None = None

    def definition(self) -> dict:
        """Return ``{"kind": "transform", "column", "expr"}``."""
        return {"kind": "transform", "column": self.column, "expr": self.expr}

    def typed(self, found: dict) -> Transform:
        """Return the transformation with the type of its values the check of its types answered (``{"dtype", "numeric", "temporal"}``)."""
        return replace(self, dtype=found["dtype"], numeric=found["numeric"], temporal=found["temporal"])


Made = Flag | ExpressionFlag | SelectionFlag | DuplicateFlag | Transform


def reads(item: Made) -> set[str]:
    """Return the columns a flag column or a transformation reads.

    A flag of the selected rows reads the columns of the specs of its
    steps, and those the flags its steps read (`ddviz.server.flags.SelectionStep.refs`)
    read: they are written again from them once gone.
    """
    if isinstance(item, SelectionFlag):
        found: set[str] = set()
        for step in item.steps:
            found.update(c for c in step.spec["files"] if c not in PSEUDO_COLUMNS)
            for ref in step.refs.values():
                found.update(reads(ref))
        return found
    return set(item.columns)


def _reader_text(item: Made, column: str) -> str:
    """Return what is told of a flag column or a transformation of another column that reads `column`."""
    if isinstance(item, Transform):
        return f"The transform of {item.column} reads {column}. Restore {item.column} with Restore column first"
    return f"Flag column {item.name} reads {column}. Delete the flag column first"


def readers_refusal(column: str, made: list[Made]) -> str | None:
    """Return why `column` may be neither transformed nor restored now, or None when it may.

    Parameters
    ----------
    column : str
        The column.
    made : list
        The flag columns and the transformations, in the order made.

    Returns
    -------
    str or None
        What reads it (`_reader_text`): the first flag column or
        transformation of another column that reads it.
    """
    for item in made:
        if isinstance(item, Transform) and item.column == column:
            continue
        if column in reads(item):
            return _reader_text(item, column)
    return None


def read_transform(column: str, expr: str, schema: dict[str, dict], made: list[Made]) -> Transform:
    """Return a new transformation of `column`, refusing a column or an expression that cannot make one; its types are not checked here.

    Parameters
    ----------
    column : str
        The column to transform.
    expr : str
        The expression as written.
    schema : dict of str to dict
        Every column of the input by name (`ddviz.server.source.Source.schema`).
    made : list
        The flag columns and the transformations, in the order made.

    Returns
    -------
    Transform
        The transformation.

    Raises
    ------
    ddviz.shared.flagexpr.ExpressionError
        For a column the input lacks or a flag column to transform, one a
        flag column or a transformation of another column reads
        (`readers_refusal`), all with no place; as `check_expression`
        refuses; for a column the input lacks or a flag column the
        expression reads (at its ``pl.col``).
    """
    found = schema.get(column)
    if found is None:
        raise ExpressionError(f"Column {column} does not exist")
    if found["flag"]:
        raise ExpressionError(f"Flag column {column} cannot be transformed")
    refusal = readers_refusal(column, made)
    if refusal is not None:
        raise ExpressionError(f"{column} cannot be transformed: {refusal}")
    checked = check_expression(expr)
    for read in checked.columns:
        held = schema.get(read)
        if held is None:
            meant = close_name(read, (c for c, f in schema.items() if not f["flag"]))
            hint = f' (did you mean "{meant}"?)' if meant else ""
            raise ExpressionError(f"Column {read} does not exist{hint}", *checked.places[read])
        if held["flag"]:
            raise ExpressionError(f"Flag column {read} cannot be read in an expression. Write it with the original columns", *checked.places[read])
    return Transform(column, expr, tuple(checked.columns))


def check_restore(column: str, made: list[Made]) -> Transform:
    """Return the last transformation of `column`, which `Restore column` removes.

    Raises
    ------
    fastapi.HTTPException
        400 ``Not a transformed column: <column>`` for a column not
        transformed, and ``<column> cannot be restored: <what reads it>`` while a
        flag column or a transformation of another column reads it
        (`readers_refusal`).
    """
    last = next((t for t in reversed(made) if isinstance(t, Transform) and t.column == column), None)
    if last is None:
        raise HTTPException(400, f"Not a transformed column: {column}")
    refusal = readers_refusal(column, made)
    if refusal is not None:
        raise HTTPException(400, f"{column} cannot be restored: {refusal}")
    return last
