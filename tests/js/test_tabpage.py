"""JS: tabpage.js makes the state a tab keeps, reads its settings committed and replaces its filters (Issues #765, #796)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


def _call(page: Page, body: str) -> object:
    """Return what `body` (the body of a function of `m`, the module) returns."""
    return page.evaluate(
        f"""async () => {{
          const m = await import("/static/js/tabpage.js");
          {body}
        }}"""
    )


def test_a_new_tab_starts_on_its_settings_with_nothing_else(js_page: Page) -> None:
    """A new tab's first step is its settings; it has no edit, the whole figure, no lock, every level active and no table."""
    result = _call(
        js_page,
        """const p = m.tabPage({ zones: 1, filters: [] });
        return [p.history.index, p.history.steps.length, m.committedOf(p), p.pending, p.view,
                p.axisRanges.frozen, p.axisRanges.manual.size, p.legend, p.table.hidden, p.zoneHistory.names("x", [], () => true)];""",
    )
    assert result == [0, 1, {"zones": 1, "filters": []}, None, None, False, 0, None, True, []]


def test_a_copy_takes_the_view_and_owns_it(js_page: Page) -> None:
    """A tab made from another's state takes a copy of its view, lock, legend and table; changing the copy leaves the source as it was, and the zones' history and the steps start over."""
    result = _call(
        js_page,
        """const from = m.tabPage({ a: 1, filters: [] });
        from.history.push({ a: 2, filters: [] });
        from.view = { ranges: { x: [[0, 1]], y: [[2, 3]] }, zoomed: true, box: null };
        from.axisRanges = { frozen: true, manual: new Set(["x"]) };
        from.legend = { series: ["a", "b"], shapes: [], off: { color: new Set([1]), shape: new Set() } };
        from.table = { hidden: false, kind: "all", state: "maximized", started: true, height: "200px", scroll: { top: 40, left: 0 } };
        from.zoneHistory.add("x", "y", null);
        const copy = m.tabPage(m.committedOf(from), from);
        copy.view.ranges.x[0][0] = 9;
        copy.axisRanges.manual.add("y");
        copy.legend.off.color.add(0);
        copy.table.height = "1px";
        return [copy.history.steps.length, m.committedOf(copy), copy.view.zoomed, copy.axisRanges.frozen,
                [...copy.legend.off.color].sort(), copy.table.kind, copy.zoneHistory.names("x", [], () => true),
                from.view.ranges.x[0][0], from.axisRanges.manual.size, [...from.legend.off.color], from.table.height];""",
    )
    assert result == [1, {"a": 2, "filters": []}, True, True, [0, 1], "all", [], 0, 1, [1], "200px"]


def test_the_settings_committed_are_those_shown_and_a_copy(js_page: Page) -> None:
    """The settings committed are the step shown's, or those shown of it when a step is shown otherwise (a flag removed), as a copy; none before the first step."""
    result = _call(
        js_page,
        """const p = m.tabPage({ a: 1 });
        p.history.push({ a: 2 });
        const out = [m.committedOf(p)];
        p.shownOverride = { step: p.history.steps[1], settings: { a: 3 } };
        out.push(m.committedOf(p));
        p.history.moveTo(0);
        out.push(m.committedOf(p));
        m.committedOf(p).a = 9;
        out.push(m.committedOf(p));
        p.history.index = -1;
        out.push(m.committedOf(p));
        return out;""",
    )
    assert result == [{"a": 2}, {"a": 3}, {"a": 1}, {"a": 1}, None]


def test_replaced_filters_are_a_step_and_go_into_the_edit(js_page: Page) -> None:
    """The filters replaced make a step of the settings committed with them, which undo leaves; the edit not committed takes them too; the same filters add no step."""
    result = _call(
        js_page,
        """const p = m.tabPage({ zones: "z", filters: [{ name: "a" }] });
        p.pending = { zones: "edited", filters: [] };
        const entries = [{ name: "g", levels: ["a"] }];
        const added = m.replaceFilters(p, entries);
        entries[0].levels.push("b");
        const again = m.replaceFilters(p, [{ name: "g", levels: ["a"] }]);
        return [added, again, p.history.steps.length, m.committedOf(p), p.history.undoTarget().settings, p.pending];""",
    )
    assert result == [
        True,
        False,
        2,
        {"zones": "z", "filters": [{"name": "g", "levels": ["a"]}]},
        {"zones": "z", "filters": [{"name": "a"}]},
        {"zones": "edited", "filters": [{"name": "g", "levels": ["a"]}]},
    ]


def test_a_tab_before_its_first_step_takes_the_filters_into_its_edit_alone(js_page: Page) -> None:
    """A tab without a step yet (its first plot in flight) adds none: only its edit takes the filters."""
    result = _call(
        js_page,
        """const p = m.tabPage({ zones: "z", filters: [] });
        p.history.index = -1;
        p.history.steps = [];
        p.pending = { zones: "first", filters: [] };
        return [m.replaceFilters(p, [{ name: "g" }]), p.history.steps.length, p.pending.filters];""",
    )
    assert result == [False, 0, [{"name": "g"}]]


def test_a_tab_of_a_file_starts_on_its_settings_as_an_edit(js_page: Page) -> None:
    """A tab of a file of the drawing settings has no step: its settings, copied, are its edit not committed, and it has nothing else."""
    result = _call(
        js_page,
        """const settings = { zones: 1, filters: [] };
        const p = m.editedPage(settings);
        settings.zones = 2;
        return [p.history.index, p.history.steps.length, m.committedOf(p), p.pending, p.pendingIndex, p.view,
                p.axisRanges.frozen, p.legend, p.table.hidden, p.kept];""",
    )
    assert result == [-1, 0, None, {"zones": 1, "filters": []}, None, None, False, None, True, None]


def test_a_blank_page_has_no_step_and_nothing_else(js_page: Page) -> None:
    """The first tab's state (or a browser's page) has no step shown, no edit, no view, no result kept and its table hidden."""
    result = _call(
        js_page,
        """const p = m.blankPage();
        return [p.history.index, p.history.steps.length, m.committedOf(p), p.shownOverride, p.pending, p.pendingIndex,
                p.view, p.axisRanges.frozen, p.axisRanges.manual.size, p.legend, p.table.hidden, p.kept];""",
    )
    assert result == [-1, 0, None, None, None, None, None, False, 0, None, True, None]


def test_the_table_tab_has_no_step_no_filter_and_its_table_fixed_over_the_builder(js_page: Page) -> None:
    """The Table tab's state has no step, no filter card, and the table of every row maximized with its height fixed, not registered yet; a graph tab's table's height is not fixed."""
    result = _call(
        js_page,
        """const p = m.tablePage();
        const t = p.table;
        return [p.history.index, p.history.steps.length, m.committedOf(p), p.filters,
                [t.hidden, t.kind, t.state, t.fixed, t.all], m.blankPage().table.fixed];""",
    )
    assert result == [-1, 0, None, [], [False, "all", "maximized", True, None], False]


def test_the_table_tab_takes_replaced_filters_without_a_step(js_page: Page) -> None:
    """Filters replaced on the Table tab become its filters, as a copy, and make no step."""
    result = _call(
        js_page,
        """const p = m.tablePage();
        const entries = [{ name: "g", levels: ["a"] }];
        const added = m.replaceFilters(p, entries);
        entries[0].levels.push("b");
        return [added, p.filters, p.history.steps.length, p.history.index];""",
    )
    assert result == [False, [{"name": "g", "levels": ["a"]}], 0, -1]
