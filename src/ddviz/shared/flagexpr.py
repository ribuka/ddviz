"""The expressions of the flag columns by expression: what may be written, read without running it (Issue #404).

An expression is one polars expression as ``with_columns`` takes it, without
``.alias``: the flag's name is written apart from it. It is read with `ast`
and checked against an allow list (`check_expression`) before anything
evaluates it: the names, the attributes, the operators and the constants
written. Nothing else is evaluated, so that an expression of a file of the
drawing settings someone else saved runs no code. The UI process reads it
here (it does not import polars); the child builds the polars expression
from the tree checked (`ddviz.compute.flagexpr`).

The text is read wrapped in parentheses, so that it may break lines before
a method as polars code does; a position is told in the text as written:
the line from 1, the column (in characters) from 0.
"""

from __future__ import annotations

import ast
import difflib
import json
import re
from collections.abc import Iterable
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
# The methods that read other rows (an aggregation, a window, a shift, an
# order), with the prefixes of the names of such families: refused, and told
# why (a flag's part is written per file).
ROW_METHODS = frozenset(
    {
        "mean",
        "sum",
        "max",
        "min",
        "median",
        "std",
        "var",
        "quantile",
        "count",
        "len",
        "n_unique",
        "first",
        "last",
        "over",
        "shift",
        "diff",
        "rank",
        "sort",
        "unique",
        "is_duplicated",
        "is_unique",
        "forward_fill",
        "backward_fill",
        "interpolate",
        "pct_change",
    }
)
ROW_PREFIXES = ("cum_", "rolling_")
# How close a name must be to one allowed to be told as what was meant.
CLOSE_CUTOFF = 0.75
# The symbols of the operators the allow list lacks.
_SYMBOLS = {ast.MatMult: "@", ast.LShift: "<<", ast.RShift: ">>", ast.BitXor: "^"}
# What is told of a part of the syntax the allow list lacks, by its node.
_SYNTAX = {
    "Subscript": "[ ] の添字は使えません",
    "Dict": "{ } は使えません",
    "Set": "{ } は使えません",
    "DictComp": "{ } は使えません",
    "SetComp": "{ } は使えません",
    "Lambda": "lambda は使えません",
    "IfExp": "a if 条件 else b は使えません。pl.when(条件).then(a).otherwise(b) と書いてください",
    "JoinedStr": "f 文字列は使えません",
}
# Python's syntax errors told in Japanese: a pattern of the message, and what
# is told (with the groups it caught).
_SYNTAX_ERRORS = (
    (re.compile(r"'(.)' was never closed"), "{0} が閉じていません"),
    (re.compile(r"unmatched '(.)'"), "{0} に対応する開き括弧がありません"),
    (
        re.compile(r"closing parenthesis '(.)' does not match opening parenthesis '(.)'"),
        "括弧の種類が合いません（{1} と {0}）",
    ),
    (re.compile(r"invalid syntax\. Perhaps you forgot a comma\?"), "カンマが抜けていませんか？"),
    (re.compile(r"unterminated (?:triple-quoted )?(?:f-)?string literal"), "文字列の引用符が閉じていません"),
)
_OPENING = {"(": ")", "[": "]", "{": "}"}
_CLOSING = {v: k for k, v in _OPENING.items()}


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
        The expression.
    columns : list of str
        The columns ``pl.col`` reads, in the order first written.
    places : dict of str to tuple of Position
        Where each column is first read (its ``pl.col(...)``).
    """

    tree: ast.expr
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


def syntax_message(message: str) -> str:
    """Return Python's syntax error `message` told in Japanese: those often met by name, any other with its text."""
    for pattern, told in _SYNTAX_ERRORS:
        found = pattern.match(message)
        if found:
            return told.format(*found.groups())
    return f"書き方が正しくありません（{message}）"


