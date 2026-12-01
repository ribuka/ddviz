"""The expressions of the flags by expression: what the allow list lets through, and where it tells a refusal (`ddviz.shared.flagexpr`, Issue #404)."""

from __future__ import annotations

import pytest

from ddviz.shared.flagexpr import (
    MAX_LENGTH,
    ExpressionError,
    Position,
    check_expression,
)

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
    ('pl.col("a").mean()', "使えないメソッドです：mean", (1, 12), (1, 16)),
    ('pl.col("a").over("b")', "使えないメソッドです：over", (1, 12), (1, 16)),
    ('pl.col("a").shift()', "使えないメソッドです：shift", (1, 12), (1, 17)),
    ('pl.col("a").str.contans("x")', "使えないメソッドです：str.contans", (1, 16), (1, 23)),
    ('pl.col("a").__class__', "使えないメソッドです：__class__", (1, 12), (1, 21)),
    ('__import__("os").system("x")', "使えないメソッドです：system", (1, 17), (1, 23)),
    ('os.system("x")', "使えない名前です：os.system", (1, 3), (1, 9)),
    ('pl.col(os)', "pl.col には列名の文字列を 1 つ書いてください", (1, 0), (1, 10)),
    ('pl.read_csv("x")', "使えない名前です：pl.read_csv", (1, 3), (1, 11)),
    ('(pl.col("a") + x)', "使えない名前です：x", (1, 15), (1, 16)),
    ('pl.col("a", "b")', "pl.col には列名の文字列を 1 つ書いてください", (1, 0), (1, 16)),
    ('pl.col("^a.*$")', "pl.col に正規表現は書けません", (1, 0), (1, 15)),
    ('pl.col(pl.Float64)', "pl.col には列名の文字列を 1 つ書いてください", (1, 0), (1, 18)),
    ('((pl.col("a") > 1) and (pl.col("b") > 1))', "and・or は使えません。& と | を書いてください", (1, 1), (1, 40)),
    ('(not pl.col("a"))', "not は使えません。~ を書いてください", (1, 1), (1, 16)),
    ('(1 < pl.col("a") < 3)', "比較は 1 つずつ書いてください（a < b < c、in、is は使えません）", (1, 1), (1, 20)),
    ('pl.col("a").is_in([1, 2])[0]', "使えない書き方です：Subscript", (1, 0), (1, 28)),
    ('pl.lit(1)', "pl.col で列を 1 つ以上使ってください", None, None),
    ('pl.col("a").round(**{"decimals": 1})', "使えない引数です：**", (1, 18), (1, 35)),
    ('pl.col("a").cast(pl.Int64, wrap=True)', "使えない引数です：wrap", (1, 27), (1, 36)),
    ('(lambda: 1)()', "使えない書き方です：呼び出し", (1, 0), (1, 13)),
    ('pl.col("a").round(*[1])', "使えない書き方です：*", (1, 18), (1, 22)),
    ('pl.col("a").is_in(pl.col("b"))', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 30)),
    ('pl.col("a").is_in([pl.col("b")])', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 32)),
    ('pl.col("a").is_in([1], True)', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 28)),
    ('pl.col("a").is_in([-pl.col("b")])', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 33)),
    ('pl.col("a").is_in([-"x"])', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 25)),
    ('pl.col("a").fill_null(None, "forward")', "fill_null には値を 1 つ書いてください", (1, 0), (1, 38)),
    ('pl.col("a").fill_null()', "fill_null には値を 1 つ書いてください", (1, 0), (1, 23)),
    ('(pl.col("a") @ pl.col("b"))', "使えない演算子です：MatMult", (1, 1), (1, 26)),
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
    assert caught.value.message == "invalid decimal literal"
    assert caught.value.start.line == 3
    assert caught.value.start.column >= 20
    assert caught.value.end.column > caught.value.start.column


@pytest.mark.parametrize(
    ("text", "message", "end"),
    [
        ("pl.", "invalid syntax", (1, 3)),
        ('pl.col("a")\n  .', "invalid syntax", (2, 3)),
        ("pl.col(", "'(' was never closed", (1, 7)),
    ],
)
def test_an_unfinished_expression_is_told_at_its_end(text: str, message: str, end: tuple[int, int]) -> None:
    """An expression ending unfinished, as it is typed, is told at the end of the text, not at its first character."""
    with pytest.raises(ExpressionError) as caught:
        check_expression(text)
    assert caught.value.message == message
    assert caught.value.start == caught.value.end == Position(*end)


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
