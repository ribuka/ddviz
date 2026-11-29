"""The flag columns of the input: what defines one, the checks of a new one and its name (Issue #387).

A flag column cuts a numeric column of the input (or one a join added) by
a threshold (`ddviz.shared.flags`). Its name is the first free one of
``<column>_<op>_<v>``, ``..._2``, ``..._3`` among every column, as a join
names the columns it adds (`ddviz.shared.joined.free_name`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from fastapi import HTTPException

from ddviz.shared.flags import OPS, flag_name, value_text
from ddviz.shared.joined import free_name


@dataclass(frozen=True)
class Flag:
    """A flag column, as ``POST /api/flags`` made it.

    Attributes
    ----------
    column : str
        The numeric column it cuts.
    op : str
        The operator (`ddviz.shared.flags.OPS`).
    value : float
        The threshold, finite.
    name : str
        Its name.
    """

    column: str
    op: str
    value: float
    name: str

    def same(self, column: str, op: str, value: float) -> bool:
        """Return whether it is the flag of `column` by `op` and `value`, the threshold as written (`value_text`)."""
        return (self.column, self.op, value_text(self.value)) == (column, op, value_text(value))


def check_flag(column: str, op: str, value: object, schema: dict[str, dict]) -> float:
    """Return the threshold of a new flag as a float, refusing a flag that cannot be made.

    Parameters
    ----------
    column : str
        The column to cut.
    op : str
        The operator.
    value : object
        The threshold as sent.
    schema : dict of str to dict
        Every column of the input by name (`ddviz.server.source.Source.schema`).

    Returns
    -------
    float
        The threshold.

    Raises
    ------
    fastapi.HTTPException
        400 for a column the input lacks, one neither an integer nor a
        float (temporal, categorical or a flag), an unknown operator, and
        a threshold that is a bool, not a number, or not finite.
    """
    found = schema.get(column)
    if found is None:
        raise HTTPException(400, f"列がありません：{column}")
    if not found["numeric"] or found["temporal"] is not None or found["flag"]:
        raise HTTPException(400, f"数値の列ではありません：{column}")
    if op not in OPS:
        raise HTTPException(400, f"知らない演算子です：{op}")
    refused = HTTPException(400, "値は有限な数にしてください")
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise refused
    try:
        number = float(value)
    except OverflowError as error:
        raise refused from error
    if not math.isfinite(number):
        raise refused
    return number


def new_flag(column: str, op: str, value: float, flags: list[Flag], taken: list[str]) -> Flag:
    """Return a new flag named apart from every column, refusing one of the definition of another.

    Parameters
    ----------
    column, op, value
        Its definition, checked (`check_flag`).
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
        400 when a flag of the same definition is there.
    """
    for flag in flags:
        if flag.same(column, op, value):
            raise HTTPException(400, f"同じフラグがあります：{flag.name}")
    base = flag_name(column, op, value)
    return Flag(column, op, value, free_name(base, base, set(taken)))
