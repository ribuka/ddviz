"""JS: tabs.js keeps the Table tab and the graph tabs: their names, order, the tab shown and the limit (Issues #765, #796)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def _call(page: Page, body: str, max_tabs: int = 5) -> object:
    """Return what `body` (the body of a function of `m`, the module, `t`, new `GraphTabs` of `max_tabs` whose Table tab's page is "t" and first graph tab's "p1", and `names()`, the names in order) returns."""
    return page.evaluate(
        f"""async () => {{
          const m = await import("/static/js/tabs.js");
          const t = new m.GraphTabs({max_tabs}, "t", "p1");
          const names = () => t.list.map((tab) => tab.name);
          {body}
        }}"""
    )


def test_the_tabs_start_with_the_table_tab_and_graph_1_shown(js_page: Page) -> None:
    """The tabs start with the Table tab, id 0, then `Graph 1`, shown, with the pages given; neither can close."""
    assert _call(
        js_page,
        """return [names(), t.list.map((tab) => [tab.id, tab.kind, tab.page]), t.active.name, t.closable(0), t.closable(1)];""",
    ) == [
        ["Table", "Graph 1"],
        [[0, "table", "t"], [1, "graph", "p1"]],
        "Graph 1",
        False,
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
    assert result == [["Table", "Graph 1", "Graph 2", "Graph 3"], "p2", "Graph 3", "Graph 1"]


def test_a_number_is_not_given_again_after_a_close(js_page: Page) -> None:
    """Closing the newest tab does not give its number to the next one; a copy takes a new number too."""
    result = _call(
        js_page,
        """const a = t.add("p2");
        t.close(a.id);
        t.add("p3");
        t.duplicate(t.list[1].id, "p4");
        return names();""",
    )
    assert result == ["Table", "Graph 1", "Graph 4", "Graph 3"]


def test_a_copy_goes_right_of_its_tab(js_page: Page) -> None:
    """`duplicate` puts the copy just right of the tab it copies, in the middle of the row too."""
    result = _call(
        js_page,
        """t.add("p2");
        t.add("p3");
        t.duplicate(t.list[2].id, "copy");
        return t.list.map((tab) => tab.page);""",
    )
    assert result == ["t", "p1", "p2", "copy", "p3"]


@pytest.mark.parametrize(
    ("max_tabs", "expected"),
    [(1, [False, None, None, 1]), (2, [True, "Graph 2", None, 2]), (3, [True, "Graph 2", "Graph 3", 3])],
)
def test_the_limit_refuses_one_tab_more(js_page: Page, max_tabs: int, expected: list) -> None:
    """At `plot.max_tabs` graph tabs no tab is added nor copied: one below the limit adds, the limit itself refuses; the Table tab does not count."""
    result = _call(
        js_page,
        """const can = t.canAdd;
        const a = t.add("p2");
        const b = t.duplicate(t.list[1].id, "p3");
        return [can, a?.name ?? null, b?.name ?? null, t.graphs.length];""",
        max_tabs=max_tabs,
    )
    assert result == expected


@pytest.mark.parametrize(
    ("closed", "shown", "expected"),
    [
        # The tab shown closes: the one right of it is shown.
        (2, 2, ["Table", "Graph 1", "Graph 3", "Graph 3"]),
        # The last tab, shown, closes: the one left of it is shown.
        (3, 3, ["Table", "Graph 1", "Graph 2", "Graph 2"]),
        # The first graph tab, shown, closes: the one right of it, not the Table tab.
        (1, 1, ["Table", "Graph 2", "Graph 3", "Graph 2"]),
        # Another tab closes: the tab shown stays.
        (3, 1, ["Table", "Graph 1", "Graph 2", "Graph 1"]),
        # A graph tab closes while the Table tab is shown: it stays shown.
        (1, 0, ["Table", "Graph 2", "Graph 3", "Table"]),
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
          const t = new m.GraphTabs(null, "t", "p1");
          return [t.canAdd, t.add("p2"), t.duplicate(t.list[1].id, "p3"), t.graphs.length];
        }"""
    )
    assert result == [False, None, None, 1]


def test_the_last_graph_tab_does_not_close(js_page: Page) -> None:
    """The only graph tab left does not close: the Table tab does not count."""
    assert _call(js_page, "return [t.closable(1), t.close(1), names()];") == [False, None, ["Table", "Graph 1"]]


def test_the_table_tab_does_not_close_rename_copy_nor_move(js_page: Page) -> None:
    """The Table tab refuses `close`, `rename`, `duplicate` and `move`, with graph tabs to spare; the row stays as it was."""
    result = _call(
        js_page,
        """t.add("p2");
        return [t.closable(0), t.close(0), t.rename(0, "Rows"), t.duplicate(0, "p3"), t.move(0, 2), names()];""",
    )
    assert result == [False, None, False, None, False, ["Table", "Graph 1", "Graph 2"]]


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
    result = _call(js_page, f"t.rename(t.list[1].id, {text!r}); return t.list[1].name;")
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
    """`move` takes a graph tab from its place to another among the others; the same place changes nothing."""
    result = _call(
        js_page,
        """t.add("p2");
        t.add("p3");
        const out = [t.move(1, 3), names()];
        out.push(t.move(2, 2), names());
        out.push(t.move(3, 1), names());
        return out;""",
    )
    assert result == [
        True,
        ["Table", "Graph 2", "Graph 3", "Graph 1"],
        False,
        ["Table", "Graph 2", "Graph 3", "Graph 1"],
        True,
        ["Table", "Graph 1", "Graph 2", "Graph 3"],
    ]


@pytest.mark.parametrize(("start", "expected"), [(2, ["Table", "Graph 2", "Graph 1"]), (1, ["Table", "Graph 1", "Graph 2"])])
def test_a_tab_moved_left_of_the_table_tab_goes_right_of_it(js_page: Page, start: int, expected: list[str]) -> None:
    """A graph tab put at place 0 (dropped at the far left, `dropIndex`) goes first among the graph tabs: the Table tab stays first."""
    result = _call(js_page, f"""t.add("p2"); t.move({start}, 0); return names();""")
    assert result == expected


@pytest.mark.parametrize(
    ("shown", "step", "expected"),
    [(1, 1, "Graph 2"), (3, 1, "Table"), (0, 1, "Graph 1"), (0, -1, "Graph 3"), (1, -1, "Table"), (2, -1, "Graph 1")],
)
def test_the_next_tab_goes_round(js_page: Page, shown: int, step: int, expected: str) -> None:
    """The tabs go round in the row's order, the Table tab first: right of the last is the Table tab, and left of it the last."""
    result = _call(
        js_page,
        f"""t.add("p2");
        t.add("p3");
        t.shown = t.list[{shown}].id;
        return t.beside({step}).name;""",
    )
    assert result == expected


def test_one_graph_tab_goes_round_to_the_table_tab(js_page: Page) -> None:
    """With one graph tab, the next and the previous tab are both the Table tab."""
    assert _call(js_page, "return [t.beside(1).name, t.beside(-1).name];") == ["Table", "Table"]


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
        ["Table", "Graph 1", "sales", "Graph 4", "x" * 40, "Graph 5"],
        [None, None, "C:/g/sales.ddviz.json", None, "C:/g/long.json", None],
        40,
    ]
