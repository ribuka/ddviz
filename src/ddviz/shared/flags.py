"""The flag columns: a numeric column cut by a threshold, named and valued by the condition (Issue #387).

A flag column holds, per row, the condition that holds of the row's value
(``>= 10``) or its opposite (``< 10``), and null where the value is null or
NaN. Its name is ``<column>_<op>_<v>`` (``Temperature_ge_10``); `v` is
written alike in both (`value_text`), and so is the page's preview
(``flagValueText`` of ``static/js/flagdialog.js``).
"""

from __future__ import annotations

# Per operator, the sign of the rows the condition holds of and that of
# the others; ASCII, so that the lower side (``<`` or ``<=``) sorts first.
OPS: dict[str, tuple[str, str]] = {
    "gt": (">", "<="),
    "ge": (">=", "<"),
    "lt": ("<", ">="),
    "le": ("<=", ">"),
}


def value_text(value: float) -> str:
    """Return how a threshold is written in a flag's name and values.

    Parameters
    ----------
    value : float
        The threshold, finite.

    Returns
    -------
    str
        Python's ``repr`` of it as a float without a trailing ``.0``: ``10``
        for 10 and 10.0, ``10.5``, ``1e-05``, ``1e+16``; ``0`` for -0.0.
    """
    # -0.0 is 0.0: JSON, which the page sends it in, has no -0.
    text = repr(float(value) + 0.0)
    return text.removesuffix(".0")


def flag_name(column: str, op: str, value: float) -> str:
    """Return the name of the flag of `column` by `op` and `value`, before a clash moves it (``Temperature_ge_10``)."""
    return f"{column}_{op}_{value_text(value)}"


def flag_texts(op: str, value: float) -> tuple[str, str]:
    """Return the values of a flag: that of the rows the condition holds of (``>= 10``) and that of the others (``< 10``)."""
    held, other = OPS[op]
    text = value_text(value)
    return f"{held} {text}", f"{other} {text}"


def flag_part_key(column: str, source_key: str, op: str, value: float) -> str:
    """Return what names the parts of a flag column besides its name (`ddviz.shared.cache.ColumnCache.parts`).

    Parameters
    ----------
    column : str
        The column it cuts.
    source_key : str
        What names the parts of that column besides its name.
    op : str
        The operator (`OPS`).
    value : float
        The threshold.

    Returns
    -------
    str
        The key: a flag of the same definition takes the same parts.
    """
    return f"String\0flag:{column}\0{op}:{value_text(value)}\0{source_key}"