def _skip_string(text: str, at: int) -> int:
    """Return the offset just past the string literal starting at `at` (its quote), escapes skipped; when it is not closed, the end of its line (of the text, for a triple-quoted one)."""
    quote = text[at]
    if text.startswith(quote * 3, at):
        i = at + 3
        while i < len(text) and not text.startswith(quote * 3, i):
            i += 2 if text[i] == "\\" else 1
        return min(i + 3, len(text))
    i = at + 1
    while i < len(text) and text[i] not in (quote, "\n"):
        i += 2 if text[i] == "\\" else 1
    return i + 1 if i < len(text) and text[i] == quote else i


def _lone_bracket(text: str) -> int | None:
    """Return the offset of the first closing bracket without its opening one, else of the last opening bracket left open.

    Brackets in a string literal or a comment are not counted. None when
    every bracket is matched (or one closes a bracket of another kind:
    Python tells that place itself).
    """
    opened: list[int] = []
    i = 0
    while i < len(text):
        char = text[i]
        if char in "'\"":
            i = _skip_string(text, i)
            continue
        if char == "#":
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        if char in _OPENING:
            opened.append(i)
        elif char in _CLOSING:
            if not opened:
                return i
            if text[opened.pop()] != _CLOSING[char]:
                return None
        i += 1
    return opened[-1] if opened else None


def _position(text: str, offset: int) -> Position:
    """Return the place of a character `offset` in `text`."""
    before = text[:offset]
    return Position(before.count("\n") + 1, offset - (before.rfind("\n") + 1))


def _syntax_span(lines: list[str], error: SyntaxError) -> tuple[Position, Position]:
    """Return where Python's syntax error is, in the text as written (wrapped: its line 1 is the opening parenthesis).

    An error at a wrapping parenthesis (the text ends unfinished, as ``pl.``
    while it is typed) is told at the end of the text.
    """
    if not 2 <= (error.lineno or 2) <= len(lines) + 1:
        last = Position(len(lines), len(lines[-1]))
        return last, last
    line = (error.lineno or 2) - 1
    column = min(max((error.offset or 1) - 1, 0), len(lines[line - 1]))
    end_line = min(max((error.end_lineno or error.lineno or 2) - 1, line), len(lines))
    end = error.end_offset - 1 if error.end_offset else column + 1
    if end_line == line:
        end = max(end, column + 1)
    end_column = min(max(end, 0), len(lines[end_line - 1]))
    return Position(line, column), Position(end_line, end_column)


def _parse(text: str) -> ast.expr:
    """Return the tree of `text` read wrapped in parentheses, or raise its syntax error at its place as written.

    A bracket left open or closing none is told at that bracket, found in
    the text: Python tells it at a wrapping parenthesis.
    """
    try:
        return ast.parse(f"(\n{text}\n)", mode="eval").body
    except SyntaxError as error:
        message = syntax_message(error.msg)
        lone = error.msg.endswith("was never closed") or error.msg.startswith("unmatched")
        bracket = _lone_bracket(text) if lone else None
        if bracket is None:
            raise ExpressionError(message, *_syntax_span(text.split("\n"), error)) from error
        start = _position(text, bracket)
        raise ExpressionError(message, start, Position(start.line, start.column + 1)) from error


