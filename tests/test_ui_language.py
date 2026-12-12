"""The app shows the user English only (`docs/spec/ui.md`, "画面の言語").

Fails on Japanese characters in the text the app may show: the strings of the
Python modules (not their docstrings), the JS, CSS and HTML of the page
without their comments, and the whole of `config/settings.toml`, whose
comments the user reads. Comments and docstrings may cite the sections of the
spec by their Japanese names.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "ddviz"
VENDOR = PACKAGE / "static" / "vendor"
SETTINGS = ROOT / "config" / "settings.toml"
SUFFIXES = (".py", ".js", ".css", ".html")

# Kana, kanji, and the full-width forms (`！` to `｠`).
JAPANESE = re.compile("[\u3040-\u30ff\u4e00-\u9fff\uff01-\uff60]")
# The characters, and the keywords, after which a `/` in JS starts a regular
# expression, not a division. `await` and `yield` cannot name a variable in a
# module or in strict code; `of` can, and a regular expression after it would
# be iterated, so it is left out.
BEFORE_REGEX = set("(,=:[!&|?{};+-*%<>~^")
KEYWORDS_BEFORE_REGEX = {
    "return",
    "typeof",
    "case",
    "do",
    "else",
    "in",
    "instanceof",
    "new",
    "delete",
    "void",
    "throw",
    "await",
    "yield",
}


def _docstrings(tree: ast.Module) -> set[int]:
    """Return the ids of the string nodes that are docstrings."""
    found = set()
    for node in ast.walk(tree):
        if (
            isinstance(
                node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
            )
            and node.body
        ):
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                found.add(id(first.value))
    return found


def _japanese_in_python(source: str) -> list[tuple[int, str]]:
    """Return the line and text of each string of a module with Japanese in it, but its docstrings.

    The parts of an f-string are strings of their own.
    """
    tree = ast.parse(source)
    docstrings = _docstrings(tree)
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and JAPANESE.search(node.value)
    ]


def _quoted_end(text: str, start: int, quote: str) -> int:
    """Return the index after the string that starts at `start` (a line ends an unclosed one)."""
    i = start + 1
    while i < len(text) and text[i] not in (quote, "\n"):
        i += 2 if text[i] == "\\" else 1
    return min(i + 1, len(text))


def _regex_end(text: str, start: int) -> int:
    """Return the index after the JS regular expression that starts at `start`."""
    i, in_class = start + 1, False
    while i < len(text) and text[i] != "\n":
        c = text[i]
        if c == "\\":
            i += 1
        elif c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            return i + 1
        i += 1
    return i


def _template_end(text: str, start: int) -> tuple[int, bool]:
    """Scan a JS template from `start`; return where it stops, and whether at a `${`."""
    i = start
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == "`":
            return i + 1, False
        elif text.startswith("${", i):
            return i + 2, True
        else:
            i += 1
    return i, False


def _regex_starts(chars: list[str], start: int) -> bool:
    """Return whether the `/` at `start` starts a JS regular expression: what comes before it is no value."""
    i = start - 1
    while i >= 0 and chars[i].isspace():
        i -= 1
    if i < 0:
        return True
    # After `x++` or `x--` comes a division: a regular expression cannot follow
    # a value.
    if chars[i] in "+-" and i > 0 and chars[i - 1] == chars[i]:
        return False
    if chars[i] in BEFORE_REGEX:
        return True
    end = i + 1
    # The word before, with the `#` of a private property (`this.#await`).
    while i >= 0 and (chars[i].isalnum() or chars[i] in "_$#"):
        i -= 1
    word = "".join(chars[i + 1 : end])
    while i >= 0 and chars[i].isspace():
        i -= 1
    # A word after a `.` names a property (`obj.return`), not a keyword.
    return word in KEYWORDS_BEFORE_REGEX and (i < 0 or chars[i] != ".")


def _blank(chars: list[str], start: int, end: int) -> None:
    """Replace a comment with spaces, keeping its line breaks."""
    for i in range(start, end):
        if chars[i] != "\n":
            chars[i] = " "


def _comment_end(text: str, start: int, *, js: bool) -> int | None:
    """Return the index after the comment that starts at `start`; None when none starts there."""
    if text.startswith("/*", start):
        end = text.find("*/", start + 2)
        return len(text) if end < 0 else end + 2
    if js and text.startswith("//", start):
        end = text.find("\n", start)
        return len(text) if end < 0 else end
    return None


def _without_comments(text: str, *, js: bool) -> str:
    """Return the JS (`//`, `/* */`) or CSS (`/* */`) with its comments made spaces.

    Strings, JS templates and JS regular expressions are kept whole, so that
    a `//` or `/*` in them is not taken for a comment.
    """
    chars = list(text)
    # The open `${` of the templates, each with the `{` open inside it.
    braces: list[int] = []
    i = 0
    while i < len(text):
        c = text[i]
        end = _comment_end(text, i, js=js)
        if end is not None:
            _blank(chars, i, end)
            i = end
            continue
        if c in "'\"":
            i = _quoted_end(text, i, c)
        elif js and (c == "`" or (c == "}" and braces and braces[-1] == 0)):
            # A template starts, or goes on after the `}` that closes its `${`.
            if c == "}":
                braces.pop()
            i, opened = _template_end(text, i + 1)
            if opened:
                braces.append(0)
        elif js and c == "/" and _regex_starts(chars, i):
            i = _regex_end(text, i)
        else:
            if braces and c in "{}":
                braces[-1] += 1 if c == "{" else -1
            i += 1
    return "".join(chars)


def _without_html_comments(text: str) -> str:
    """Return the HTML with its comments (`<!-- -->`) made spaces."""
    return re.sub(
        r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=re.DOTALL
    )


def _japanese_lines(text: str) -> list[tuple[int, str]]:
    """Return the number and text of each line with Japanese in it."""
    return [
        (n, line.strip())
        for n, line in enumerate(text.splitlines(), 1)
        if JAPANESE.search(line)
    ]


def _japanese(path: Path) -> list[tuple[int, str]]:
    """Return where a file of the app has Japanese the user may see, and the text there."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        return _japanese_in_python(text)
    if path.suffix in (".js", ".css"):
        return _japanese_lines(_without_comments(text, js=path.suffix == ".js"))
    if path.suffix == ".html":
        return _japanese_lines(_without_html_comments(text))
    return _japanese_lines(text)


