"""The allow list of the flags by expression as a table, with what each item does and what may not be written (Issue #414).

The check (`ddcommon.shared.flagexpr`) takes the names it lets through from
this table, and the dialog lists the same table (``GET /api/flags/allowed``),
so that what is listed and what is checked never differ. Every item is
worked out within one row: a flag's part is written per file, so anything
reading other rows (an aggregation, a window, a shift) would give a value
per file; those are listed as refused instead.
"""

from __future__ import annotations

from dataclasses import dataclass

# The kinds of the items, in the order listed.
PL_FUNCTION = "pl の関数"
TYPE = "型"
OPERATOR = "演算子"
METHOD = "メソッド"
STR_METHOD = ".str のメソッド"
LIST_METHOD = ".list のメソッド"
STRUCT_METHOD = ".struct のメソッド"
DT_METHOD = ".dt のメソッド"
KEYWORD = "キーワード引数"
KINDS = (PL_FUNCTION, TYPE, OPERATOR, METHOD, STR_METHOD, LIST_METHOD, STRUCT_METHOD, DT_METHOD, KEYWORD)


@dataclass(frozen=True)
class Allowed:
    """An item of the allow list.

    Attributes
    ----------
    kind : str
        One of `KINDS`.
    name : str
        As it is written: ``pl.col``, ``pl.Int64``, ``>=``, ``.ge``,
        ``.str.replace``, ``.list.get``, ``.dt.quarter``, ``literal=``.
    text : str
        What it does, in one line.
    """

    kind: str
    name: str
    text: str


@dataclass(frozen=True)
class Refused:
    """A kind of what may not be written.

    Attributes
    ----------
    names : str
        What is refused, as written.
    reason : str
        Why.
    instead : str
        What to write instead (``なし`` when nothing does it).
    """

    names: str
    reason: str
    instead: str


def _items(kind: str, prefix: str, rows: tuple[tuple[str, str], ...]) -> tuple[Allowed, ...]:
    """Return the items of `kind`, each name written after `prefix`."""
    return tuple(Allowed(kind, f"{prefix}{name}", text) for name, text in rows)


