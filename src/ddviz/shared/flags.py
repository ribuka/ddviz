"""The flag columns: a column cut by one condition, named and valued by it, and the keys of the parts of every flag (Issue #387, #403, #404, #464, #538, #680).

A flag column holds, per row, a text for the rows the condition holds of
(``>= 10``) and another for the others (``< 10``), and null where the value
is null or NaN. A numeric or temporal column is cut by a threshold
(`THRESHOLD_OPS`) or a range with both ends in (`RANGE_OP`); a categorical
one by a value it equals or not, or keywords it contains (`TEXT_OPS`). A
temporal value is the column's number (`ddviz.compute.temporal.as_number`:
milliseconds, seconds for a duration). The default name is
``<column>_<op>_<v>`` (``Temperature_ge_10``), the default texts the
condition and its opposite; the page writes them alike (``flagtexts.js``).
The parts of each kind of flag are named by its definition and the parts it
reads (`flag_part_key`, `expression_part_key`, `selection_part_key`,
`duplicate_part_key`, `filter_part_key`), and so are the parts of a column
transformed (`transform_part_key`, Issue #632). A flag of a card of the
local filter is named by its condition (`filter_flag_name`, Issue #680).
"""

from __future__ import annotations

import json

from ddviz.shared.temporal import DATE_KINDS, text

# Per threshold operator, the sign of the rows the condition holds of and
# that of the others; ASCII, so that the lower side (``<`` or ``<=``) sorts
# first.
THRESHOLD_OPS: dict[str, tuple[str, str]] = {
    "gt": (">", "<="),
    "ge": (">=", "<"),
    "lt": ("<", ">="),
    "le": ("<=", ">"),
}
# The operator of a range, both ends in.
RANGE_OP = "between"
# Per operator of a categorical column, the words of either side.
TEXT_OPS: dict[str, tuple[str, str]] = {
    "eq": ("=", "!="),
    "ne": ("!=", "="),
    "contains": ("contains", "not contains"),
}
# The operators of a numeric or temporal column, and every operator.
NUMBER_OPS = (*THRESHOLD_OPS, RANGE_OP)
OPS = (*NUMBER_OPS, *TEXT_OPS)


def value_text(value: float) -> str:
    """Return how a number is written in a flag's name and values.

    Parameters
    ----------
    value : float
        The number, finite.

    Returns
    -------
    str
        Python's ``repr`` of it as a float without a trailing ``.0``: ``10``
        for 10 and 10.0, ``10.5``, ``1e-05``, ``1e+16``, ``-0``.
    """
    text = repr(float(value))
    return text.removesuffix(".0")


def _short_clock(clock: str) -> str:
    """Return a time of day ``HH:MM:SS.ffffff`` without trailing zeros of its fraction, then without zero seconds."""
    hms, _, fraction = clock.partition(".")
    fraction = fraction.rstrip("0")
    if fraction:
        return f"{hms}.{fraction}"
    return hms.removesuffix(":00")


def bound_text(value: float, temporal: str | None) -> str:
    """Return how a threshold or an end of a range of a column is written.

    Parameters
    ----------
    value : float
        The value, as the column's number.
    temporal : str or None
        The column's kind (`ddviz.shared.temporal.KINDS`), None for a
        numeric one.

    Returns
    -------
    str
        A datetime, date or time as shown (`ddviz.shared.temporal.text`)
        without the zeros at its end: ``2026-10-31 15:00``, ``2026-10-31``
        (a datetime at midnight, or a date), ``15:00:30.5``. Another value,
        or a date out of range, as `value_text` writes it.
    """
    if temporal not in DATE_KINDS:
        return value_text(value)
    shown = text(temporal, value)
    if shown is None:
        return value_text(value)
    if temporal == "date":
        return shown
    day, _, clock = shown.rpartition(" ")
    clock = _short_clock(clock)
    if not day:
        return clock
    return day if clock == "00:00" else f"{day} {clock}"


def _range_text(value: tuple[float, float], temporal: str | None) -> str:
    """Return a range as ``[lo, hi]``."""
    lo, hi = value
    return f"[{bound_text(lo, temporal)}, {bound_text(hi, temporal)}]"


