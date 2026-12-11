"""Conditions of the local filter as polars expressions."""

from __future__ import annotations

import polars as pl

from ddcommon.compute.flagexpr import flag_expression
from ddviz.compute.missing import is_missing
from ddviz.shared.keywords import keywords
from ddviz.shared.scatter import ExpressionFilter, Filter, LocalFilter, as_read


def filter_conditions(filters: list[LocalFilter]) -> list[pl.Expr]:
    """Return the conditions a row must meet to pass the local filter.

    Parameters
    ----------
    filters : list of LocalFilter
        Conditions of the filter: one per column, and by expressions.

    Returns
    -------
    list of polars.Expr
        One condition per filter, never null, over a scan of its columns
        (`ddviz.shared.scatter.filter_reads`). That of a column: the
        condition on the values (if any) or, with `Filter.nulls`, a missing
        value; without it, the condition on the values and a value that is
        not missing. That of an expression: its result, null taken for
        false.
    """
    return [
        expression_condition(f) if isinstance(f, ExpressionFilter) else column_condition(f)
        for f in filters
    ]


def column_condition(f: Filter) -> pl.Expr:
    """Return the condition of a filter on one column (`filter_conditions`)."""
    column = pl.col(f.column)
    missing = is_missing(f.column, f.numeric)
    if f.range is not None:
        values = column.cast(pl.Float64).is_between(*f.range)
    elif f.contains is not None:
        values = contains_keywords(column, f.contains)
    elif f.levels is not None:
        values = column.cast(pl.String).is_in(f.levels)
    else:
        return missing if f.nulls else ~missing
    return values | missing if f.nulls else values & ~missing


def expression_condition(f: ExpressionFilter) -> pl.Expr:
    """Return the condition of a filter by an expression (`filter_conditions`): its result over its columns' values as they are (`ddviz.shared.scatter.as_read`), null taken for false."""
    values, _ = flag_expression(f.expr, {c: as_read(c) for c in f.columns})
    return values.fill_null(False)


def contains_keywords(column: pl.Expr, text: str) -> pl.Expr:
    """Return whether a value, as text, contains every keyword of `text`, ignoring case.

    Parameters
    ----------
    column : polars.Expr
        The values.
    text : str
        The keywords, split at whitespace (`ddviz.shared.keywords.keywords`).

    Returns
    -------
    polars.Expr
        Whether the value cast to a lowercase string contains each keyword,
        lowercased, as literal text.
    """
    lowered = column.cast(pl.String).str.to_lowercase()
    return pl.all_horizontal(lowered.str.contains(w, literal=True) for w in keywords(text))