_PL_FUNCTIONS = (
    ("col", '列を読む（列名の文字列を 1 つ。例：pl.col("温度")）'),
    ("lit", '値そのもの（例：pl.lit("hot")）'),
    ("when", "条件で分ける：pl.when(条件).then(値).otherwise(値)"),
    ("datetime", "日時の値（例：pl.datetime(2026, 1, 2, 3)）"),
    ("date", "日付の値（例：pl.date(2026, 1, 2)）"),
    ("time", "時刻の値（例：pl.time(12, 30)）"),
    ("duration", "時間の長さ（例：pl.duration(hours=1)）"),
    ("coalesce", "同じ行で、最初の null でない値"),
    ("all_horizontal", "同じ行の条件がすべて真か"),
    ("any_horizontal", "同じ行の条件のどれかが真か"),
    ("min_horizontal", "同じ行の値の最小"),
    ("max_horizontal", "同じ行の値の最大"),
    ("sum_horizontal", "同じ行の値の合計"),
    ("mean_horizontal", "同じ行の値の平均"),
    ("concat_str", "同じ行の値を文字としてつなぐ（separator= で区切り）"),
    ("format", '書式に同じ行の値を入れる（例：pl.format("{}-{}", pl.col("a"), pl.col("b"))）'),
)
_TYPES = (
    *((f"Int{n}", f"{n} ビットの整数") for n in (8, 16, 32, 64)),
    *((f"UInt{n}", f"{n} ビットの符号なし整数") for n in (8, 16, 32, 64)),
    ("Float32", "32 ビットの小数"),
    ("Float64", "64 ビットの小数"),
    ("String", "文字"),
    ("Boolean", "真偽"),
    ("Date", "日付"),
    ("Datetime", "日時"),
    ("Time", "時刻"),
    ("Duration", "時間の長さ"),
)
_OPERATORS = (
    ("==", "等しい"),
    ("!=", "等しくない"),
    ("<", "より小さい"),
    ("<=", "以下"),
    (">", "より大きい"),
    (">=", "以上"),
    ("&", "かつ（比較はそれぞれ ( ) で囲む）"),
    ("|", "または（比較はそれぞれ ( ) で囲む）"),
    ("^", "どちらか一方だけ"),
    ("~", "条件を反転する"),
    ("+", "足す（符号の + も）"),
    ("-", "引く（符号の - も）"),
    ("*", "掛ける"),
    ("/", "割る"),
    ("//", "割って小数を切り捨てる"),
    ("%", "割った余り"),
    ("**", "べき乗"),
)
_METHODS = (
    ("then", "pl.when(条件) の後に、条件が真の行の値"),
    ("when", ".then(…) の後に、次の条件"),
    ("otherwise", "どの条件も真でない行の値"),
    ("ge", "以上（>= と同じ）"),
    ("gt", "より大きい（> と同じ）"),
    ("le", "以下（<= と同じ）"),
    ("lt", "より小さい（< と同じ）"),
    ("eq", "等しい（== と同じ）"),
    ("ne", "等しくない（!= と同じ）"),
    ("eq_missing", "等しい（null どうしも等しいとする）"),
    ("ne_missing", "等しくない（null どうしも等しいとする）"),
    ("and_", "かつ（& と同じ）"),
    ("or_", "または（| と同じ）"),
    ("xor", "どちらか一方だけ（^ と同じ）"),
    ("not_", "条件を反転する（~ と同じ）"),
    ("add", "足す（+ と同じ）"),
    ("sub", "引く（- と同じ）"),
    ("mul", "掛ける（* と同じ）"),
    ("truediv", "割る（/ と同じ）"),
    ("floordiv", "割って小数を切り捨てる（// と同じ）"),
    ("mod", "割った余り（% と同じ）"),
    ("pow", "べき乗（** と同じ）"),
    ("neg", "符号を反転する"),
    ("is_between", "範囲の中か（例：.is_between(1, 3, closed=\"left\")）"),
    ("is_in", "定数のリストのどれかか（例：.is_in([1, 2, 3])）"),
    ("is_null", "null か"),
    ("is_not_null", "null でないか"),
    ("is_nan", "NaN か（読んだ小数の列の NaN は先に null になる）"),
    ("is_not_nan", "NaN でないか"),
    ("is_finite", "有限の数か"),
    ("is_infinite", "無限大か"),
    ("fill_null", "null を値で埋める（例：.fill_null(0)）"),
    ("fill_nan", "NaN を値で埋める"),
    ("replace", '値を置き換える（対応は定数だけ。例：.replace({"a": "b"})）'),
    ("replace_strict", "値を置き換え、対応に無い値は default= にする（対応は定数だけ）"),
    ("abs", "絶対値"),
    ("sign", "符号（-1、0、1）"),
    ("round", "丸める（decimals= で桁）"),
    ("round_sig_figs", "有効数字で丸める"),
    ("floor", "切り捨てる"),
    ("ceil", "切り上げる"),
    ("clip", "範囲に収める（lower_bound=・upper_bound=）"),
    ("sqrt", "平方根"),
    ("cbrt", "立方根"),
    ("log", "対数（base= で底。既定は e）"),
    ("log10", "常用対数"),
    ("exp", "指数関数"),
    ("cast", "型を変える（例：.cast(pl.Int64, strict=False)）"),
)
_STR_METHODS = (
    ("contains", "文字を含むか（既定は正規表現。literal=True でそのまま）"),
    ("contains_any", "リストの文字のどれかを含むか"),
    ("starts_with", "文字で始まるか"),
    ("ends_with", "文字で終わるか"),
    ("count_matches", "一致した数"),
    ("find", "最初に一致した位置"),
    ("extract", "正規表現の組に一致した文字"),
    ("replace", "最初の一致を置き換える（n= で回数）"),
    ("replace_all", "一致をすべて置き換える"),
    ("to_lowercase", "小文字にする"),
    ("to_uppercase", "大文字にする"),
    ("strip_chars", "前後の文字（既定は空白）を除く"),
    ("strip_chars_start", "前の文字を除く"),
    ("strip_chars_end", "後ろの文字を除く"),
    ("zfill", "前を 0 で埋めて長さをそろえる"),
    ("pad_start", "前を埋めて長さをそろえる（fill_char=）"),
    ("pad_end", "後ろを埋めて長さをそろえる（fill_char=）"),
    ("head", "前から n 文字"),
    ("tail", "後ろから n 文字"),
    ("slice", "位置と長さで切り出す"),
    ("reverse", "文字を逆に並べる"),
    ("len_chars", "文字数"),
    ("len_bytes", "バイト数"),
    ("to_integer", "整数にする（base= で基数）"),
    ("strptime", '日時にする（書式が要る。例：.str.strptime(pl.Date, "%Y-%m-%d")）'),
    ("to_date", '日付にする（書式が要る。例：.str.to_date("%Y-%m-%d")）'),
    ("to_datetime", "日時にする（書式が要る）"),
    ("split", '区切りで分ける。直後に .list.get(n)・.list.first()・.list.last()・.list.len() を書く（例：.str.split("/").list.get(2)）'),
    ("splitn", '区切りで n 個までに分け、最後に残りを入れる。直後に .struct.field("field_k") を書く（例：.str.splitn("/", 3).struct.field("field_2")）'),
)
# The methods of the pieces of ``str.split`` and ``str.splitn``, written
# only right after them (Issue #444).
_LIST_METHODS = (
    ("get", "n 番目の要素（0 から。負の数は後ろから。無ければ null）"),
    ("first", "最初の要素"),
    ("last", "最後の要素"),
    ("len", "要素の数"),
)
_STRUCT_METHODS = (("field", 'k 番目の要素（"field_0"〜"field_{n-1}"。足りなければ null）'),)
_DT_METHODS = (
    ("year", "年"),
    ("iso_year", "ISO 週の年"),
    ("quarter", "四半期（1〜4）"),
    ("month", "月"),
    ("week", "ISO 週番号"),
    ("ordinal_day", "年の何日目か"),
    ("day", "日"),
    ("weekday", "曜日（月曜が 1）"),
    ("hour", "時"),
    ("minute", "分"),
    ("second", "秒"),
    ("millisecond", "ミリ秒"),
    ("microsecond", "マイクロ秒"),
    ("nanosecond", "ナノ秒"),
    ("is_leap_year", "うるう年か"),
    ("date", "日付の部分"),
    ("time", "時刻の部分"),
    ("month_start", "月の初め"),
    ("month_end", "月の終わり"),
    ("truncate", '間隔で切り捨てる（例：.dt.truncate("1h")）'),
    ("round", "間隔で丸める"),
    ("offset_by", '間隔だけずらす（例：.dt.offset_by("1d")）'),
    ("strftime", '書式で文字にする（例：.dt.strftime("%Y-%m")）'),
    ("to_string", "書式で文字にする（strftime と同じ）"),
    ("epoch", "1970-01-01 からの数（time_unit= で単位）"),
    ("timestamp", "1970-01-01 からの時間（time_unit= で単位）"),
    ("total_days", "時間の長さを日で"),
    ("total_hours", "時間の長さを時間で"),
    ("total_minutes", "時間の長さを分で"),
    ("total_seconds", "時間の長さを秒で"),
)
_KEYWORDS = (
    ("literal", "文字をそのまま探す（str.contains・str.replace）"),
    ("closed", 'is_between の端を含むか（"both"・"left"・"right"・"none"）'),
    ("strict", "cast・日時の変換で、変えられない値を誤りにするか"),
    ("exact", "日時の変換で、書式に全体が合う必要があるか"),
    ("format", "日時の書式（str.strptime・str.to_date・str.to_datetime）"),
    ("decimals", "round の桁"),
    ("base", "log の底、str.to_integer の基数"),
    ("default", "replace_strict で対応に無い値"),
    ("return_dtype", "replace_strict の結果の型"),
    ("lower_bound", "clip の下限"),
    ("upper_bound", "clip の上限"),
    ("n", "str.replace の回数"),
    ("fill_char", "str.pad_start・str.pad_end で埋める文字"),
    ("separator", "pl.concat_str の区切り"),
    ("ignore_nulls", "pl.concat_str・pl.*_horizontal で null を除くか"),
    ("every", "dt.truncate・dt.round の間隔"),
    ("time_unit", "dt.epoch・dt.timestamp・pl.duration の単位"),
    ("weeks", "pl.duration の週"),
    ("days", "pl.duration の日"),
    ("hours", "pl.duration の時間"),
    ("minutes", "pl.duration の分"),
    ("seconds", "pl.duration の秒"),
    ("milliseconds", "pl.duration のミリ秒"),
    ("microseconds", "pl.duration のマイクロ秒"),
    ("nanoseconds", "pl.duration のナノ秒"),
)

