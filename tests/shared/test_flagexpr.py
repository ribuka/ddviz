"""The expressions of the flags by expression: what the allow list lets through, and where it tells a refusal (`ddviz.shared.flagexpr`, Issue #404)."""

from __future__ import annotations

import pytest

from ddviz.shared.flagexpr import (
    MAX_LENGTH,
    ExpressionError,
    Position,
    check_expression,
)

IS_IN = "is_in には [1, 2, 3] のように定数のリストを 1 つ書いてください"
FILL_NULL = "fill_null には 0 のように埋める値を 1 つ書いてください"

#: Expressions written as polars code is, with the columns they read.
ALLOWED = [
    (
        'pl.when((pl.col("a") > 10) & (pl.col("b") == "x"))\n  .then(pl.lit("hot"))\n  .otherwise(pl.lit("cold"))',
        ["a", "b"],
    ),
    ('pl.col("a").is_between(1, 3, closed="left")', ["a"]),
    ('pl.col("a").is_in([1, 2, None])', ["a"]),
    ('pl.col("a").is_in([-1, +2])', ["a"]),
    ('pl.col("a").is_in((-1.5, 2.0))', ["a"]),
    ('(~pl.col("a").is_null() | (pl.col("b") != "x"))', ["a", "b"]),
    ('pl.col("s").str.contains("ab", literal=True)', ["s"]),
    ('pl.col("s").str.to_lowercase().str.starts_with("a")', ["s"]),
    ('pl.col("t").dt.year().cast(pl.String)', ["t"]),
    ('(pl.col("t") >= pl.datetime(2026, 10, 31))', ["t"]),
    ('(pl.col("a") * 2 + -pl.col("b") ** 2 // 3 % 4 - 1 / 2).abs().round(decimals=1)', ["a", "b"]),
    ('pl.col("a").cast(pl.Int64, strict=False).fill_null(0)', ["a"]),
    ('pl.col("a").log(base=10).sqrt().exp().floor().ceil().log10()', ["a"]),
    ('pl.col("温度")', ["温度"]),
    ('pl.col("a")', ["a"]),
]


@pytest.mark.parametrize(("text", "columns"), ALLOWED)
def test_an_expression_of_the_allow_list_is_read(text: str, columns: list[str]) -> None:
    """Functions, methods, operators and constants of the allow list go through, lines broken before a method."""
    assert check_expression(text).columns == columns


