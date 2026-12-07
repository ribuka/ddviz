"""The expressions of the flags by expression: what the allow list lets through, and where it tells a refusal (`ddcommon.shared.flagexpr`, Issue #404)."""

from __future__ import annotations

import tracemalloc

import pytest

from ddcommon.shared.flagexpr import (
    KEYWORDS,
    MAX_LENGTH,
    METHODS,
    NAMESPACES,
    PL_FUNCTIONS,
    ExpressionError,
    Position,
    check_expression,
)

IS_IN = "is_in には [1, 2, 3] のように定数のリストを 1 つ書いてください"
FILL_NULL = "fill_null には 0 のように埋める値を 1 つ書いてください"
SPLIT = 'split には "/" のように区切りの文字を 1 つ書いてください'
SPLITN = 'splitn には "/", 3 のように区切りの文字と個数（1 以上の整数）を書いてください'
GET = "list.get には 2 や -1 のように位置の整数を 1 つ書いてください"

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
    # Issue #414: the methods of the operators.
    ('pl.col("a").ge(1).and_(pl.col("b").gt(2)).or_(pl.col("a").le(3)).xor(pl.col("b").lt(4)).not_()', ["a", "b"]),
    ('pl.col("a").eq(1).ne(True).eq_missing(None).ne_missing(False)', ["a"]),
    ('pl.col("a").add(1).sub(2).mul(3).truediv(4).floordiv(5).mod(6).pow(2).neg()', ["a"]),
    ('((pl.col("a") > 1) ^ (pl.col("b") > 1))', ["a", "b"]),
    # Issue #414: what is worked out within a row.
    ('pl.col("a").clip(lower_bound=0, upper_bound=pl.col("b")).sign().round_sig_figs(2).cbrt()', ["a", "b"]),
    ('pl.col("a").fill_nan(0).is_nan().is_not_nan()', ["a"]),
    ('pl.col("a").is_finite() & pl.col("a").is_infinite()', ["a"]),
    ('pl.col("s").replace({"a": "b", "c": None})', ["s"]),
    ('pl.col("s").replace(["a", "b"], ["c", "d"])', ["s"]),
    ('pl.col("a").replace(-1, 0)', ["a"]),
    ('pl.col("s").replace_strict({"a": 1}, default=pl.col("a"), return_dtype=pl.Int64)', ["s", "a"]),
    ('pl.coalesce(pl.col("a"), pl.col("b"), 0)', ["a", "b"]),
    ('pl.all_horizontal(pl.col("a") > 1, pl.col("b") > 1) | pl.any_horizontal(pl.col("a").is_null())', ["a", "b"]),
    ('pl.min_horizontal(pl.col("a"), 1) + pl.max_horizontal(pl.col("a"), 2) + pl.sum_horizontal(pl.col("a")) + pl.mean_horizontal(pl.col("a"), ignore_nulls=True)', ["a"]),
    ('pl.concat_str([pl.col("s"), pl.col("a")], separator="-", ignore_nulls=True)', ["s", "a"]),
    ('pl.format("{}-{}", pl.col("s"), pl.col("a"))', ["s", "a"]),
    ('pl.col("s").str.replace("a", "b", literal=True, n=2).str.replace_all("c", "d").str.strip_chars()', ["s"]),
    ('pl.col("s").str.strip_chars_start("x").str.strip_chars_end("y").str.zfill(5).str.pad_start(6, fill_char="0")', ["s"]),
    ('pl.col("s").str.pad_end(7).str.head(3).str.tail(2).str.reverse().str.len_bytes()', ["s"]),
    ('pl.col("s").str.count_matches("a") + pl.col("s").str.find("b") + pl.col("s").str.to_integer(base=16, strict=False)', ["s"]),
    ('pl.col("s").str.extract("([0-9]+)", 1).str.contains_any(["a", "b"])', ["s"]),
    ('pl.col("s").str.strptime(pl.Datetime, "%Y-%m-%d %H", strict=False, exact=True)', ["s"]),
    ('pl.col("s").str.strptime(pl.Date, format="%Y-%m-%d")', ["s"]),
    ('pl.col("s").str.to_date("%Y-%m-%d").dt.quarter() + pl.col("s").str.to_datetime(format="%Y").dt.week()', ["s"]),
    ('pl.col("t").dt.ordinal_day() + pl.col("t").dt.millisecond() + pl.col("t").dt.microsecond() + pl.col("t").dt.nanosecond()', ["t"]),
    ('pl.col("t").dt.iso_year() + pl.col("t").dt.is_leap_year().cast(pl.Int8)', ["t"]),
    ('pl.col("t").dt.strftime("%Y-%m") + pl.col("t").dt.to_string("%d")', ["t"]),
    ('pl.col("t").dt.truncate("1h").dt.round(every="1d").dt.month_start().dt.month_end().dt.offset_by("1d")', ["t"]),
    ('pl.col("t").dt.epoch(time_unit="s") + pl.col("t").dt.timestamp("ms")', ["t"]),
    ('(pl.col("t") + pl.duration(weeks=1, days=2, hours=3, minutes=4, seconds=5))', ["t"]),
    ('(pl.col("t") - pl.duration(milliseconds=1, microseconds=2, nanoseconds=3, time_unit="ns"))', ["t"]),
    ('pl.col("d").dt.total_days() + pl.col("d").dt.total_hours() + pl.col("d").dt.total_minutes() + pl.col("d").dt.total_seconds()', ["d"]),
    ('pl.col("a")', ["a"]),
    # Issue #444: a piece of str.split or str.splitn, taken right after it.
    ('pl.col("s").str.split("/").list.get(2)', ["s"]),
    ('pl.col("s").str.split("/").list.get(-1).str.to_uppercase()', ["s"]),
    (
        'pl.when(pl.col("s").str.split("/").list.len() > 3)\n  .then(pl.col("s").str.split("/").list.first())\n  .otherwise(pl.col("t").str.split("-").list.last())',
        ["s", "t"],
    ),
    ('pl.col("s").str.to_lowercase().str.split("").list.get(+0).str.split("x").list.get(0)', ["s"]),
    ('pl.col("s").str.splitn("/", 3).struct.field("field_2")', ["s"]),
    ('pl.col("s").str.splitn("/", 1).struct.field("field_0").str.len_chars()', ["s"]),
    ('pl.col("s").str.splitn("/", 1000000).struct.field("field_999999")', ["s"]),
]


