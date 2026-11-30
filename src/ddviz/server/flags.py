"""The flag columns of the input: what defines one, the checks of a new one and its name (Issue #387, #403).

A flag column cuts a column of the input (or one a join added) by one
condition (`ddviz.shared.flags`): a numeric or temporal column by a
threshold or a range, a categorical one by a value or keywords. Its values
and its name are those given, or by default the condition's
(`flag_texts`) and the first free one of ``<column>_<op>_<v>``, ``..._2``,
``..._3`` among every column, as a join names the columns it adds
(`ddviz.shared.joined.free_name`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from fastapi import HTTPException

from ddviz.shared.flags import (
    NUMBER_OPS,
    OPS,
    RANGE_OP,
    TEXT_OPS,
    definition_text,
    flag_name,
    flag_texts,
)
from ddviz.shared.joined import free_name
from ddviz.shared.keywords import keywords


@dataclass(frozen=True)
class Flag:
    """A flag column, as ``POST /api/flags`` made it.

    Attributes
    ----------
    column : str
        The column it cuts.
    op : str
        The operator (`ddviz.shared.flags.OPS`).
    value : float or tuple of float or str
        The threshold (finite), the range ``(lo, hi)`` or the text; a
        temporal column's as its number.
    labels : tuple of str
        The value of the rows the condition holds of, then that of the
        others.
    name : str
        Its name.
    """

    column: str
    op: str
    value: float | tuple[float, float] | str
    labels: tuple[str, str]
    name: str

    def same(self, other: Flag) -> bool:
        """Return whether `other` has its definition: the column, the condition as written (`definition_text`) and the values."""
        return (self.column, definition_text(self.op, self.value), self.labels) == (
            other.column,
            definition_text(other.op, other.value),
            other.labels,
        )

    def definition(self) -> dict:
        """Return ``{"column", "op", "value", "labels"}``, a range and the values as lists."""
        value = list(self.value) if isinstance(self.value, tuple) else self.value
        return {"column": self.column, "op": self.op, "value": value, "labels": list(self.labels)}


def _finite(value: object, refused: HTTPException) -> float:
    """Return a number sent as a float, refusing a bool, another type and a value that is not finite."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise refused
    try:
        number = float(value)
    except OverflowError as error:
        raise refused from error
    if not math.isfinite(number):
        raise refused
    return number


def _number_value(op: str, value: object) -> float | tuple[float, float]:
    """Return the threshold of a numeric or temporal column, or its range ``(lo, hi)`` with ``lo <= hi``."""
    if op != RANGE_OP:
        return _finite(value, HTTPException(400, "値は有限な数にしてください"))
    refused = HTTPException(400, "範囲は [下限, 上限] にしてください")
    if not isinstance(value, list | tuple) or len(value) != 2:
        raise refused
    lo, hi = (_finite(v, refused) for v in value)
    if lo > hi:
        raise refused
    return lo, hi


def _text_value(op: str, value: object) -> str:
    """Return the text of a categorical column's condition: any string to compare with, or keywords to contain."""
    if op == "contains":
        if not isinstance(value, str) or not keywords(value):
            raise HTTPException(400, "含む文字を入れてください")
    elif not isinstance(value, str):
        raise HTTPException(400, "値は文字列にしてください")
    return value


def check_condition(
    column: str, op: str, value: object, schema: dict[str, dict]
) -> tuple[float | tuple[float, float] | str, str | None]:
    """Return the value of a new flag's condition and the kind of its column, refusing a condition that cannot be made.

    Parameters
    ----------
    column : str
        The column to cut.
    op : str
        The operator.
    value : object
        The threshold, the range or the text as sent.
    schema : dict of str to dict
        Every column of the input by name (`ddviz.server.source.Source.schema`).

    Returns
    -------
    tuple
        The value (`Flag.value`), and the column's temporal kind (None for
        a numeric or categorical one).

    Raises
    ------
    fastapi.HTTPException
        400 for a column the input lacks, a flag column, an unknown
        operator, one the column's kind does not take, and a value of the
        wrong shape.
    """
    found = schema.get(column)
    if found is None:
        raise HTTPException(400, f"列がありません：{column}")
    if found["flag"]:
        raise HTTPException(400, f"フラグ列は対象外です：{column}")
    if op not in OPS:
        raise HTTPException(400, f"知らない演算子です：{op}")
    if op not in (NUMBER_OPS if found["numeric"] else TEXT_OPS):
        raise HTTPException(400, f"この列では使えない演算子です：{op}")
    if found["numeric"]:
        return _number_value(op, value), found["temporal"]
    return _text_value(op, value), None


def check_labels(labels: object, default: tuple[str, str]) -> tuple[str, str]:
    """Return the values of a new flag: those sent without white space at either end, or `default` for None.

    Raises
    ------
    fastapi.HTTPException
        400 for anything but two strings, an empty one, and two alike.
    """
    if labels is None:
        return default
    if not isinstance(labels, list | tuple) or len(labels) != 2 or not all(isinstance(t, str) for t in labels):
        raise HTTPException(400, "値の文字は 2 つの文字列にしてください")
    held, other = (t.strip() for t in labels)
    if not held or not other:
        raise HTTPException(400, "値の文字を入れてください")
    if held == other:
        raise HTTPException(400, "両側の値の文字を変えてください")
    return held, other


def _column_name(name: str | None, default: str, taken: set[str]) -> str:
    """Return the name of a new flag: `name` as given, or the first free one of `default` when it is None or blank.

    A name is kept as given, white space included, so that a default name
    saved (``city_eq_Tokyo `` of the text ``Tokyo ``) and sent back by the
    file of the drawing settings names the flag alike.

    Raises
    ------
    fastapi.HTTPException
        400 for a name starting with NUL and one a column has.
    """
    if name is None or not name.strip():
        return free_name(default, default, taken)
    if name.startswith("\0"):
        raise HTTPException(400, f"使えない列名です：{name}")
    if name in taken:
        raise HTTPException(400, f"既にある列名です：{name}")
    return name


def new_flag(
    condition: tuple[str, str, float | tuple[float, float] | str],
    temporal: str | None,
    labels: object,
    name: str | None,
    flags: list[Flag],
    taken: list[str],
) -> Flag:
    """Return a new flag named apart from every column, refusing one of the definition of another.

    Parameters
    ----------
    condition : tuple
        The column, the operator and the value, checked (`check_condition`).
    temporal : str or None
        The column's temporal kind.
    labels : object
        The values as sent (`check_labels`); None for the default.
    name : str or None
        The name as sent; None or blank for the default.
    flags : list of Flag
        The flags already made.
    taken : list of str
        Every column of the input, those of a join and the flags included.

    Returns
    -------
    Flag
        The flag.

    Raises
    ------
    fastapi.HTTPException
        400 when a flag of the same definition is there, and as
        `check_labels` and the name refuse.
    """
    column, op, value = condition
    chosen = check_labels(labels, flag_texts(op, value, temporal))
    flag = Flag(column, op, value, chosen, "")
    for other in flags:
        if other.same(flag):
            raise HTTPException(400, f"同じフラグがあります：{other.name}")
    named = _column_name(name, flag_name(column, op, value, temporal), set(taken))
    return Flag(column, op, value, chosen, named)
