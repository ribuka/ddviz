"""The expressions of the flag columns by expression: what may be written, read without running it (Issue #404).

An expression is one polars expression as ``with_columns`` takes it, ending
in ``.alias("<name>")``. It is read with `ast` and checked against an allow
list (`check_expression`) before anything evaluates it: the names, the
attributes, the operators and the constants written. Nothing else is
evaluated, so that an expression of a file of the drawing settings someone
else saved runs no code. The UI process reads it here (it does not import
polars); the child builds the polars expression from the tree checked
(`ddviz.compute.flagexpr`).

The text is read wrapped in parentheses, so that it may break lines before
a method as polars code does; a position is told in the text as written:
the line from 1, the column (in characters) from 0.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

# The most characters an expression may have.
MAX_LENGTH = 10_000
# What ``pl.`` may be followed by: the functions, the values of a date or a
# time, and the types `cast` takes.
PL_FUNCTIONS = frozenset({"col", "lit", "when", "datetime", "date", "time", "duration"})
PL_TYPES = frozenset(
    {
        *(f"Int{n}" for n in (8, 16, 32, 64)),
        *(f"UInt{n}" for n in (8, 16, 32, 64)),
        "Float32",
        "Float64",
        "String",
        "Boolean",
        "Date",
        "Datetime",
        "Time",
        "Duration",
    }
)
# The methods of an expression, and those of its ``str`` and ``dt``
# namespaces: none reads another row (an aggregation, a window or a shift),
# since a flag's part is written per file.
METHODS = frozenset(
    {
        "then",
        "when",
        "otherwise",
        "alias",
        "is_between",
        "is_in",
        "is_null",
        "is_not_null",
        "fill_null",
        "abs",
        "round",
        "floor",
        "ceil",
        "sqrt",
        "log",
        "log10",
        "exp",
        "cast",
    }
)
NAMESPACES = {
    "str": frozenset({"contains", "starts_with", "ends_with", "to_lowercase", "to_uppercase", "len_chars", "slice"}),
    "dt": frozenset({"year", "month", "day", "hour", "minute", "second", "weekday", "date", "time"}),
}
# The keyword arguments a call may take.
KEYWORDS = frozenset({"literal", "closed", "strict", "decimals", "base"})
# The nodes of operators and of the parts of a tree that need no other check.
_OPERATORS = (
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.BitAnd,
    ast.BitOr,
)
_UNARY = (ast.USub, ast.UAdd, ast.Invert)
_COMPARE = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)
_CONSTANTS = (str, int, float, bool, type(None))


@dataclass(frozen=True)
class Position:
    """A place in an expression as written: the line from 1, the column (in characters) from 0."""

    line: int
    column: int


class ExpressionError(ValueError):
    """An expression that may not be written, with where it went wrong.

    Attributes
    ----------
    message : str
        What is wrong.
    start, end : Position or None
        Where, in the text as written; None when no place is told.
    """

    def __init__(self, message: str, start: Position | None = None, end: Position | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.start = start
        self.end = end


@dataclass(frozen=True)
class Checked:
    """An expression checked.

    Attributes
    ----------
    tree : ast.expr
        The expression without its last ``.alias(...)``.
    name : str
        The name ``.alias`` gives.
    columns : list of str
        The columns ``pl.col`` reads, in the order first written.
    places : dict of str to tuple of Position
        Where each column is first read (its ``pl.col(...)``).
    """

    tree: ast.expr
    name: str
    columns: list[str]
    places: dict[str, tuple[Position, Position]]


class _Text:
    """The text of an expression, to tell a node's place in it as written."""

    def __init__(self, text: str) -> None:
        self.lines = text.split("\n")

    def place(self, line: int, offset: int) -> Position:
        """Return the place of a node's UTF-8 byte `offset` in `line` of the text read (wrapped: its line 1 is the opening parenthesis)."""
        number = min(max(line - 1, 1), len(self.lines))
        written = self.lines[number - 1].encode("utf-8")
        column = len(written[: max(offset, 0)].decode("utf-8", errors="ignore"))
        return Position(number, column)

    def span(self, node: ast.AST) -> tuple[Position, Position]:
        """Return where a node starts and ends."""
        return (
            self.place(node.lineno, node.col_offset),
            self.place(node.end_lineno, node.end_col_offset),
        )

    def name_span(self, node: ast.Attribute) -> tuple[Position, Position]:
        """Return where an attribute's name (after its dot) is written."""
        end = self.place(node.end_lineno, node.end_col_offset)
        return Position(end.line, max(end.column - len(node.attr), 0)), end


