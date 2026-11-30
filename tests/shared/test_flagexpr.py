"""The expressions of the flags by expression: what the allow list lets through, and where it tells a refusal (`ddviz.shared.flagexpr`, Issue #404)."""

from __future__ import annotations

import pytest

from ddviz.shared.flagexpr import (
    MAX_LENGTH,
    ExpressionError,
    Position,
    check_expression,
)

#: Expressions written as polars code is, with their name and the columns they read.
ALLOWED = [
    (
        'pl.when((pl.col("a") > 10) & (pl.col("b") == "x"))\n  .then(pl.lit("hot"))\n  .otherwise(pl.lit("cold"))\n  .alias("heat")',
        "heat",
        ["a", "b"],
    ),
    ('pl.col("a").is_between(1, 3, closed="left").alias("f")', "f", ["a"]),
    ('pl.col("a").is_in([1, 2, None]).alias("f")', "f", ["a"]),
    ('pl.col("a").is_in([-1, +2]).alias("f")', "f", ["a"]),
    ('pl.col("a").is_in((-1.5, 2.0)).alias("f")', "f", ["a"]),
    ('(~pl.col("a").is_null() | (pl.col("b") != "x")).alias("f")', "f", ["a", "b"]),
    ('pl.col("s").str.contains("ab", literal=True).alias("f")', "f", ["s"]),
    ('pl.col("s").str.to_lowercase().str.starts_with("a").alias("f")', "f", ["s"]),
    ('pl.col("t").dt.year().cast(pl.String).alias("f")', "f", ["t"]),
    ('(pl.col("t") >= pl.datetime(2026, 10, 31)).alias("f")', "f", ["t"]),
    ('(pl.col("a") * 2 + -pl.col("b") ** 2 // 3 % 4 - 1 / 2).abs().round(decimals=1).alias("f")', "f", ["a", "b"]),
    ('pl.col("a").cast(pl.Int64, strict=False).fill_null(0).alias("f")', "f", ["a"]),
    ('pl.col("a").log(base=10).sqrt().exp().floor().ceil().log10().alias("f")', "f", ["a"]),
    ('pl.col("温度").alias("高い")', "高い", ["温度"]),
    ('pl.col("a").alias("")', "", ["a"]),
]


@pytest.mark.parametrize(("text", "name", "columns"), ALLOWED)
def test_an_expression_of_the_allow_list_is_read(text: str, name: str, columns: list[str]) -> None:
    """Functions, methods, operators and constants of the allow list go through, lines broken before a method; the name is the ``.alias``."""
    checked = check_expression(text)
    assert (checked.name, checked.columns) == (name, columns)