def flag_texts(op: str, value: float | tuple[float, float] | str, temporal: str | None = None) -> tuple[str, str]:
    """Return the default values of a flag: that of the rows the condition holds of and that of the others.

    Parameters
    ----------
    op : str
        The operator (`OPS`).
    value : float or tuple of float or str
        The threshold, the range or the text.
    temporal : str or None, optional
        The kind of a temporal column.

    Returns
    -------
    tuple of str
        ``>= 10`` and ``< 10``; ``in [1, 10]`` and ``not in [1, 10]``;
        ``= Tokyo`` and ``!= Tokyo``; ``contains abc`` and
        ``not contains abc``. Without white space at either end.
    """
    if op == RANGE_OP:
        shown = _range_text(value, temporal)
        return f"in {shown}", f"not in {shown}"
    if op in TEXT_OPS:
        held, other = TEXT_OPS[op]
        shown = value
    else:
        held, other = THRESHOLD_OPS[op]
        shown = bound_text(value, temporal)
    return f"{held} {shown}".strip(), f"{other} {shown}".strip()


def flag_name(column: str, op: str, value: float | tuple[float, float] | str, temporal: str | None = None) -> str:
    """Return the default name of a flag, before a clash moves it.

    ``Temperature_ge_10``, ``at_ge_2026-10-31 15:00``, ``x_between_1_10``,
    ``city_eq_Tokyo``.
    """
    if op == RANGE_OP:
        assert isinstance(value, tuple)
        lo, hi = value
        return f"{column}_{op}_{bound_text(lo, temporal)}_{bound_text(hi, temporal)}"
    shown = value if op in TEXT_OPS else bound_text(value, temporal)
    return f"{column}_{op}_{shown}"


def definition_text(op: str, value: float | tuple[float, float] | str) -> str:
    """Return the operator and the value of a flag as text that tells two definitions apart.

    A number is written by `value_text` (``10`` and ``10.0`` alike, every
    digit kept), a range as its two ends, a text as JSON.
    """
    if op == RANGE_OP:
        assert isinstance(value, tuple)
        lo, hi = value
        shown = f"{value_text(lo)},{value_text(hi)}"
    elif op in TEXT_OPS:
        shown = json.dumps(value)
    else:
        shown = value_text(value)
    return f"{op}:{shown}"


def flag_part_key(
    column: str,
    source_key: str,
    op: str,
    value: float | tuple[float, float] | str,
    labels: tuple[str, str],
) -> str:
    """Return what names the parts of a flag column besides its name (`ddviz.shared.cache.ColumnCache.parts`).

    Parameters
    ----------
    column : str
        The column it cuts.
    source_key : str
        What names the parts of that column besides its name.
    op : str
        The operator (`OPS`).
    value : float or tuple of float or str
        The threshold, the range or the text.
    labels : tuple of str
        Its values.

    Returns
    -------
    str
        The key: a flag of the same definition takes the same parts.
    """
    return f"String\0flag:{column}\0{definition_text(op, value)}\0{json.dumps(list(labels))}\0{source_key}"


def expression_part_key(expr: str, dtype: str, source_keys: list[str]) -> str:
    """Return what names the parts of a flag by expression besides its name (Issue #404).

    Parameters
    ----------
    expr : str
        The expression as written, white space at either end aside.
    dtype : str
        The type of its values (`ddviz.compute.polarsexpr.kept_type`, Issue
        #534): parts of another type are not taken.
    source_keys : list of str
        What names the parts of each column it reads besides their names,
        in the order first read.

    Returns
    -------
    str
        The key: a flag of the same expression over the same parts takes the same parts.
    """
    return f"{dtype}\0expression:{json.dumps(expr.strip())}\0{json.dumps(source_keys)}"


def transform_part_key(expr: str, dtype: str, source_keys: list[str]) -> str:
    """Return what names the parts of a column transformed besides its name (Issue #632).

    Parameters
    ----------
    expr : str
        The expression as written, white space at either end aside.
    dtype : str
        The type of its values, that of the expression's result: parts of
        another type are not taken.
    source_keys : list of str
        What names the parts of each column it reads besides their names,
        in the order first read; those of the column transformed as the
        transformations before left it.

    Returns
    -------
    str
        The key: the same expression over the same parts takes the same
        parts, and the column transformed again takes others.
    """
    return f"{dtype}\0transform:{json.dumps(expr.strip())}\0{json.dumps(source_keys)}"