def _parse(text: str) -> ast.expr:
    """Return the tree of `text` read wrapped in parentheses, or raise its syntax error at its place as written."""
    lines = text.split("\n")
    try:
        return ast.parse(f"(\n{text}\n)", mode="eval").body
    except SyntaxError as error:
        line = min(max((error.lineno or 2) - 1, 1), len(lines))
        column = min(max((error.offset or 1) - 1, 0), len(lines[line - 1]))
        end_line = min(max((error.end_lineno or error.lineno or 2) - 1, line), len(lines))
        end = error.end_offset - 1 if error.end_offset else column + 1
        if end_line == line:
            end = max(end, column + 1)
        end_column = min(max(end, 0), len(lines[end_line - 1]))
        raise ExpressionError(error.msg, Position(line, column), Position(end_line, end_column)) from error


def _alias(body: ast.expr, text: _Text) -> tuple[ast.expr, str]:
    """Return the expression without its last ``.alias("<name>")``, and the name."""
    missing = ExpressionError('末尾に .alias("列名") を書いてください')
    if not (isinstance(body, ast.Call) and isinstance(body.func, ast.Attribute) and body.func.attr == "alias"):
        raise missing
    args = body.args
    if body.keywords or len(args) != 1 or not isinstance(args[0], ast.Constant) or not isinstance(args[0].value, str):
        raise ExpressionError('.alias には列名の文字列を 1 つ書いてください', *text.span(body))
    return body.func.value, args[0].value