#: Expressions refused, with the message and where it is told.
REFUSED = [
    ("", "式を書いてください", None, None),
    ("   \n ", "式を書いてください", None, None),
    ('pl.col("a")', '末尾に .alias("列名") を書いてください', None, None),
    ('pl.col("a").alias(1)', ".alias には列名の文字列を 1 つ書いてください", (1, 0), (1, 20)),
    ('pl.col("a").alias("x").alias("y")', "使えないメソッドです：alias", (1, 12), (1, 17)),
    ('pl.col("a").mean().alias("m")', "使えないメソッドです：mean", (1, 12), (1, 16)),
    ('pl.col("a").over("b").alias("m")', "使えないメソッドです：over", (1, 12), (1, 16)),
    ('pl.col("a").shift().alias("m")', "使えないメソッドです：shift", (1, 12), (1, 17)),
    ('pl.col("a").str.contans("x").alias("c")', "使えないメソッドです：str.contans", (1, 16), (1, 23)),
    ('pl.col("a").__class__.alias("c")', "使えないメソッドです：__class__", (1, 12), (1, 21)),
    ('__import__("os").system("x").alias("a")', "使えないメソッドです：system", (1, 17), (1, 23)),
    ('os.system("x").alias("a")', "使えない名前です：os.system", (1, 3), (1, 9)),
    ('pl.col(os).alias("a")', "pl.col には列名の文字列を 1 つ書いてください", (1, 0), (1, 10)),
    ('pl.read_csv("x").alias("a")', "使えない名前です：pl.read_csv", (1, 3), (1, 11)),
    ('(pl.col("a") + x).alias("a")', "使えない名前です：x", (1, 15), (1, 16)),
    ('pl.col("a", "b").alias("y")', "pl.col には列名の文字列を 1 つ書いてください", (1, 0), (1, 16)),
    ('pl.col("^a.*$").alias("y")', "pl.col に正規表現は書けません", (1, 0), (1, 15)),
    ('pl.col(pl.Float64).alias("y")', "pl.col には列名の文字列を 1 つ書いてください", (1, 0), (1, 18)),
    ('((pl.col("a") > 1) and (pl.col("b") > 1)).alias("y")', "and・or は使えません。& と | を書いてください", (1, 1), (1, 40)),
    ('(not pl.col("a")).alias("y")', "not は使えません。~ を書いてください", (1, 1), (1, 16)),
    ('(1 < pl.col("a") < 3).alias("y")', "比較は 1 つずつ書いてください（a < b < c、in、is は使えません）", (1, 1), (1, 20)),
    ('pl.col("a").is_in([1, 2])[0].alias("y")', "使えない書き方です：Subscript", (1, 0), (1, 28)),
    ('pl.lit(1).alias("y")', "pl.col で列を 1 つ以上使ってください", None, None),
    ('pl.col("a").round(**{"decimals": 1}).alias("y")', "使えない引数です：**", (1, 18), (1, 35)),
    ('pl.col("a").cast(pl.Int64, wrap=True).alias("y")', "使えない引数です：wrap", (1, 27), (1, 36)),
    ('(lambda: 1)().alias("y")', "使えない書き方です：呼び出し", (1, 0), (1, 13)),
    ('pl.col("a").round(*[1]).alias("y")', "使えない書き方です：*", (1, 18), (1, 22)),
    ('pl.col("a").is_in(pl.col("b")).alias("f")', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 30)),
    ('pl.col("a").is_in([pl.col("b")]).alias("f")', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 32)),
    ('pl.col("a").is_in([1], True).alias("f")', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 28)),
    ('pl.col("a").is_in([-pl.col("b")]).alias("f")', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 33)),
    ('pl.col("a").is_in([-"x"]).alias("f")', "is_in には定数のリストを 1 つ書いてください", (1, 0), (1, 25)),
    ('pl.col("a").fill_null(None, "forward").alias("f")', "fill_null には値を 1 つ書いてください", (1, 0), (1, 38)),
    ('pl.col("a").fill_null().alias("f")', "fill_null には値を 1 つ書いてください", (1, 0), (1, 23)),
    ('(pl.col("a") @ pl.col("b")).alias("y")', "使えない演算子です：MatMult", (1, 1), (1, 26)),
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
        check_expression('pl.when(pl.col("a") > 1)\n  .then(pl.lit("x"))\n  .otherwise(pl.lit(1x))\n  .alias("f")')
    assert caught.value.message == "invalid decimal literal"
    assert caught.value.start.line == 3
    assert caught.value.start.column >= 20
    assert caught.value.end.column > caught.value.start.column


def test_a_place_is_counted_in_characters() -> None:
    """A place after non-ASCII text is counted in characters, not in UTF-8 bytes."""
    with pytest.raises(ExpressionError) as caught:
        check_expression('(pl.col("温度") + pl.col("湿度").mean()).alias("f")')
    assert caught.value.start == Position(1, 29)
    assert caught.value.end == Position(1, 33)


def test_the_places_of_the_columns() -> None:
    """Each column read is placed at its first ``pl.col``, on the line it is written."""
    checked = check_expression('pl.when(pl.col("a") > 1)\n  .then(pl.col("b"))\n  .otherwise(pl.col("a"))\n  .alias("f")')
    assert checked.places == {
        "a": (Position(1, 8), Position(1, 19)),
        "b": (Position(2, 8), Position(2, 19)),
    }


def test_the_length_is_bounded() -> None:
    """An expression longer than the limit is refused before it is read."""
    text = 'pl.col("a").alias("f")' + " " * MAX_LENGTH
    with pytest.raises(ExpressionError, match="10,000 文字まで"):
        check_expression(text)
