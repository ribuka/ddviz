"""JS: tabs.js keeps the graph tabs: their names, order, the tab shown and the limit (Issue #765)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def _call(page: Page, body: str, max_tabs: int = 5) -> object:
    """Return what `body` (the body of a function of `m`, the module, `t`, new `GraphTabs` of `max_tabs` whose first tab's page is "p1", and `names()`, the names in order) returns."""
    return page.evaluate(
        f"""async () => {{
          const m = await import("/static/js/tabs.js");
          const t = new m.GraphTabs({max_tabs}, "p1");
          const names = () => t.list.map((tab) => tab.name);
          {body}
        }}"""
    )


def test_the_first_tab_is_graph_1_and_shown(js_page: Page) -> None:
    """The tabs start with one tab, `Graph 1`, shown, with the page given."""
    assert _call(js_page, "return [names(), t.active.name, t.active.page, t.canClose];") == [
        ["Graph 1"],
        "Graph 1",
        "p1",
        False,
    ]


def test_a_new_tab_goes_last_and_takes_the_next_number(js_page: Page) -> None:
    """`add` puts `Graph <n>` at the end with the next number; the tab shown stays until the page shows another."""
    result = _call(
        js_page,
        """const a = t.add("p2");
        const b = t.add("p3");
        return [names(), a.page, b.name, t.active.name];""",
    )
    assert result == [["Graph 1", "Graph 2", "Graph 3"], "p2", "Graph 3", "Graph 1"]


def test_a_number_is_not_given_again_after_a_close(js_page: Page) -> None:
    """Closing the newest tab does not give its number to the next one; a copy takes a new number too."""
    result = _call(
        js_page,
        """const a = t.add("p2");
        t.close(a.id);
        t.add("p3");
        t.duplicate(t.list[0].id, "p4");
        return names();""",
    )
    assert result == ["Graph 1", "Graph 4", "Graph 3"]


def test_a_copy_goes_right_of_its_tab(js_page: Page) -> None:
    """`duplicate` puts the copy just right of the tab it copies, in the middle of the row too."""
    result = _call(
        js_page,
        """t.add("p2");
        t.add("p3");
        t.duplicate(t.list[1].id, "copy");
        return t.list.map((tab) => tab.page);""",
    )
    assert result == ["p1", "p2", "copy", "p3"]


@pytest.mark.parametrize(
    ("max_tabs", "expected"),
    [(1, [False, None, None, 1]), (2, [True, "Graph 2", None, 2]), (3, [True, "Graph 2", "Graph 3", 3])],
)
def test_the_limit_refuses_one_tab_more(js_page: Page, max_tabs: int, expected: list) -> None:
    """At `plot.max_tabs` tabs no tab is added nor copied: one below the limit adds, the limit itself refuses."""
    result = _call(
        js_page,
        """const can = t.canAdd;
        const a = t.add("p2");
        const b = t.duplicate(t.list[0].id, "p3");
        return [can, a?.name ?? null, b?.name ?? null, t.list.length];""",
        max_tabs=max_tabs,
    )
    assert result == expected


@pytest.mark.parametrize(
    ("closed", "shown", "expected"),
    [
        # The tab shown closes: the one right of it is shown.
        (1, 1, ["Graph 1", "Graph 3", "Graph 3"]),
        # The last tab, shown, closes: the one left of it is shown.
        (2, 2, ["Graph 1", "Graph 2", "Graph 2"]),
        # The first tab, shown, closes: the one right of it.
        (0, 0, ["Graph 2", "Graph 3", "Graph 2"]),
        # Another tab closes: the tab shown stays.
        (2, 0, ["Graph 1", "Graph 2", "Graph 1"]),
    ],
)
def test_the_tab_shown_after_a_close(js_page: Page, closed: int, shown: int, expected: list[str]) -> None:
    """Closing the tab shown shows the one right of it, else the one left; closing another keeps the tab shown."""
    result = _call(
        js_page,
        f"""t.add("p2");
        t.add("p3");
        t.shown = t.list[{shown}].id;
        const next = t.close(t.list[{closed}].id);
        return [...names(), next.name];""",
    )
    assert result == expected


def test_no_tab_is_added_before_the_limit_is_known(js_page: Page) -> None:
    """With the limit not known yet (null), no tab is added nor copied."""
    result = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/tabs.js");
          const t = new m.GraphTabs(null, "p1");
          return [t.canAdd, t.add("p2"), t.duplicate(t.list[0].id, "p3"), t.list.length];
        }"""
    )
    assert result == [False, None, None, 1]


def test_the_last_tab_does_not_close(js_page: Page) -> None:
    """The only tab left does not close."""
    assert _call(js_page, "return [t.close(t.list[0].id), names()];") == [None, ["Graph 1"]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  Overview  ", "Overview"),
        ("", "Graph 1"),
        ("   ", "Graph 1"),
        ("x" * 39, "x" * 39),
        ("x" * 40, "x" * 40),
        ("x" * 41, "x" * 40),
        ("散布図 📈 مرحبا", "散布図 📈 مرحبا"),
        ("📈" * 41, "📈" * 40),
    ],
)
def test_a_rename_trims_and_cuts_the_name(js_page: Page, text: str, expected: str) -> None:
    """A name is trimmed and cut at 40 characters (an emoji is one); a blank one leaves the name."""
    result = _call(js_page, f"t.rename(t.list[0].id, {text!r}); return t.list[0].name;")
    assert result == expected


@pytest.mark.parametrize(
    ("centers", "start", "x", "expected"),
    [
        # A tab dragged right past the middle of the next one goes after it.
        ([50, 150, 250], 0, 160, 1),
        # Not past that middle: it stays.
        ([50, 150, 250], 0, 140, 0),
        # Past every middle: last.
        ([50, 150, 250], 0, 900, 2),
        # Dragged left past the first middle: first.
        ([50, 150, 250], 2, 40, 0),
        ([50, 150, 250], 2, 60, 1),
        # On a middle exactly: not past it.
        ([50, 150, 250], 0, 150, 0),
    ],
)
def test_where_a_dragged_tab_goes(js_page: Page, centers: list[int], start: int, x: int, expected: int) -> None:
    """A dragged tab goes after every other tab whose middle is left of the pointer."""
    result = js_page.evaluate(
        """async ([centers, start, x]) => {
          const m = await import("/static/js/tabs.js");
          return m.dropIndex(centers, start, x);
        }""",
        [centers, start, x],
    )
    assert result == expected


def test_a_move_reorders_the_tabs(js_page: Page) -> None:
    """`move` takes a tab from its place to another among the others; the same place changes nothing."""
    result = _call(
        js_page,
        """t.add("p2");
        t.add("p3");
        const out = [t.move(0, 2), names()];
        out.push(t.move(1, 1), names());
        out.push(t.move(2, 0), names());
        return out;""",
    )
    assert result == [
        True,
        ["Graph 2", "Graph 3", "Graph 1"],
        False,
        ["Graph 2", "Graph 3", "Graph 1"],
        True,
        ["Graph 1", "Graph 2", "Graph 3"],
    ]


@pytest.mark.parametrize(
    ("shown", "step", "expected"),
    [(0, 1, "Graph 2"), (2, 1, "Graph 1"), (0, -1, "Graph 3"), (1, -1, "Graph 1")],
)
def test_the_next_tab_goes_round(js_page: Page, shown: int, step: int, expected: str) -> None:
    """The tab right of the last one is the first, and the one left of the first is the last."""
    result = _call(
        js_page,
        f"""t.add("p2");
        t.add("p3");
        t.shown = t.list[{shown}].id;
        return t.beside({step}).name;""",
    )
    assert result == expected


def test_one_tab_goes_round_to_itself(js_page: Page) -> None:
    """With one tab, the next and the previous tab are that tab."""
    assert _call(js_page, "return [t.beside(1).name, t.beside(-1).name];") == ["Graph 1", "Graph 1"]


def test_a_tab_of_a_file_is_named_after_it_and_keeps_it(js_page: Page) -> None:
    """A tab of a file of the drawing settings takes its name, cut at 40 characters, and the file, with a number all the same; the other tabs and a copy have no file."""
    result = _call(
        js_page,
        """const a = t.add("p2", "sales", "C:/g/sales.ddviz.json");
        const b = t.add("p3", "x".repeat(45), "C:/g/long.json");
        const c = t.duplicate(a.id, "p4");
        const d = t.add("p5");
        return [names(), t.list.map((tab) => tab.file), b.name.length];""",
        max_tabs=6,
    )
    assert result == [
        ["Graph 1", "sales", "Graph 4", "x" * 40, "Graph 5"],
        [None, "C:/g/sales.ddviz.json", None, "C:/g/long.json", None],
        40,
    ]
