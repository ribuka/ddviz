"""The flag columns by expression: the polars expression of a text checked, the check of its types, and its parts (`ddviz.shared.flagexpr`, Issue #404).

The expression is built by walking the tree `check_expression` allowed,
calling the functions and methods it names on ``polars``: no text is
evaluated. A float column it reads takes NaN for null first, as the other
flags and the filter do; the result is cast to a string.
"""

from __future__ import annotations

import ast
import operator
from collections.abc import Callable
from pathlib import Path

import polars as pl

from ddviz.compute.parts import sink_part
from ddviz.compute.progress import Emit
from ddviz.shared.flagexpr import check_expression
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import FlagCheckTask, FlagExpressionTask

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
    return _value(func)(*(_value(a) for a in node.args), **keywords)


def flag_expression(text: str) -> tuple[pl.Expr, list[str]]:
    """Return the values of a flag by expression, as strings, with the columns it reads.

    Parameters
    ----------
    text : str
        The expression as written; checked again here.

    Returns
    -------
    tuple
        The expression cast to a string and the columns its ``pl.col``
        read.
    """
    checked = check_expression(text)
    found = _value(checked.tree)
    values = found if isinstance(found, pl.Expr) else pl.lit(found)
    return values.cast(pl.String), checked.columns


def _without_nan(frame: pl.LazyFrame) -> pl.LazyFrame:
    """Return `frame` with NaN taken for null in its float columns."""
    schema = frame.collect_schema()
    floats = [name for name, dtype in schema.items() if dtype.is_float()]
    return frame.with_columns(pl.col(c).fill_nan(None) for c in floats) if floats else frame


def _first_paragraph(error: Exception) -> str:
    """Return the first paragraph of an error's message (polars adds hints after a blank line)."""
    return str(error).split("\n\n")[0].strip() or type(error).__name__


def run_flag_check(task: FlagCheckTask, out: Path, emit: Emit) -> None:  # noqa: ARG001 - a runner's signature
    """Check the types of a flag by expression against the types of the columns it reads, reading no row.

    The expression is run on a frame of those types without a row: polars
    resolves the type of ``str.split`` of a column that is no string
    without an error, and tells it only when run (Issue #444).

    Parameters
    ----------
    task : FlagCheckTask
        The expression and where the type of each column it reads is.
    out : pathlib.Path
        Directory to write the result into: the manifest, ``{"ok": true}``
        or ``{"ok": false, "message"}`` with polars' message after
        ``型が合いません（polars）：``.
    emit : callable
        Unused: the check sends no progress.
    """
    schema = {
        column: pl.read_parquet_schema(path)[name] for column, (path, name) in task.schemas.items()
    } | dict.fromkeys(task.texts, pl.String)
    try:
        values, _ = flag_expression(task.expr)
        _without_nan(pl.LazyFrame(schema=schema)).select(values).collect()
    except Exception as error:  # noqa: BLE001 - polars' error of any kind is the answer
        message = f"型が合いません（polars）：{_first_paragraph(error)}"
        write_manifest(out, {"kind": "flag-check", "ok": False, "message": message})
        return
    write_manifest(out, {"kind": "flag-check", "ok": True})


def run_flag_expression(task: FlagExpressionTask, out: Path, emit: Emit) -> None:
    """Write each part of a flag by expression from the parts of the same file of the columns it reads, and count its non-null values.

    A part is streamed to a temporary name, then renamed, so that it
    appears only once complete. An expression that fails on a value (a
    cast of a text that is no number) fails the task.

    Parameters
    ----------
    task : FlagExpressionTask
        The expression, the parts of the columns it reads and the parts to write.
    out : pathlib.Path
        Directory to write the result into: the manifest, with ``nonnull``,
        the non-null values of each part written.
    emit : callable
        Receives a ``progress`` message before each part, with ``done`` and
        ``total`` counts.
    """
    values, columns = flag_expression(task.expr)
    nonnull: dict[str, int] = {}
    total = len(task.parts)
    for done, part in enumerate(task.parts):
        emit({"type": "progress", "stage": "convert", "column": task.name, "done": done, "total": total})
        frame = pl.concat([pl.scan_parquet(task.sources[c][done]) for c in columns], how="horizontal")
        sink_part(_without_nan(frame).with_columns(values.alias(task.name)).select(task.name), part)
        nonnull[part] = pl.scan_parquet(part).select(pl.col(task.name).is_not_null().sum()).collect().item()
    write_manifest(out, {"kind": "flag-expression", "nonnull": nonnull})