#: Expressions refused, with the message and where it is told.
REFUSED = [
    ("", "式を書いてください", None, None),
    ("   \n ", "式を書いてください", None, None),
    ('pl.col("a").alias("x")', "列名は Name の欄に書いてください", (1, 12), (1, 17)),
    ('(pl.col("a") > 1)\n  .alias("x")', "列名は Name の欄に書いてください", (2, 3), (2, 8)),
    ('pl.col("a").alias("x").is_null()', "列名は Name の欄に書いてください", (1, 12), (1, 17)),
    ('pl.col("a").mean()', ".mean は使えません（ほかの行を読むため）", (1, 12), (1, 16)),
    ('pl.col("a").over("b")', ".over は使えません（ほかの行を読むため）", (1, 12), (1, 16)),
    ('pl.col("a").shift()', ".shift は使えません（ほかの行を読むため）", (1, 12), (1, 17)),
    ('pl.col("a").cum_sum()', ".cum_sum は使えません（ほかの行を読むため）", (1, 12), (1, 19)),
    ('pl.col("a").rolling_mean(3)', ".rolling_mean は使えません（ほかの行を読むため）", (1, 12), (1, 24)),
    ('pl.col("a").is_nul()', ".is_nul は使えません。.is_null のことですか？", (1, 12), (1, 18)),
    ('pl.col("a").str.contans("x")', ".str.contans は使えません。.str.contains のことですか？", (1, 16), (1, 23)),
    ('pl.col("a").str.to_lower()', ".str.to_lower は使えません。.str.to_lowercase のことですか？", (1, 16), (1, 24)),
    ('pl.col("a").__class__', ".__class__ は使えません", (1, 12), (1, 21)),
    ('__import__("os").system("x")', ".system は使えません", (1, 17), (1, 23)),
    ('os.system("x")', "os.system は使えません", (1, 3), (1, 9)),
    ('pl.col(os)', 'pl.col には pl.col("温度") のように列名を 1 つ書いてください', (1, 0), (1, 10)),
    ('pl.read_csv("x")', "pl.read_csv は使えません", (1, 3), (1, 11)),
    ('(pl.col("a") + x)', 'x は使えません。列は pl.col("x") と書いてください', (1, 15), (1, 16)),
    ('pl.col("a", "b")', 'pl.col には pl.col("温度") のように列名を 1 つ書いてください', (1, 0), (1, 16)),
    ('pl.col("^a.*$")', 'pl.col に正規表現は書けません。列を 1 つずつ pl.col("…") で書いてください', (1, 0), (1, 15)),
    ('pl.col(pl.Float64)', 'pl.col には pl.col("温度") のように列名を 1 つ書いてください', (1, 0), (1, 18)),
    (
        '((pl.col("a") > 1) and (pl.col("b") > 1))',
        "and・or は使えません。( ) で囲んだ条件を &（かつ）・|（または）でつないでください",
        (1, 1),
        (1, 40),
    ),
    ('(not pl.col("a"))', "not は使えません。条件を反転するときは ~(条件) と書いてください", (1, 1), (1, 16)),
    (
        '(pl.col("hoge")>=300 & pl.col("hage")>=300)',
        '比較を & や | でつなぐときは、比較をそれぞれ ( ) で囲んでください。例：(pl.col("a") >= 1) & (pl.col("b") >= 1)',
        (1, 1),
        (1, 42),
    ),
    (
        '(pl.col("a") > 1 | pl.col("b") > 1)',
        '比較を & や | でつなぐときは、比較をそれぞれ ( ) で囲んでください。例：(pl.col("a") >= 1) & (pl.col("b") >= 1)',
        (1, 1),
        (1, 34),
    ),
    (
        '(1 < pl.col("a") < 3)',
        "a < b < c とは書けません。(a < b) & (b < c) か .is_between(a, c) と書いてください",
        (1, 1),
        (1, 20),
    ),
    ('(pl.col("a") in [1])', "in は使えません。.is_in([...]) と書いてください", (1, 1), (1, 19)),
    ('(pl.col("a") not in [1])', "in は使えません。.is_in([...]) と書いてください", (1, 1), (1, 23)),
    ('(pl.col("a") is None)', "is は使えません。.is_null()・.is_not_null() か == を書いてください", (1, 1), (1, 20)),
    ('pl.col("a").is_in([1, 2])[0]', "[ ] の添字は使えません", (1, 0), (1, 28)),
    ('(pl.col("a") + {1})', "{ } は使えません", (1, 15), (1, 18)),
    ('(pl.col("a") + {"x": 1})', "{ } は使えません", (1, 15), (1, 23)),
    ('(pl.col("a") + (lambda: 1))', "lambda は使えません", (1, 16), (1, 25)),
    (
        '(pl.col("a") if True else 1)',
        "a if 条件 else b は使えません。pl.when(条件).then(a).otherwise(b) と書いてください",
        (1, 1),
        (1, 27),
    ),
    ('pl.col("a").str.contains(f"x")', "f 文字列は使えません", (1, 25), (1, 29)),
    ('(pl.col("a") + [x for x in [1]])', "この書き方は使えません", (1, 15), (1, 31)),
    ('(pl.col("a") + ...)', "この値は使えません。文字・数・True・False・None を書いてください", (1, 15), (1, 18)),
    ('pl.lit(1)', 'pl.col("…") で列を 1 つ以上読んでください（列を読まない式はフラグにできません）', None, None),
    ('pl.col("a").round(**{"decimals": 1})', "**{...} は使えません", (1, 18), (1, 35)),
    ('pl.col("a").cast(pl.Int64, wrap=True)', "引数 wrap= は使えません", (1, 27), (1, 36)),
    ('(lambda: 1)()', "pl. の付かない関数は呼べません", (1, 0), (1, 13)),
    ('pl.col("a").round(*[1])', "*[...] の展開は使えません", (1, 18), (1, 22)),
    ('pl.col("a").is_in(pl.col("b"))', IS_IN, (1, 0), (1, 30)),
    ('pl.col("a").is_in([pl.col("b")])', IS_IN, (1, 0), (1, 32)),
    ('pl.col("a").is_in([1], True)', IS_IN, (1, 0), (1, 28)),
    ('pl.col("a").is_in([-pl.col("b")])', IS_IN, (1, 0), (1, 33)),
    ('pl.col("a").is_in([-"x"])', IS_IN, (1, 0), (1, 25)),
    ('pl.col("a").fill_null(None, "forward")', FILL_NULL, (1, 0), (1, 38)),
    ('pl.col("a").fill_null()', FILL_NULL, (1, 0), (1, 23)),
    (
        'pl.when(pl.col("a") > 1).then("aaa").otherwise(pl.lit("b"))',
        '文字の値は pl.lit("aaa") と書いてください（そのままでは列名として読まれます）',
        (1, 30),
        (1, 35),
    ),
    (
        'pl.when(pl.col("a") > 1)\n  .then(pl.lit("aaa"))\n  .otherwise("b\\"c")',
        '文字の値は pl.lit("b\\"c") と書いてください（そのままでは列名として読まれます）',
        (3, 13),
        (3, 19),
    ),
    ('(pl.col("a") @ pl.col("b"))', "演算子 @ は使えません", (1, 1), (1, 26)),
    ('(pl.col("a") << 1)', "演算子 << は使えません", (1, 1), (1, 17)),
    ('(pl.col("a") ^ pl.col("b"))', "演算子 ^ は使えません", (1, 1), (1, 26)),
]