def _constant(node: ast.expr) -> bool:
    """Return whether a node is a constant, a number signed (``-1``, which is a unary minus of ``1``) included."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        return isinstance(node.operand, ast.Constant) and type(node.operand.value) in (int, float)
    return isinstance(node, ast.Constant)


class _Checker:
    """Walks an expression's tree and refuses what the allow list lacks, telling how to write it; collects the columns read."""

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
            raise self.refuse(_SYNTAX.get(kind, "この書き方は使えません"), node)
        visit(node)

    def _Constant(self, node: ast.Constant) -> None:
        if not isinstance(node.value, _CONSTANTS):
            raise self.refuse("この値は使えません。文字・数・True・False・None を書いてください", node)

    def _List(self, node: ast.List) -> None:
        for item in node.elts:
            self.check(item)

    _Tuple = _List

    def _BinOp(self, node: ast.BinOp) -> None:
        if not isinstance(node.op, _OPERATORS):
            raise self.refuse(f"演算子 {_SYMBOLS[type(node.op)]} は使えません", node)
        self.check(node.left)
        self.check(node.right)

    def _UnaryOp(self, node: ast.UnaryOp) -> None:
        if not isinstance(node.op, _UNARY):
            raise self.refuse("not は使えません。条件を反転するときは ~(条件) と書いてください", node)
        self.check(node.operand)

    def _Compare(self, node: ast.Compare) -> None:
        if len(node.ops) > 1:
            raise self.refuse(_chained(node), node)
        if isinstance(node.ops[0], ast.In | ast.NotIn):
            raise self.refuse("in は使えません。.is_in([...]) と書いてください", node)
        if isinstance(node.ops[0], ast.Is | ast.IsNot):
            raise self.refuse("is は使えません。.is_null()・.is_not_null() か == を書いてください", node)
        self.check(node.left)
        self.check(node.comparators[0])

    def _BoolOp(self, node: ast.BoolOp) -> None:
        raise self.refuse("and・or は使えません。( ) で囲んだ条件を &（かつ）・|（または）でつないでください", node)

    def _Name(self, node: ast.Name) -> None:
        raise self.refuse(f'{node.id} は使えません。列は pl.col("{node.id}") と書いてください', node)

    def _Attribute(self, node: ast.Attribute) -> None:
        owner = node.value
        if isinstance(owner, ast.Name):
            if owner.id != "pl" or node.attr not in PL_FUNCTIONS | PL_TYPES:
                raise self.refuse(f"{ast.unparse(node)} は使えません", node)
            return
        if isinstance(owner, ast.Attribute) and owner.attr in NAMESPACES and not isinstance(owner.value, ast.Name):
            if node.attr not in NAMESPACES[owner.attr]:
                raise self.refuse(_method_refusal(node.attr, NAMESPACES[owner.attr], f".{owner.attr}."), node)
            self.check(owner.value)
            return
        if node.attr == "alias":
            raise self.refuse("列名は Name の欄に書いてください", node)
        if node.attr not in METHODS | set(NAMESPACES):
            raise self.refuse(_method_refusal(node.attr, METHODS | set(NAMESPACES), "."), node)
        self.check(owner)

    def _Call(self, node: ast.Call) -> None:
        func = node.func
        if not isinstance(func, ast.Attribute):
            raise self.refuse("pl. の付かない関数は呼べません", node)
        if isinstance(func.value, ast.Name) and func.value.id == "pl" and func.attr == "col":
            self._col(node)
            return
        self._arguments(node)
        for keyword in node.keywords:
            if keyword.arg not in KEYWORDS:
                told = f"引数 {keyword.arg}= は使えません" if keyword.arg else "**{...} は使えません"
                raise self.refuse(told, keyword)
            self.check(keyword.value)
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                raise self.refuse("*[...] の展開は使えません", arg)
            self.check(arg)
        self.check(func)

    def _arguments(self, node: ast.Call) -> None:
        """Refuse the arguments of a method that would read other rows (PR #406 review), or a column not meant (Issue #418).

        ``is_in`` of an expression takes the values of every row of the file
        as its set: it takes a list or a tuple of constants only.
        ``fill_null`` takes a second positional argument as its strategy
        (``"forward"`` reads the row before): it takes its value alone.
        ``then`` and ``otherwise`` read a string as a column's name: a text
        is written with ``pl.lit``.
        """
        method = node.func.attr
        if isinstance(node.func.value, ast.Name):
            return
        if method == "is_in":
            constants = node.args and isinstance(node.args[0], ast.List | ast.Tuple)
            if len(node.args) != 1 or not constants or not all(_constant(e) for e in node.args[0].elts):
                raise self.refuse("is_in には [1, 2, 3] のように定数のリストを 1 つ書いてください", node)
        if method == "fill_null" and len(node.args) != 1:
            raise self.refuse("fill_null には 0 のように埋める値を 1 つ書いてください", node)
        if method in ("then", "otherwise"):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    text = json.dumps(arg.value, ensure_ascii=False)
                    raise self.refuse(f"文字の値は pl.lit({text}) と書いてください（そのままでは列名として読まれます）", arg)

    def _col(self, node: ast.Call) -> None:
        """Check ``pl.col("<column>")`` and keep the column."""
        args = node.args
        if node.keywords or len(args) != 1 or not isinstance(args[0], ast.Constant) or not isinstance(args[0].value, str):
            raise self.refuse('pl.col には pl.col("温度") のように列名を 1 つ書いてください', node)
        column = args[0].value
        if column.startswith("^") and column.endswith("$"):
            raise self.refuse('pl.col に正規表現は書けません。列を 1 つずつ pl.col("…") で書いてください', node)
        span = self.text.span(node)
        known = self.columns.get(column)
        # Calls are walked from the last: keep the place written first.
        if known is None or (span[0].line, span[0].column) < (known[0].line, known[0].column):
            self.columns[column] = span