@pytest.mark.parametrize(("text", "columns"), ALLOWED)
def test_an_expression_of_the_allow_list_is_read(text: str, columns: list[str]) -> None:
    """Functions, methods, operators and constants of the allow list go through, lines broken before a method."""
    assert check_expression(text).columns == columns


#: The names Issue #414 added to the allow list, each written in an expression of `ALLOWED`.
ADDED = {
    "methods": "ge gt le lt eq ne and_ or_ not_ xor add sub mul truediv floordiv mod pow neg clip sign round_sig_figs cbrt is_nan is_not_nan is_finite is_infinite fill_nan eq_missing ne_missing replace replace_strict",
    "pl": "coalesce all_horizontal any_horizontal min_horizontal max_horizontal sum_horizontal mean_horizontal concat_str format",
    "str": "replace replace_all strip_chars strip_chars_start strip_chars_end len_bytes to_integer strptime to_date to_datetime zfill pad_start pad_end head tail count_matches extract find contains_any reverse",
    "dt": "quarter week ordinal_day millisecond microsecond nanosecond iso_year is_leap_year strftime to_string truncate round month_start month_end offset_by epoch timestamp total_days total_hours total_minutes total_seconds",
    "keywords": "default return_dtype lower_bound upper_bound format exact n fill_char separator ignore_nulls every time_unit weeks days hours minutes seconds milliseconds microseconds nanoseconds",
    # Issue #444.
    "pieces": "str.split str.splitn list.get list.first list.last list.len struct.field",
}