# The allow list, by kind in the order of `KINDS`.
ALLOWED = (
    *_items(PL_FUNCTION, "pl.", _PL_FUNCTIONS),
    *_items(TYPE, "pl.", _TYPES),
    *_items(OPERATOR, "", _OPERATORS),
    *_items(METHOD, ".", _METHODS),
    *_items(STR_METHOD, ".str.", _STR_METHODS),
    *_items(LIST_METHOD, ".list.", _LIST_METHODS),
    *_items(STRUCT_METHOD, ".struct.", _STRUCT_METHODS),
    *_items(DT_METHOD, ".dt.", _DT_METHODS),
    *((Allowed(KEYWORD, f"{name}=", text)) for name, text in _KEYWORDS),
)

# The methods that read other rows, by what they do: refused, and told why.
# Names starting with `ROW_PREFIXES` are such families.
AGGREGATIONS = ("mean", "sum", "max", "min", "median", "std", "var", "quantile", "count", "len", "n_unique", "first", "last")
ACROSS_ROWS = ("over", "shift", "diff", "pct_change", "rank", "sort", "unique", "is_duplicated", "is_unique")
FILLS = ("forward_fill", "backward_fill", "interpolate")
ROW_METHODS = frozenset((*AGGREGATIONS, *ACROSS_ROWS, *FILLS))
ROW_PREFIXES = ("cum_", "rolling_")