def selection_part_key(base: str, steps: list[tuple[str, dict, dict[str, str]]]) -> str:
    """Return what names the parts of a flag of the selected rows besides its name (Issue #464).

    Parameters
    ----------
    base : str
        The value of the rows no step paints.
    steps : list of tuple
        Per step, in order: the value it paints, the spec of its selection
        layer (``files`` the names of the columns it reads) and what named
        the parts of each of those columns besides their names when it was
        painted; the flag itself, which a later step may read, is named by
        the steps before.

    Returns
    -------
    str
        The key: a flag painted alike over the same parts takes the same
        parts, and painting it again makes another key.
    """
    painted = [[label, spec, keys] for label, spec, keys in steps]
    return f"String\0selection:{json.dumps(base)}\0{json.dumps(painted, sort_keys=True)}"


def duplicate_part_key(labels: tuple[str, str], sources: list[tuple[str, str]]) -> str:
    """Return what names the parts of a flag of duplicates besides its name (Issue #538).

    Parameters
    ----------
    labels : tuple of str
        The value of the rows duplicated, then that of the others.
    sources : list of tuple of str
        Per column chosen, in the order chosen, its name and what names its
        parts besides its name: the key of a column of the files is its type
        alone, which two columns may share.

    Returns
    -------
    str
        The key: a flag of the same values over the same columns and parts
        takes the same parts.
    """
    return f"String\0duplicate:{json.dumps(list(labels))}\0{json.dumps([list(s) for s in sources])}"


# A flag of a card of the local filter names its levels while they are at
# most this many (``city_in_Osaka_Tokyo``), else counts them
# (``city_in_12_levels``; Issue #680).
NAMED_LEVELS = 3
# The default name of a flag of a filter by an expression.
EXPRESSION_FILTER_NAME = "expr_filter"


def filter_flag_name(condition: dict, temporal: str | None) -> str:
    """Return the default name of a flag of a card of the local filter, before a clash moves it (Issue #680).

    Parameters
    ----------
    condition : dict
        The card's condition as the page sends it
        (`ddviz.server.plan.parse_filters`): ``{"column", "levels" |
        "range" | "contains", "nulls"}``, or ``{"expr"}``.
    temporal : str or None
        The kind of the column of a range (`ddviz.shared.temporal.KINDS`),
        None for a number: how its ends are written (`bound_text`).

    Returns
    -------
    str
        ``city_in_Osaka_Tokyo`` (the levels in the order sent, at most
        `NAMED_LEVELS`), ``city_in_12_levels``, ``x_between_0_10``,
        ``id_contains_abc``, each with ``_or_null`` when the missing rows
        pass too; ``city_is_null`` for the missing rows alone,
        ``x_not_null`` for the rows that are not missing;
        `EXPRESSION_FILTER_NAME` for an expression.
    """
    if "expr" in condition:
        return EXPRESSION_FILTER_NAME
    column, nulls = condition["column"], condition.get("nulls", False)
    levels = condition.get("levels") or None
    if condition.get("range") is not None:
        lo, hi = condition["range"]
        shown = f"{column}_{RANGE_OP}_{bound_text(lo, temporal)}_{bound_text(hi, temporal)}"
    elif condition.get("contains") is not None:
        shown = f"{column}_contains_{condition['contains']}"
    elif levels is not None:
        named = "_".join(levels) if len(levels) <= NAMED_LEVELS else f"{len(levels)}_levels"
        shown = f"{column}_in_{named}"
    else:
        return f"{column}_is_null" if nulls else f"{column}_not_null"
    return f"{shown}_or_null" if nulls else shown


def filter_text(condition: dict) -> str:
    """Return a condition of the local filter as the page sends it, as text that tells two conditions apart (Issue #680).

    JSON with its keys sorted, and the levels as a set, sorted: their order
    does not tell two conditions apart.
    """
    if condition.get("levels") is not None:
        condition = {**condition, "levels": sorted(set(condition["levels"]))}
    return json.dumps(condition, sort_keys=True)


def filter_part_key(condition: dict, labels: tuple[str, str], source_keys: list[str]) -> str:
    """Return what names the parts of a flag of a card of the local filter besides its name (Issue #680).

    Parameters
    ----------
    condition : dict
        The condition as the page sends it (`filter_text`).
    labels : tuple of str
        The value of the rows the condition keeps, then that of the others.
    source_keys : list of str
        What names the parts of each column it reads besides their names,
        in the order first read.

    Returns
    -------
    str
        The key: a flag of the same condition and values over the same parts
        takes the same parts.
    """
    return f"String\0filter:{filter_text(condition)}\0{json.dumps(list(labels))}\0{json.dumps(source_keys)}"
