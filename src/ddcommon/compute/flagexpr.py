"""The polars expression of an expression text checked, and the type its values keep (`ddcommon.shared.flagexpr`).

ddviz's flags by expression (Issue #404) and filters by expression (Issue
#633), and the Viewer's columns by expression, build their values here. The
expression is built by walking the
tree `check_expression` allowed, calling the functions and methods it names
on ``polars``: no text is evaluated. A float column a flag reads takes NaN for
null first (`typed`), as ddviz's other flags and filter do. A result that is a number
or temporal keeps its type; any other is cast to a string (`kept_type`,
Issue #534).
"""

from __future__ import annotations

import ast
import copy
import operator
from collections.abc import Callable, Mapping

import polars as pl

from ddcommon.compute.temporal import temporal_kind
from ddcommon.shared.flagexpr import check_expression

_BINARY: dict[type, Callable] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
}
_UNARY: dict[type, Callable] = {ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Invert: operator.invert}
_COMPARE: dict[type, Callable] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def _value(node: ast.expr) -> object:
    """Return the value of a node of a tree `check_expression` allowed."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.List | ast.Tuple):
        return [_value(item) for item in node.elts]
    if isinstance(node, ast.Dict):
        return {_value(k): _value(v) for k, v in zip(node.keys, node.values, strict=True)}
    if isinstance(node, ast.Name):
        # The allow list leaves ``pl`` alone.
        return pl
    if isinstance(node, ast.Attribute):
        return getattr(_value(node.value), node.attr)
    if isinstance(node, ast.Call):
        return _call(node)
    if isinstance(node, ast.BinOp):
        return _BINARY[type(node.op)](_value(node.left), _value(node.right))
    if isinstance(node, ast.UnaryOp):
        return _UNARY[type(node.op)](_value(node.operand))
    if isinstance(node, ast.Compare):
        return _COMPARE[type(node.ops[0])](_value(node.left), _value(node.comparators[0]))
    raise TypeError(type(node).__name__)


def _call(node: ast.Call) -> object:
    """Return the value of a call of a tree `check_expression` allowed.

    ``list.get`` (written only right after ``str.split``) takes a piece
    the split lacks as null: polars raises by default (Issue #444).
    """
    keywords = {k.arg: _value(k.value) for k in node.keywords}
    func = node.func
    if func.attr == "get" and isinstance(func.value, ast.Attribute) and func.value.attr == "list":
        keywords["null_on_oob"] = True
    # The checked tree calls only methods of polars, which the values do not type.
    return _value(func)(*(_value(a) for a in node.args), **keywords)  # ty: ignore[not-callable]


class _Renamed(ast.NodeTransformer):
    """Puts in each ``pl.col("<column>")`` of a checked tree the name its column has in the frame read."""

    def __init__(self, names: Mapping[str, str]) -> None:
        self.names = names

    def visit_Call(self, node: ast.Call) -> ast.Call:
        """Return the call, its column renamed when it is ``pl.col``; the allow list gives that one argument, a constant text."""
        self.generic_visit(node)
        func = node.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.attr == "col":
            column = node.args[0]
            if isinstance(column, ast.Constant) and column.value in self.names:
                node.args = [ast.Constant(self.names[column.value])]
        return node


def flag_expression(text: str, names: Mapping[str, str] | None = None) -> tuple[pl.Expr, list[str]]:
    """Return the values of an expression (a flag by expression of ddviz, a column by expression of the Viewer), of the type polars gives them, with the columns it reads.

    Parameters
    ----------
    text : str
        The expression as written; checked again here.
    names : mapping of str to str, optional
        The name a column it reads has in the frame it is evaluated over,
        for a column read under another name (ddviz's expression filter
        reads its columns as they are, beside their numbers: Issue #633);
        a column not in it is read by its own name.

    Returns
    -------
    tuple
        The expression, not cast (`kept_type`), and the columns its
        ``pl.col`` read, by their own names.
    """
    checked = check_expression(text)
    tree = _Renamed(names).visit(copy.deepcopy(checked.tree)) if names else checked.tree
    found = _value(tree)
    values = found if isinstance(found, pl.Expr) else pl.lit(found)
    return values, checked.columns


def kept_type(dtype: pl.DataType) -> pl.DataType:
    """Return the type the values of an expression keep of a result of type `dtype` (Issue #534).

    As ddviz lists the columns of its input (``ddviz.compute.temporal.listed_type``):
    a number or a temporal type stays as it is, its unit and time zone
    included; any other (a string, a Boolean as ``true`` and ``false``,
    null) becomes a string, of the categorical columns.

    Parameters
    ----------
    dtype : polars.DataType
        The type of the result.

    Returns
    -------
    polars.DataType
        `dtype` itself, or ``pl.String``.
    """
    return dtype if dtype.is_numeric() or temporal_kind(dtype) is not None else pl.String


def typed(frame: pl.LazyFrame, values: pl.Expr, name: str) -> pl.LazyFrame:
    """Return the values of an expression over `frame`, its float columns' NaN taken for null, as the column `name` of the type it keeps (`kept_type`)."""
    found = _without_nan(frame).select(values.alias(name))
    return found.cast({name: kept_type(found.collect_schema()[name])})


def _without_nan(frame: pl.LazyFrame) -> pl.LazyFrame:
    """Return `frame` with NaN taken for null in its float columns."""
    schema = frame.collect_schema()
    floats = [name for name, dtype in schema.items() if dtype.is_float()]
    return frame.with_columns(pl.col(c).fill_nan(None) for c in floats) if floats else frame


def first_paragraph(error: Exception) -> str:
    """Return the first paragraph of an error's message (polars adds hints after a blank line)."""
    return str(error).split("\n\n")[0].strip() or type(error).__name__