def _constant(node: ast.expr) -> bool:
    """Return whether a node is a constant, a number signed (``-1``, which is a unary minus of ``1``) included."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        return isinstance(node.operand, ast.Constant) and type(node.operand.value) in (int, float)
    return isinstance(node, ast.Constant)


class _Checker:
    """Walks an expression's tree and refuses what the allow list lacks; collects the columns read."""

    def __init__(self, text: _Text) -> None:
        self.text = text
        self.columns: dict[str, tuple[Position, Position]] = {}

    def refuse(self, message: str, node: ast.AST) -> ExpressionError:
        """Return the refusal of `node`, at its place (an attribute's at its name)."""
        span = self.text.name_span(node) if isinstance(node, ast.Attribute) else self.text.span(node)
        return ExpressionError(message, *span)

    def check(self, node: ast.AST) -> None:
        """Check a node and the nodes under it."""
        kind = type(node).__name__
        visit = getattr(self, f"_{kind}", None)
        if visit is None:
            raise self.refuse(f"使えない書き方です：{kind}", node)
        visit(node)

    def _Constant(self, node: ast.Constant) -> None:
        if not isinstance(node.value, _CONSTANTS):
            raise self.refuse("使えない値です", node)

    def _List(self, node: ast.List) -> None:
        for item in node.elts:
            self.check(item)

    _Tuple = _List

    def _BinOp(self, node: ast.BinOp) -> None:
        if not isinstance(node.op, _OPERATORS):
            raise self.refuse(f"使えない演算子です：{type(node.op).__name__}", node)
        self.check(node.left)
        self.check(node.right)

    def _UnaryOp(self, node: ast.UnaryOp) -> None:
        if not isinstance(node.op, _UNARY):
            raise self.refuse("not は使えません。~ を書いてください", node)
        self.check(node.operand)

    def _Compare(self, node: ast.Compare) -> None:
        if len(node.ops) != 1 or not isinstance(node.ops[0], _COMPARE):
            raise self.refuse("比較は 1 つずつ書いてください（a < b < c、in、is は使えません）", node)
        self.check(node.left)
        self.check(node.comparators[0])

    def _BoolOp(self, node: ast.BoolOp) -> None:
        raise self.refuse("and・or は使えません。& と | を書いてください", node)

    def _Name(self, node: ast.Name) -> None:
        raise self.refuse(f"使えない名前です：{node.id}", node)

    def _Attribute(self, node: ast.Attribute) -> None:
        owner = node.value
        if isinstance(owner, ast.Name):
            if owner.id != "pl" or node.attr not in PL_FUNCTIONS | PL_TYPES:
                raise self.refuse(f"使えない名前です：{ast.unparse(node)}", node)
            return
        if isinstance(owner, ast.Attribute) and owner.attr in NAMESPACES and not isinstance(owner.value, ast.Name):
            if node.attr not in NAMESPACES[owner.attr]:
                raise self.refuse(f"使えないメソッドです：{owner.attr}.{node.attr}", node)
            self.check(owner.value)
            return
        if node.attr not in METHODS | set(NAMESPACES) or node.attr == "alias":
            raise self.refuse(f"使えないメソッドです：{node.attr}", node)
        self.check(owner)

    def _Call(self, node: ast.Call) -> None:
        func = node.func
        if not isinstance(func, ast.Attribute):
            raise self.refuse("使えない書き方です：呼び出し", node)
        if isinstance(func.value, ast.Name) and func.value.id == "pl" and func.attr == "col":
            self._col(node)
            return
        self._arguments(node)
        for keyword in node.keywords:
            if keyword.arg not in KEYWORDS:
                raise self.refuse(f"使えない引数です：{keyword.arg or '**'}", keyword)
            self.check(keyword.value)
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                raise self.refuse("使えない書き方です：*", arg)
            self.check(arg)
        self.check(func)

    def _arguments(self, node: ast.Call) -> None:
        """Refuse the arguments of a method that would read other rows (PR #406 review).

        ``is_in`` of an expression takes the values of every row of the file
        as its set: it takes a list or a tuple of constants only.
        ``fill_null`` takes a second positional argument as its strategy
        (``"forward"`` reads the row before): it takes its value alone.
        """
        method = node.func.attr
        if isinstance(node.func.value, ast.Name):
            return
        if method == "is_in":
            constants = node.args and isinstance(node.args[0], ast.List | ast.Tuple)
            if len(node.args) != 1 or not constants or not all(_constant(e) for e in node.args[0].elts):
                raise self.refuse("is_in には定数のリストを 1 つ書いてください", node)
        if method == "fill_null" and len(node.args) != 1:
            raise self.refuse("fill_null には値を 1 つ書いてください", node)

    def _col(self, node: ast.Call) -> None:
        """Check ``pl.col("<column>")`` and keep the column."""
        args = node.args
        if node.keywords or len(args) != 1 or not isinstance(args[0], ast.Constant) or not isinstance(args[0].value, str):
            raise self.refuse("pl.col には列名の文字列を 1 つ書いてください", node)
        column = args[0].value
        if column.startswith("^") and column.endswith("$"):
            raise self.refuse("pl.col に正規表現は書けません", node)
        span = self.text.span(node)
        known = self.columns.get(column)
        # Calls are walked from the last: keep the place written first.
        if known is None or (span[0].line, span[0].column) < (known[0].line, known[0].column):
            self.columns[column] = span


def check_expression(text: str) -> Checked:
    """Read an expression and check it against the allow list, evaluating nothing.

    Parameters
    ----------
    text : str
        The expression as written.

    Returns
    -------
    Checked
        Its tree without the last ``.alias``, its name and the columns it reads.

    Raises
    ------
    ExpressionError
        For a blank or too long text, a syntax error, anything the allow
        list lacks, a missing ``.alias`` or one not last, a ``pl.col`` of
        anything but one column's name, and no ``pl.col`` at all.
    """
    if not text.strip():
        raise ExpressionError("式を書いてください")
    if len(text) > MAX_LENGTH:
        raise ExpressionError(f"式は {MAX_LENGTH:,} 文字までにしてください")
    places = _Text(text)
    body, name = _alias(_parse(text), places)
    checker = _Checker(places)
    checker.check(body)
    if not checker.columns:
        # A part is as long as the file it is of: some column must be read.
        raise ExpressionError("pl.col で列を 1 つ以上使ってください")
    columns = sorted(checker.columns, key=lambda c: (checker.columns[c][0].line, checker.columns[c][0].column))
    return Checked(body, name, columns, {c: checker.columns[c] for c in columns})