def _checked_files() -> list[Path]:
    """Return the files of the app whose text the user may see: not the vendored libraries."""
    files = [
        p
        for p in sorted(PACKAGE.rglob("*"))
        if p.suffix in SUFFIXES and not p.is_relative_to(VENDOR)
    ]
    return [*files, SETTINGS]


def test_the_app_has_no_japanese_text() -> None:
    """No file of the app has Japanese outside its comments and docstrings."""
    files = _checked_files()
    found = [
        f"{path.relative_to(ROOT).as_posix()}:{line}: {text!r}"
        for path in files
        for line, text in _japanese(path)
    ]
    assert {p.suffix for p in files} == {*SUFFIXES, ".toml"}
    assert not found, (
        "Japanese in the text of the app (docs/spec/ui.md, 画面の言語):\n"
        + "\n".join(found)
    )


def test_python_strings_are_checked_but_not_docstrings() -> None:
    """A Python string, a part of an f-string, are found; a docstring and a comment are not."""
    source = (
        '"""日本語."""\n'
        "def f(name):\n"
        '    """日本語."""\n'
        "    # 日本語\n"
        '    a = "保存"\n'
        '    return f"（{name}）"\n'
    )

    assert _japanese_in_python(source) == [(5, "保存"), (6, "（"), (6, "）")]


def test_js_strings_are_checked_but_not_comments() -> None:
    """JS strings and templates are found; comments are not, nor is a `//` in a string or a regular expression."""
    source = (
        "// 日本語\n"
        "/* 日本語\n   日本語 */\n"
        'const url = "http://x"; const a = "保存";\n'
        "const b = `${n}件`;\n"
        "const c = `${f(`x`)}行`;\n"
        'const d = s.replace(/\'/g, ""); // 日本語\n'
        "const e = x / 2; // 日本語\n"
        'function f() { return /[//]/.test("保存"); }\n'
        "const g = a[0] / b / 2; // 日本語\n"
        "const of = 4; const h = of / 2; // 日本語\n"
        "const k = obj.return / 2; // 日本語\n"
        'async function m() { return await /[//]/.test("保存"); }\n'
        'function* n() { yield /[//]/.test("保存"); }\n'
        "const p = this.#await / 2; // 日本語\n"
        "const q = this.#yield / 2; // 日本語\n"
        "i++ / 2; i-- / 2; // 日本語\n"
    )

    assert _japanese_lines(_without_comments(source, js=True)) == [
        (4, 'const url = "http://x"; const a = "保存";'),
        (5, "const b = `${n}件`;"),
        (6, "const c = `${f(`x`)}行`;"),
        (9, 'function f() { return /[//]/.test("保存"); }'),
        (13, 'async function m() { return await /[//]/.test("保存"); }'),
        (14, 'function* n() { yield /[//]/.test("保存"); }'),
    ]


def test_css_strings_are_checked_but_not_comments() -> None:
    """A CSS string is found; a comment is not."""
    source = '/* 日本語 */\na::after { content: "保存"; }\n'

    assert _japanese_lines(_without_comments(source, js=False)) == [
        (2, 'a::after { content: "保存"; }')
    ]


def test_html_text_is_checked_but_not_comments() -> None:
    """HTML text is found; a comment is not."""
    source = "<!-- 日本語\n日本語 -->\n<button>保存</button>\n"

    assert _japanese_lines(_without_html_comments(source)) == [
        (3, "<button>保存</button>")
    ]


def test_settings_comments_are_checked(tmp_path: Path) -> None:
    """The comments of `config/settings.toml` are found: the user reads them."""
    path = tmp_path / "settings.toml"
    path.write_text("# 日本語\nkey = 1\n", encoding="utf-8")

    assert _japanese(path) == [(1, "# 日本語")]