def test_every_name_added_is_written_and_allowed() -> None:
    """Each name Issue #414 and Issue #444 added is in the allow list and written in some expression that goes through."""
    written = "\n".join(text for text, _ in ALLOWED)
    forms = {
        "methods": (METHODS, lambda n: f".{n}("),
        "pl": (PL_FUNCTIONS, lambda n: f"pl.{n}("),
        "str": (NAMESPACES["str"], lambda n: f".str.{n}("),
        "dt": (NAMESPACES["dt"], lambda n: f".dt.{n}("),
        "keywords": (KEYWORDS, lambda n: f"{n}="),
    }
    for kind, added in ADDED.items():
        for name in added.split():
            if kind == "pieces":
                namespace, method = name.split(".")
                assert method in NAMESPACES[namespace], name
                assert f".{name}(" in written, name
                continue
            allowed, form = forms[kind]
            assert name in allowed, (kind, name)
            assert form(name) in written, (kind, name)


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
    ('(pl.col("a") >> 1)', "演算子 >> は使えません", (1, 1), (1, 17)),
    # Issue #414: what reads other rows or differs by file.
    ('pl.col("a").replace(pl.col("b"), 1)', 'replace には {"a": "b"} のように、定数か、定数のリスト・辞書を書いてください', (1, 0), (1, 35)),
    ('pl.col("a").replace([1], [pl.col("b")])', 'replace には {"a": "b"} のように、定数か、定数のリスト・辞書を書いてください', (1, 0), (1, 39)),
    ('pl.col("a").replace({"a": pl.col("b")})', 'replace には {"a": "b"} のように、定数か、定数のリスト・辞書を書いてください', (1, 0), (1, 39)),
    ('pl.col("a").replace({**{"a": 1}})', 'replace には {"a": "b"} のように、定数か、定数のリスト・辞書を書いてください', (1, 0), (1, 33)),
    ('pl.col("a").replace(1, 2, 3)', 'replace には {"a": "b"} のように、定数か、定数のリスト・辞書を書いてください', (1, 0), (1, 28)),
    ('pl.col("a").replace_strict(pl.col("b"))', 'replace_strict には {"a": "b"} のように、定数か、定数のリスト・辞書を書いてください', (1, 0), (1, 39)),
    ('pl.lit({"a": 1}) + pl.col("a")', "{ } は使えません", (1, 7), (1, 15)),
    ('pl.col("s").str.strptime(pl.Date)', 'strptime には "%Y-%m-%d" のように書式（format）を書いてください', (1, 0), (1, 33)),
    ('pl.col("s").str.strptime(pl.Date, strict=False)', 'strptime には "%Y-%m-%d" のように書式（format）を書いてください', (1, 0), (1, 47)),
    ('pl.col("s").str.to_date()', 'to_date には "%Y-%m-%d" のように書式（format）を書いてください', (1, 0), (1, 25)),
    ('pl.col("s").str.to_datetime(strict=False)', 'to_datetime には "%Y-%m-%d" のように書式（format）を書いてください', (1, 0), (1, 41)),
    ('pl.col("s").str.to_date(pl.col("f"))', 'to_date には "%Y-%m-%d" のように書式（format）を書いてください', (1, 0), (1, 36)),
    # Issue #444: the pieces of str.split and str.splitn only as one of them, right after.
    (
        'pl.col("s").str.split(",")',
        ".str.split の直後に .list.get(n)・.list.first()・.list.last()・.list.len() を書いてください",
        (1, 16),
        (1, 21),
    ),
    ('pl.col("s").str.splitn("/", 3)', '.str.splitn の直後に .struct.field("field_k") を書いてください', (1, 16), (1, 22)),
    (
        'pl.col("s").str.split(",").is_null()',
        ".str.split の直後に .list.get(n)・.list.first()・.list.last()・.list.len() を書いてください",
        (1, 16),
        (1, 21),
    ),
    ('pl.col("s").list.get(0)', ".list.get は .str.split(…) の直後にだけ書けます", (1, 17), (1, 20)),
    (
        'pl.col("s").str.splitn("/", 2).list.get(0)',
        ".list.get は .str.split(…) の直後にだけ書けます",
        (1, 36),
        (1, 39),
    ),
    (
        'pl.col("s").str.split("/").struct.field("field_0")',
        ".struct.field は .str.splitn(…) の直後にだけ書けます",
        (1, 34),
        (1, 39),
    ),
    ('pl.col("s").str.split("/").list.join("-")', ".list.join は使えません", (1, 32), (1, 36)),
    ('pl.col("s").str.splitn("/", 2).struct.unnest()', ".struct.unnest は使えません", (1, 38), (1, 44)),
    ('pl.col("s").str.split_exact("/", 2)', ".str.split_exact は使えません", (1, 16), (1, 27)),
    ('pl.col("s").str.split("/").list.get(pl.col("a"))', GET, (1, 0), (1, 48)),
    ('pl.col("s").str.split("/").list.get(1.0)', GET, (1, 0), (1, 40)),
    ('pl.col("s").str.split("/").list.get(True)', GET, (1, 0), (1, 41)),
    ('pl.col("s").str.split("/").list.get(1, null_on_oob=False)', GET, (1, 0), (1, 57)),
    ('pl.col("s").str.split("/").list.first(1)', "list.first には引数を書きません", (1, 0), (1, 40)),
    ('pl.col("s").str.split(pl.col("a")).list.get(1)', SPLIT, (1, 0), (1, 34)),
    ('pl.col("s").str.split("/", inclusive=True).list.get(1)', SPLIT, (1, 0), (1, 42)),
    ('pl.col("s").str.splitn("/", 0).struct.field("field_0")', SPLITN, (1, 0), (1, 30)),
    ('pl.col("s").str.splitn("/", True).struct.field("field_0")', SPLITN, (1, 0), (1, 33)),
    ('pl.col("s").str.splitn("/", n=2).struct.field("field_0")', SPLITN, (1, 0), (1, 32)),
    (
        'pl.col("s").str.splitn("/", 3).struct.field("field_3")',
        'struct.field には "field_0"〜"field_2" のどれかを 1 つ書いてください',
        (1, 0),
        (1, 54),
    ),
    (
        'pl.col("s").str.splitn("/", 3).struct.field("field_02")',
        'struct.field には "field_0"〜"field_2" のどれかを 1 つ書いてください',
        (1, 0),
        (1, 55),
    ),
    (
        'pl.col("s").str.splitn("/", 1).struct.field(0)',
        'struct.field には "field_0" のどれかを 1 つ書いてください',
        (1, 0),
        (1, 46),
    ),
    ('pl.col("a").sin()', ".sin は使えません。.sign のことですか？", (1, 12), (1, 15)),
    ('pl.col("a").map_elements(1)', ".map_elements は使えません", (1, 12), (1, 24)),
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


def test_a_field_of_many_is_checked_without_listing_them() -> None:
    """``struct.field`` of ``str.splitn`` of a large count is checked by its name, not against a list of every field (PR #455 review)."""
    tracemalloc.start()
    check_expression('pl.col("s").str.splitn("/", 1000000000).struct.field("field_999999999")')
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 1_000_000


def test_a_field_of_too_many_digits_is_refused() -> None:
    """A field written with more digits than Python reads as an integer is refused as out of range, not raised."""
    with pytest.raises(ExpressionError) as caught:
        check_expression(f'pl.col("s").str.splitn("/", 3).struct.field("field_{'9' * 5000}")')
    assert caught.value.message == 'struct.field には "field_0"〜"field_2" のどれかを 1 つ書いてください'
