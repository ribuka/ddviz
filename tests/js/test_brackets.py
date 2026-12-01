"""JS: brackets.js, the brackets of a field of code (Issue #418): which matches which, strings and comments not counted, and the layer behind a textarea marking them."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.js


@pytest.mark.parametrize(
    ("text", "start", "end", "matched", "lone"),
    [
        # The bracket just before the caret, else just after, with its match.
        ('pl.col("a")', 7, 7, [6, 10], []),
        ('pl.col("a")', 6, 6, [6, 10], []),
        ('pl.col("a")', 11, 11, [6, 10], []),
        ('pl.col("a")', 3, 3, [], []),
        # Nothing matched while there is a selection.
        ('pl.col("a")', 6, 8, [], []),
        # Brackets in a string or a comment are not counted.
        ('pl.col("a(")', 7, 7, [6, 11], []),
        ("pl.col('a]') # (\n", 7, 7, [6, 11], []),
        ('(pl.col("a") > """)""")', 1, 1, [0, 22], []),
        ('pl.col("a") == """x\\"""(y"""', 7, 7, [6, 10], []),
        # The bracket next to the caret is chosen before its match is looked for.
        (")()", 1, 1, [], [0]),
        # Those matching none: left open, closing none, of another kind.
        ('pl.when(pl.col("a"', 19, 19, [], [7, 14]),
        ('pl.col("a"))', 0, 0, [], [11]),
        ('pl.col("a"].is_null()', 0, 0, [], [6, 10]),
    ],
)
def test_the_marks_of_the_brackets(js_page: Page, text: str, start: int, end: int, matched: list[int], lone: list[int]) -> None:
    """The bracket next to the caret is matched with its pair; brackets matching none are told wherever the caret is."""
    found = js_page.evaluate(
        """async ([text, start, end]) => {
          const { bracketMarks } = await import("/static/js/brackets.js");
          return bracketMarks(text, start, end);
        }""",
        [text, start, end],
    )
    assert found == {"matched": matched, "lone": lone}


@pytest.fixture
def layer(js_page: Page) -> Iterator[Page]:
    """Put a textarea in its bracket layer, focused, 2 rows high, styled by app.css (the layer's box is its rules)."""
    js_page.evaluate(
        """async () => {
          const { BracketLayer } = await import("/static/js/brackets.js");
          const style = Object.assign(document.createElement("link"), { rel: "stylesheet", href: "/static/app.css", id: "css-under-test" });
          await new Promise((resolve) => { style.onload = resolve; document.head.append(style); });
          const field = document.createElement("textarea");
          Object.assign(field, { id: "code-under-test", rows: 2, wrap: "off" });
          field.className = "flag-expression-text";
          window.bracketLayer = new BracketLayer(field);
          document.body.append(window.bracketLayer.mount());
          field.focus();
        }"""
    )
    yield js_page
    js_page.evaluate("document.querySelector('.code-field').remove(); document.getElementById('css-under-test').remove()")


def _marks(page: Page, count: int) -> list[list[str]]:
    """Return the marks of the layer once there are `count` of them (a caret moved is told by an event later): each mark's class and bracket."""
    expect(page.locator(".code-backdrop span")).to_have_count(count)
    return page.evaluate("[...document.querySelectorAll('.code-backdrop span')].map((s) => [s.className, s.textContent])")


def test_the_layer_follows_the_caret_and_the_scroll(layer: Page) -> None:
    """The layer holds the field's text with the caret's pair and the lone brackets marked, again as the caret moves and as the field scrolls."""
    box = layer.locator("#code-under-test")
    box.press_sequentially('pl.col("a")')
    assert _marks(layer, 2) == [["bracket-match", "("], ["bracket-match", ")"]]
    layer.keyboard.press("Home")
    assert _marks(layer, 0) == []
    box.press_sequentially("(")
    assert _marks(layer, 1) == [["bracket-lone", "("]]
    assert layer.evaluate("document.querySelector('.code-backdrop').textContent") == '(pl.col("a") '
    box.fill("\n".join(f"pl.col({n})" for n in range(20)))
    box.evaluate("(f) => { f.scrollTop = f.scrollHeight; f.dispatchEvent(new Event('scroll')); }")
    assert layer.evaluate(
        "(() => { const f = document.getElementById('code-under-test'); const l = document.querySelector('.code-backdrop'); return [f.scrollTop > 0, l.scrollTop === f.scrollTop]; })()"
    ) == [True, True]


def test_the_layer_lays_out_its_text_as_the_field(layer: Page) -> None:
    """The layer has the field's box and font (font, line height, padding, border widths, place), so that each mark sits behind its bracket."""
    found = layer.evaluate(
        """(() => {
          const field = document.getElementById("code-under-test");
          const back = document.querySelector(".code-backdrop");
          const keys = ["fontFamily", "fontSize", "lineHeight", "paddingTop", "paddingLeft", "borderTopWidth", "borderLeftWidth", "whiteSpace"];
          const style = (element) => { const s = getComputedStyle(element); return keys.map((key) => s[key]); };
          const box = (element) => { const r = element.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
          return [style(field), style(back), box(field), box(back)];
        })()"""
    )
    assert found[0] == found[1]
    assert found[2] == found[3]