@pytest.mark.parametrize(("text", "message", "start", "end"), REFUSED)
def test_what_the_allow_list_lacks_is_refused_where_it_is(
    text: str, message: str, start: tuple[int, int] | None, end: tuple[int, int] | None
) -> None:
    """Anything the allow list lacks is refused with a message and, when a node is to blame, its place in the text as written (a method's at its name)."""
    with pytest.raises(ExpressionError) as caught:
        check_expression(text)
    assert caught.value.message == message
    assert caught.value.start == (None if start is None else Position(*start))
    assert caught.value.end == (None if end is None else Position(*end))


def test_a_syntax_error_is_told_where_it_is_written() -> None:
    """A syntax error is told at its line and column of the text as written, not of the text read in parentheses."""
    with pytest.raises(ExpressionError) as caught:
        check_expression('pl.when(pl.col("a") > 1)\n  .then(pl.lit("x"))\n  .otherwise(pl.lit(1x))')
    assert caught.value.message == "書き方が正しくありません（invalid decimal literal）"
    assert caught.value.start.line == 3
    assert caught.value.start.column >= 20
    assert caught.value.end.column > caught.value.start.column


@pytest.mark.parametrize(
    ("text", "message", "end"),
    [
        ("pl.", "書き方が正しくありません（invalid syntax）", (1, 3)),
        ('pl.col("a")\n  .', "書き方が正しくありません（invalid syntax）", (2, 3)),
    ],
)
def test_an_unfinished_expression_is_told_at_its_end(text: str, message: str, end: tuple[int, int]) -> None:
    """An expression ending unfinished, as it is typed, is told at the end of the text, not at its first character."""
    with pytest.raises(ExpressionError) as caught:
        check_expression(text)
    assert caught.value.message == message
    assert caught.value.start == caught.value.end == Position(*end)


@pytest.mark.parametrize(
    ("text", "message", "start", "end"),
    [
        ("pl.col(", "( が閉じていません", (1, 6), (1, 7)),
        ('pl.col("a"', "( が閉じていません", (1, 6), (1, 7)),
        ('pl.when(pl.col("a(") > 1', "( が閉じていません", (1, 7), (1, 8)),
        ('pl.when(pl.col("a") == """x\\"""(y"""', "( が閉じていません", (1, 7), (1, 8)),
        ('pl.when(\n  pl.col("a") > 1\n  .then(pl.lit(1))', "( が閉じていません", (1, 7), (1, 8)),
        ('pl.col("a"))', ") に対応する開き括弧がありません", (1, 11), (1, 12)),
        ('pl.col("a") # (\n)', ") に対応する開き括弧がありません", (2, 0), (2, 1)),
        ('pl.col("a"].is_null()', "括弧の種類が合いません（( と ]）", (1, 10), (1, 11)),
        ('pl.col("a" 1)', "カンマが抜けていませんか？", (1, 7), (1, 12)),
        ('pl.col("a)', "文字列の引用符が閉じていません", (1, 7), (1, 8)),
        ('(pl.col("a") >>> 1)', "書き方が正しくありません（invalid syntax）", (1, 15), (1, 16)),
    ],
)
def test_a_syntax_error_is_told_in_japanese_at_its_bracket(
    text: str, message: str, start: tuple[int, int], end: tuple[int, int]
) -> None:
    """Syntax errors often met are told in Japanese; a bracket left open or closing none is told at that bracket of the text (one character), strings and comments not counted."""
    with pytest.raises(ExpressionError) as caught:
        check_expression(text)
    assert caught.value.message == message
    assert caught.value.start == Position(*start)
    assert caught.value.end == Position(*end)


def test_a_place_is_counted_in_characters() -> None:
    """A place after non-ASCII text is counted in characters, not in UTF-8 bytes."""
    with pytest.raises(ExpressionError) as caught:
        check_expression('(pl.col("温度") + pl.col("湿度").mean())')
    assert caught.value.start == Position(1, 29)
    assert caught.value.end == Position(1, 33)


def test_the_places_of_the_columns() -> None:
    """Each column read is placed at its first ``pl.col``, on the line it is written."""
    checked = check_expression('pl.when(pl.col("a") > 1)\n  .then(pl.col("b"))\n  .otherwise(pl.col("a"))')
    assert checked.places == {
        "a": (Position(1, 8), Position(1, 19)),
        "b": (Position(2, 8), Position(2, 19)),
    }


def test_the_length_is_bounded() -> None:
    """An expression longer than the limit is refused before it is read."""
    text = 'pl.col("a")' + " " * MAX_LENGTH
    with pytest.raises(ExpressionError, match="10,000 文字まで"):
        check_expression(text)
