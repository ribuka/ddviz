"""The expressions of the flag columns by expression: what may be written, read without running it (Issue #404).

An expression is one polars expression as ``with_columns`` takes it, without
``.alias``: the flag's name is written apart from it. It is read with `ast`
and checked against an allow list (`check_expression`) before anything
evaluates it: the names, the attributes, the operators and the constants
written. Nothing else is evaluated, so that an expression of a file of the
drawing settings someone else saved runs no code. The UI process reads it
here (it does not import polars); the child builds the polars expression
from the tree checked (`ddviz.compute.polarsexpr`).

The text is read wrapped in parentheses, so that it may break lines before
a method as polars code does; a position is told in the text as written:
the line from 1, the column (in characters) from 0.
"""

from __future__ import annotations

import ast
import difflib
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from ddviz.shared.flagallowed import (
    DT_METHOD,
    KEYWORD,
    LIST_METHOD,
    METHOD,
    OPERATOR,
    PL_FUNCTION,
    ROW_METHODS,
    ROW_PREFIXES,
    STR_METHOD,
    STRUCT_METHOD,
    TYPE,
    names,
)

# The most characters an expression may have.
MAX_LENGTH = 10_000
# What the allow list (`ddviz.shared.flagallowed`) lets through, as the
# check takes it: what ``pl.`` may be followed by (the functions and the
# types), the methods of an expression and those of its namespaces, and the
# keyword arguments a call may take.
PL_FUNCTIONS = names(PL_FUNCTION, "pl.")
PL_TYPES = names(TYPE, "pl.")
METHODS = names(METHOD, ".")
NAMESPACES = {
    "str": names(STR_METHOD, ".str."),
    "list": names(LIST_METHOD, ".list."),
    "struct": names(STRUCT_METHOD, ".struct."),
    "dt": names(DT_METHOD, ".dt."),
}
KEYWORDS = names(KEYWORD, suffix="=")
# The nodes of the operators by their symbols; those the allow list lists
# are let through.
_BINARY_NODES = {
    "+": ast.Add,
    "-": ast.Sub,
    "*": ast.Mult,
    "/": ast.Div,
    "//": ast.FloorDiv,
    "%": ast.Mod,
    "**": ast.Pow,
    "&": ast.BitAnd,
    "|": ast.BitOr,
    "^": ast.BitXor,
    "@": ast.MatMult,
    "<<": ast.LShift,
    ">>": ast.RShift,
}
_UNARY_NODES = {"-": ast.USub, "+": ast.UAdd, "~": ast.Invert}
_COMPARE_NODES = {"==": ast.Eq, "!=": ast.NotEq, "<": ast.Lt, "<=": ast.LtE, ">": ast.Gt, ">=": ast.GtE}
_LISTED = names(OPERATOR)
_OPERATORS = tuple(node for symbol, node in _BINARY_NODES.items() if symbol in _LISTED)
_UNARY = tuple(node for symbol, node in _UNARY_NODES.items() if symbol in _LISTED)
_COMPARE = tuple(node for symbol, node in _COMPARE_NODES.items() if symbol in _LISTED)
# The symbols of the operators the allow list lacks.
_SYMBOLS = {node: symbol for symbol, node in _BINARY_NODES.items() if symbol not in _LISTED}
_CONSTANTS = (str, int, float, bool, type(None))
# The methods whose arguments are checked, by the check (`_Checker._arguments`),
# those taking a dictionary of constants, and the position of the format of
# the methods of ``str`` that read a date or a time.
_ARGUMENTS = {
    "is_in": "_is_in",
    "fill_null": "_fill_null",
    "then": "_text_values",
    "otherwise": "_text_values",
    "replace": "_replace",
    "replace_strict": "_replace",
}
_MAPPINGS = frozenset({"replace", "replace_strict"})
_FORMATS = {"strptime": 1, "to_date": 0, "to_datetime": 0}
# The methods of ``str`` giving pieces (a list, a struct), which are no value
# of a flag: each is written only right before a method of the namespace of
# its pieces taking one of them, and those only right after it (Issue #444).
_SPLITS = {"split": "list", "splitn": "struct"}
_PIECES = {namespace: split for split, namespace in _SPLITS.items()}
_AFTER = {"split": ".list.get(n), .list.first(), .list.last() or .list.len()", "splitn": '.struct.field("field_k")'}
# The name of a field ``str.splitn`` gives, ``field_<k>`` from 0, read
# without listing the fields: the count is not bounded.
_FIELD = re.compile(r"field_(0|[1-9][0-9]*)")
# How close a name must be to one allowed to be told as what was meant.
CLOSE_CUTOFF = 0.75
# What is told of a part of the syntax the allow list lacks, by its node.
_SYNTAX = {
    "Subscript": "Subscripts [ ] are not allowed",
    "Dict": "{ } is not allowed",
    "Set": "{ } is not allowed",
    "DictComp": "{ } is not allowed",
    "SetComp": "{ } is not allowed",
    "Lambda": "lambda is not allowed",
    "IfExp": "a if condition else b is not allowed. Write pl.when(condition).then(a).otherwise(b)",
    "JoinedStr": "f-strings are not allowed",
}
_OPENING = {"(": ")", "[": "]", "{": "}"}
# What the text is read after: on its first line, so that the lines Python
# tells (in a node's place and in a syntax error's message, which is told as
# it is) are those of the text as written; the closing parenthesis is on a
# line of its own, after a comment the last line may end with.
_OPEN = "("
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
        """Return the place of a node's UTF-8 byte `offset` in `line` of the text read (wrapped: its line 1 starts with the opening parenthesis)."""
        number = min(max(line, 1), len(self.lines))
        if line == 1:
            offset -= len(_OPEN)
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
    """Return where Python's syntax error is, in the text as written (wrapped: its line 1 starts with the opening parenthesis).

    An error at a wrapping parenthesis (the text ends unfinished, as ``pl.``
    while it is typed) is told at the end of the text.
    """
    line = error.lineno or 1
    # Offsets count from 1; the opening parenthesis is the first character of line 1.
    shift = len(_OPEN) if line == 1 else 0
    column = (error.offset or 1) - 1 - shift
    if not 1 <= line <= len(lines) or column < 0:
        last = Position(len(lines), len(lines[-1]))
        return last, last
    column = min(column, len(lines[line - 1]))
    end_line = min(max(error.end_lineno or line, line), len(lines))
    end_shift = len(_OPEN) if end_line == 1 else 0
    end = error.end_offset - 1 - end_shift if error.end_offset else column + 1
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
        return ast.parse(f"{_OPEN}{text}\n)", mode="eval").body
    except SyntaxError as error:
        message = error.msg
        lone = error.msg.endswith("was never closed") or error.msg.startswith("unmatched")
        bracket = _lone_bracket(text) if lone else None
        if bracket is None:
            raise ExpressionError(message, *_syntax_span(text.split("\n"), error)) from error
        start = _position(text, bracket)
        raise ExpressionError(message, start, Position(start.line, start.column + 1)) from error