# What may not be written, with why and what to write instead.
REFUSED = (
    Refused("・".join(AGGREGATIONS), "ほかの行を読み、ファイルごとの値になる", "定数の閾値で書く"),
    Refused("・".join((*ACROSS_ROWS, *(f"{p}*" for p in ROW_PREFIXES))), "ほかの行を読む", "なし"),
    Refused(f"fill_null の strategy・{'・'.join(FILLS)}", "前後の行を読む", "fill_null(値)"),
    Refused("is_in・replace に式を渡す", "ファイルの全行の値が集合や対応になる", "定数のリストや辞書を書く"),
    Refused("and・or・not", "Python の真偽で、式の値にならない", "&・|・~"),
    Refused(
        "a < b < c（連鎖した比較）・in・is",
        "Python の比較で、式にならない",
        "(a < b) & (b < c)・is_between・is_in・is_null",
    ),
    Refused("map_elements・map_batches・pl.sql_expr", "任意のコードや SQL が走る", "なし"),
    Refused(
        "list・struct のまま終わる式、str.split・str.splitn の直後でない list・struct のメソッド",
        "結果が文字列の列にならない",
        '.str.split(…).list.get(n)・.str.splitn(…).struct.field("field_k")',
    ),
    Refused(
        "書式の無い str.strptime・str.to_date・str.to_datetime",
        "書式を列の最初の値から推定し、ファイルごとに変わる",
        "format を書く",
    ),
    Refused(
        "正規表現や複数の列の pl.col、フラグ列を読む pl.col",
        "列は 1 つずつ。フラグ列は読めない",
        "列を 1 つずつ書く。フラグ列の元の列で書く",
    ),
)


def names(kind: str, prefix: str = "", suffix: str = "") -> frozenset[str]:
    """Return the names of the items of `kind` as the check takes them, without `prefix` and `suffix`."""
    return frozenset(a.name.removeprefix(prefix).removesuffix(suffix) for a in ALLOWED if a.kind == kind)


def allow_list() -> dict:
    """Return the table as ``GET /api/flags/allowed`` answers it.

    Returns
    -------
    dict
        ``groups``, a ``{"title", "items": [{"name", "text"}]}`` per kind in
        the order of `KINDS`, and ``refused``, ``[{"names", "reason",
        "instead"}]``.
    """
    groups = [
        {"title": kind, "items": [{"name": a.name, "text": a.text} for a in ALLOWED if a.kind == kind]}
        for kind in KINDS
    ]
    refused = [{"names": r.names, "reason": r.reason, "instead": r.instead} for r in REFUSED]
    return {"groups": groups, "refused": refused}