def _chained(node: ast.Compare) -> str:
    """Return what is told of comparisons written one after another.

    A comparison joined by ``&`` or ``|`` without parentheses is read so
    (``a >= 1 & b >= 1`` is ``a >= (1 & b) >= 1``): it is told to be put in
    parentheses.
    """
    joined = any(isinstance(t, ast.BinOp) and isinstance(t.op, ast.BitAnd | ast.BitOr) for t in node.comparators[:-1])
    if joined:
        return '比較を & や | でつなぐときは、比較をそれぞれ ( ) で囲んでください。例：(pl.col("a") >= 1) & (pl.col("b") >= 1)'
    return "a < b < c とは書けません。(a < b) & (b < c) か .is_between(a, c) と書いてください"


def close_name(name: str, names: Iterable[str]) -> str | None:
    """Return the name of `names` closest to `name`, when close enough to be what was meant, else None."""
    found = difflib.get_close_matches(name, list(names), n=1, cutoff=CLOSE_CUTOFF)
    return found[0] if found else None


def _method_refusal(name: str, allowed: Iterable[str], prefix: str) -> str:
    """Return what is told of a method the allow list lacks, written after `prefix` (``.`` or ``.str.``).

    One that reads other rows is told so; else one allowed close to it is
    told as what was meant.
    """
    if name in ROW_METHODS or name.startswith(ROW_PREFIXES):
        return f"{prefix}{name} は使えません（ほかの行を読むため）"
    meant = close_name(name, allowed)
    if meant is not None:
        return f"{prefix}{name} は使えません。{prefix}{meant} のことですか？"
    return f"{prefix}{name} は使えません"


def check_expression(text: str) -> Checked:
    """Read an expression and check it against the allow list, evaluating nothing.

    Parameters
    ----------
    text : str
        The expression as written.

    Returns
    -------
    Checked
        Its tree and the columns it reads.

    Raises
    ------
    ExpressionError
        For a blank or too long text, a syntax error, anything the allow
        list lacks (``.alias`` included), a ``pl.col`` of
        anything but one column's name, and no ``pl.col`` at all.
    """
    if not text.strip():
        raise ExpressionError("式を書いてください")
    if len(text) > MAX_LENGTH:
        raise ExpressionError(f"式は {MAX_LENGTH:,} 文字までにしてください")
    body = _parse(text)
    checker = _Checker(_Text(text))
    checker.check(body)
    if not checker.columns:
        # A part is as long as the file it is of: some column must be read.
        raise ExpressionError('pl.col("…") で列を 1 つ以上読んでください（列を読まない式はフラグにできません）')
    columns = sorted(checker.columns, key=lambda c: (checker.columns[c][0].line, checker.columns[c][0].column))
    return Checked(body, columns, {c: checker.columns[c] for c in columns})