def _constant_list(node: ast.expr) -> bool:
    """Return whether a node is a list or a tuple of constants."""
    return isinstance(node, ast.List | ast.Tuple) and all(_constant(e) for e in node.elts)


def _constant_dict(node: ast.expr) -> bool:
    """Return whether a node is a dictionary of constants (no ``**``)."""
    return isinstance(node, ast.Dict) and all(k is not None and _constant(k) for k in node.keys) and all(_constant(v) for v in node.values)


def _namespace(func: ast.Attribute) -> str | None:
    """Return the namespace (``str``, ``list``, ``struct`` or ``dt``) a method called is of, or None for a method of an expression."""
    owner = func.value
    if isinstance(owner, ast.Attribute) and owner.attr in NAMESPACES and not isinstance(owner.value, ast.Name):
        return owner.attr
    return None


def _integer(node: ast.expr) -> int | None:
    """Return the integer a node is, signed (``-1``) included, or None for any other node (``True`` included)."""
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        sign = -1 if isinstance(node.op, ast.USub) else 1
        node = node.operand
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return sign * node.value
    return None


def _text_constant(node: ast.expr) -> bool:
    """Return whether a node is a string constant."""
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _split_call(node: ast.expr, method: str) -> bool:
    """Return whether a node calls `method` of ``str`` (``split`` or ``splitn``)."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and _namespace(node.func) == "str" and node.func.attr == method


def _misplaced(namespace: str, method: str) -> str:
    """Return what is told of `method` of ``str`` giving pieces, or of their `namespace`, written where it may not be (Issue #444)."""
    if namespace == "str":
        return f"Write {_AFTER[method]} right after .str.{method}"
    return f".{namespace}.{method} can only be written right after .str.{_PIECES[namespace]}(…)"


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
            raise self.refuse(_SYNTAX.get(kind, "This syntax is not allowed"), node)
        visit(node)

    def _Constant(self, node: ast.Constant) -> None:
        if not isinstance(node.value, _CONSTANTS):
            raise self.refuse("This value is not allowed. Write a string, a number, True, False or None", node)

    def _List(self, node: ast.List) -> None:
        for item in node.elts:
            self.check(item)

    _Tuple = _List

    def _BinOp(self, node: ast.BinOp) -> None:
        if not isinstance(node.op, _OPERATORS):
            raise self.refuse(f"The operator {_SYMBOLS[type(node.op)]} is not allowed", node)
        self.check(node.left)
        self.check(node.right)

    def _UnaryOp(self, node: ast.UnaryOp) -> None:
        if not isinstance(node.op, _UNARY):
            raise self.refuse("not is not allowed. To negate a condition, write ~(condition)", node)
        self.check(node.operand)

    def _Compare(self, node: ast.Compare) -> None:
        if len(node.ops) > 1:
            raise self.refuse(_chained(node), node)
        if isinstance(node.ops[0], ast.In | ast.NotIn):
            raise self.refuse("in is not allowed. Write .is_in([...])", node)
        if isinstance(node.ops[0], ast.Is | ast.IsNot):
            raise self.refuse("is is not allowed. Write .is_null(), .is_not_null() or ==", node)
        self.check(node.left)
        self.check(node.comparators[0])

    def _BoolOp(self, node: ast.BoolOp) -> None:
        raise self.refuse("and and or are not allowed. Join the conditions, each in ( ), with & (and) or | (or)", node)

    def _Name(self, node: ast.Name) -> None:
        raise self.refuse(f'{node.id} is not allowed. Write a column as pl.col("{node.id}")', node)

    def _Attribute(self, node: ast.Attribute) -> None:
        owner = node.value
        if isinstance(owner, ast.Name):
            if owner.id != "pl" or node.attr not in PL_FUNCTIONS | PL_TYPES:
                raise self.refuse(f"{ast.unparse(node)} is not allowed", node)
            return
        if isinstance(owner, ast.Attribute) and owner.attr in NAMESPACES and not isinstance(owner.value, ast.Name):
            if node.attr not in NAMESPACES[owner.attr]:
                raise self.refuse(_method_refusal(node.attr, NAMESPACES[owner.attr], f".{owner.attr}."), node)
            # A piece's method and the call giving the pieces go through as a pair (`_piece`) only.
            if owner.attr in _PIECES or (owner.attr == "str" and node.attr in _SPLITS):
                raise self.refuse(_misplaced(owner.attr, node.attr), node)
            self.check(owner.value)
            return
        if node.attr == "alias":
            raise self.refuse("Write the column name in Name", node)
        if node.attr not in METHODS | set(NAMESPACES):
            raise self.refuse(_method_refusal(node.attr, METHODS | set(NAMESPACES), "."), node)
        self.check(owner)

    def _Call(self, node: ast.Call) -> None:
        func = node.func
        if not isinstance(func, ast.Attribute):
            raise self.refuse("Only the functions of pl. can be called", node)
        if isinstance(func.value, ast.Name) and func.value.id == "pl" and func.attr == "col":
            self._col(node)
            return
        if _namespace(func) in _PIECES:
            self._piece(node)
            return
        self._arguments(node)
        for keyword in node.keywords:
            if keyword.arg not in KEYWORDS:
                told = f"The argument {keyword.arg}= is not allowed" if keyword.arg else "**{...} is not allowed"
                raise self.refuse(told, keyword)
            self.check(keyword.value)
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                raise self.refuse("Unpacking with *[...] is not allowed", arg)
            # A dictionary of constants `_replace` let through.
            if not (isinstance(arg, ast.Dict) and _namespace(func) is None and func.attr in _MAPPINGS):
                self.check(arg)
        self.check(func)

    def _piece(self, node: ast.Call) -> None:
        """Check a method taking one piece of ``str.split`` (``list.get``, ``first``, ``last``, ``len``) or of ``str.splitn`` (``struct.field``), the call giving the pieces right before it, and what is split (Issue #444).

        The arguments are constants: the separator a string, the count of
        ``splitn`` an integer from 1, the position of ``list.get`` an integer
        (from the end when negative), the field of ``struct.field`` one of
        those ``splitn`` gives.
        """
        func = node.func
        namespace = func.value.attr
        if func.attr not in NAMESPACES[namespace]:
            raise self.refuse(_method_refusal(func.attr, NAMESPACES[namespace], f".{namespace}."), func)
        split = func.value.value
        if not _split_call(split, _PIECES[namespace]):
            raise self.refuse(_misplaced(namespace, func.attr), func)
        count = self._split(split)
        if namespace == "struct":
            self._field(node, count)
        elif func.attr == "get":
            if node.keywords or len(node.args) != 1 or _integer(node.args[0]) is None:
                raise self.refuse("Write one integer position in list.get, such as 2 or -1", node)
        elif node.args or node.keywords:
            raise self.refuse(f"list.{func.attr} takes no arguments", node)
        self.check(split.func.value.value)

    def _split(self, node: ast.Call) -> int:
        """Check the arguments of ``str.split`` or ``str.splitn``; return the count of the pieces of ``splitn`` (0 for ``split``)."""
        args = node.args
        if node.func.attr == "split":
            if node.keywords or len(args) != 1 or not _text_constant(args[0]):
                raise self.refuse('Write one separator in split, such as "/"', node)
            return 0
        count = _integer(args[1]) if len(args) == 2 else None
        if node.keywords or count is None or count < 1 or not _text_constant(args[0]):
            raise self.refuse('Write a separator and a count (an integer from 1) in splitn, such as "/", 3', node)
        return count

    def _field(self, node: ast.Call, count: int) -> None:
        """Refuse ``struct.field`` of anything but one of the `count` fields ``str.splitn`` gives."""
        args = node.args
        found = _FIELD.fullmatch(args[0].value) if len(args) == 1 and _text_constant(args[0]) else None
        # More digits than the count has is out of range, and not read as an
        # integer (Python refuses over 4,300 digits).
        k = found.group(1) if found else ""
        if node.keywords or found is None or len(k) > len(str(count)) or int(k) >= count:
            told = '"field_0"' if count == 1 else f'one of "field_0" – "field_{count - 1}"'
            raise self.refuse(f"Write {told} in struct.field", node)

    def _arguments(self, node: ast.Call) -> None:
        """Refuse the arguments of a method that would read other rows or differ by file (PR #406 review, Issue #414), or a column not meant (Issue #418).

        ``is_in`` of an expression takes the values of every row of the file
        as its set: it takes a list or a tuple of constants only, as
        ``replace`` and ``replace_strict`` take constants, lists of them or a
        dictionary of them. ``fill_null`` takes a second positional argument
        as its strategy (``"forward"`` reads the row before): it takes its
        value alone. ``then`` and ``otherwise`` read a string as a column's
        name: a text is written with ``pl.lit``. ``str.strptime``,
        ``str.to_date`` and ``str.to_datetime`` without a format take it from
        the first value of the column: it is written.
        """
        if isinstance(node.func.value, ast.Name):
            return
        namespace = _namespace(node.func)
        method = node.func.attr
        if namespace is None and method in _ARGUMENTS:
            getattr(self, _ARGUMENTS[method])(node)
        if namespace == "str" and method in _FORMATS:
            self._format(node, _FORMATS[method])

    def _is_in(self, node: ast.Call) -> None:
        if len(node.args) != 1 or not _constant_list(node.args[0]):
            raise self.refuse("Write one list of constants in is_in, such as [1, 2, 3]", node)

    def _fill_null(self, node: ast.Call) -> None:
        if len(node.args) != 1:
            raise self.refuse("Write one value to fill with in fill_null, such as 0", node)

    def _text_values(self, node: ast.Call) -> None:
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                text = json.dumps(arg.value, ensure_ascii=False)
                raise self.refuse(f"Write a text value as pl.lit({text}) (written as it is, it is read as a column name)", arg)

    def _replace(self, node: ast.Call) -> None:
        args = node.args
        mapping = len(args) == 1 and _constant_dict(args[0])
        if not mapping and not (1 <= len(args) <= 2 and all(_constant(a) or _constant_list(a) for a in args)):
            told = f'Write a constant, or a list or dictionary of constants, in {node.func.attr}, such as {{"a": "b"}}'
            raise self.refuse(told, node)

    def _format(self, node: ast.Call, at: int) -> None:
        """Refuse ``str.strptime``, ``str.to_date`` or ``str.to_datetime`` without its format, a string constant at the positional argument `at` or ``format=``."""
        written = [*node.args[at : at + 1], *(k.value for k in node.keywords if k.arg == "format")]
        if not any(isinstance(f, ast.Constant) and isinstance(f.value, str) for f in written):
            raise self.refuse(f'Write a format in {node.func.attr}, such as "%Y-%m-%d"', node)

    def _col(self, node: ast.Call) -> None:
        """Check ``pl.col("<column>")`` and keep the column."""
        args = node.args
        if node.keywords or len(args) != 1 or not isinstance(args[0], ast.Constant) or not isinstance(args[0].value, str):
            raise self.refuse('Write one column name in pl.col, such as pl.col("temperature")', node)
        column = args[0].value
        if column.startswith("^") and column.endswith("$"):
            raise self.refuse('pl.col does not take a regular expression. Write each column as pl.col("…")', node)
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
        return 'When you join comparisons with & or |, put each comparison in ( ). Example: (pl.col("a") >= 1) & (pl.col("b") >= 1)'
    return "a < b < c is not allowed. Write (a < b) & (b < c) or .is_between(a, c)"


def close_name(name: str, names: Iterable[str]) -> str | None:
    """Return the name of `names` closest to `name`, when close enough to be what was meant, else None."""
    found = difflib.get_close_matches(name, list(names), n=1, cutoff=CLOSE_CUTOFF)
    return found[0] if found else None


def missing_text(columns: Sequence[str], names: Iterable[str] = ()) -> str:
    """Return what is told of the columns `columns` the data lacks (Issue #702).

    Every refusal of a column the data lacks is told in this one form
    ("画面の言語" in ``docs/spec/ui.md``).

    Parameters
    ----------
    columns : Sequence[str]
        The columns the data lacks, one or more, in the order told.
    names : Iterable[str]
        The columns one of `columns` may have meant; none to tell no
        candidate. Read only for one column.

    Returns
    -------
    str
        ``Column not in the data: a``, ``Columns not in the data: a, b``;
        for one column, the name of `names` it may mean (`close_name`)
        follows: ``Column not in the data: lable (did you mean "label"?)``.
    """
    noun = "Column" if len(columns) == 1 else "Columns"
    meant = close_name(columns[0], names) if len(columns) == 1 else None
    hint = f' (did you mean "{meant}"?)' if meant else ""
    return f"{noun} not in the data: {', '.join(columns)}{hint}"


def _method_refusal(name: str, allowed: Iterable[str], prefix: str) -> str:
    """Return what is told of a method the allow list lacks, written after `prefix` (``.`` or ``.str.``).

    One that reads other rows is told so; else one allowed close to it is
    told as what was meant.
    """
    if name in ROW_METHODS or name.startswith(ROW_PREFIXES):
        return f"{prefix}{name} is not allowed (it reads other rows)"
    meant = close_name(name, allowed)
    if meant is not None:
        return f"{prefix}{name} is not allowed. Did you mean {prefix}{meant}?"
    return f"{prefix}{name} is not allowed"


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
        raise ExpressionError("Write an expression")
    if len(text) > MAX_LENGTH:
        raise ExpressionError(f"Write the expression in {MAX_LENGTH:,} characters or fewer")
    body = _parse(text)
    checker = _Checker(_Text(text))
    checker.check(body)
    if not checker.columns:
        # A part is as long as the file it is of: some column must be read.
        raise ExpressionError('Read at least one column with pl.col("…") (an expression that reads no column cannot make a flag)')
    columns = sorted(checker.columns, key=lambda c: (checker.columns[c][0].line, checker.columns[c][0].column))
    return Checked(body, columns, {c: checker.columns[c] for c in columns})
