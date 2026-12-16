"""Tests of the drawn results' lifetimes, and of the results each graph tab keeps."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from ddviz.server.results import Results, TabResults


class _Index:
    """Stands for a `HoverIndex`: a result's directory, its files to close, and a manifest of its hover bytes and spec."""

    def __init__(self, out: Path, hover_bytes: int = 0, spec: object = None) -> None:
        out.mkdir()
        self.out = out
        self.closed = False
        self.manifest = SimpleNamespace(hover_bytes=hover_bytes, spec=spec)

    def close(self) -> None:
        self.closed = True


def test_a_replaced_result_is_closed_and_removed(tmp_path: Path) -> None:
    """A result replaced closes its files and leaves no directory; the one drawn stays."""
    results = Results()
    old = _Index(tmp_path / "1")
    results.set_plot(old)
    new = _Index(tmp_path / "2")
    results.set_overview(new)
    assert old.closed
    assert not old.out.exists()
    assert not new.closed
    assert new.out.exists()


def test_only_a_new_plot_result_moves_the_plot_id(tmp_path: Path) -> None:
    """A new plot's result drops the views and selections of the older plot; a resized overview or a view does not."""
    results = Results()
    assert results.plot_id == 0
    results.set_plot(_Index(tmp_path / "1"))
    assert results.plot_id == 1
    results.set_view(_Index(tmp_path / "2"))
    results.set_overview(_Index(tmp_path / "3"))
    assert results.plot_id == 1
    results.set_plot(_Index(tmp_path / "4"))
    assert results.plot_id == 2


def _same(spec: object) -> bool:
    """Take the data of every spec as unchanged."""
    return True


def _plotted(tabs: TabResults, tab: str, out: Path, hover_bytes: int, spec: object = None) -> _Index:
    """Show the tab `tab` and give it a plot's result of `hover_bytes` hover bytes in `out`."""
    index = _Index(out, hover_bytes, spec)
    tabs.of(tab).set_plot(index)
    return index


def test_each_tab_keeps_its_own_results(tmp_path: Path) -> None:
    """A plot of one tab leaves the results of the others: each tab's request finds its own."""
    tabs = TabResults(_same)
    one = _plotted(tabs, "1", tmp_path / "10", 5)
    two = _plotted(tabs, "2", tmp_path / "11", 5)
    assert tabs.of("1").overview is one
    assert tabs.of("2").overview is two
    assert one.out.exists()
    assert two.out.exists()


def test_a_tab_not_seen_yet_has_no_results(tmp_path: Path) -> None:
    """The first request of a tab finds no result, whatever the other tabs hold."""
    tabs = TabResults(_same)
    _plotted(tabs, "1", tmp_path / "10", 5)
    assert tabs.of("2").overview is None


def test_over_the_limit_the_tab_seen_longest_ago_is_dropped_first(tmp_path: Path) -> None:
    """Three tabs of 40 bytes each over a limit of 100: the tab shown longest ago loses its results and their directories; the others stay."""
    tabs = TabResults(_same)
    one = _plotted(tabs, "1", tmp_path / "10", 40)
    two = _plotted(tabs, "2", tmp_path / "11", 40)
    # Tab 1 is shown again: tab 2 is now the one seen longest ago.
    tabs.of("1")
    three = _plotted(tabs, "3", tmp_path / "12", 40)
    tabs.evict(100)
    assert not two.out.exists()
    assert two.closed
    assert tabs.of("2").overview is None
    assert one.out.exists()
    assert three.out.exists()


def test_within_the_limit_no_tab_is_dropped(tmp_path: Path) -> None:
    """Hover files of every tab at the limit exactly: nothing is dropped."""
    tabs = TabResults(_same)
    one = _plotted(tabs, "1", tmp_path / "10", 50)
    two = _plotted(tabs, "2", tmp_path / "11", 50)
    tabs.evict(100)
    assert one.out.exists()
    assert two.out.exists()


def test_the_results_of_the_tab_shown_are_never_dropped(tmp_path: Path) -> None:
    """The tab shown alone over the limit keeps its results; the others are all dropped, its view and selection layer too."""
    tabs = TabResults(_same)
    one = _plotted(tabs, "1", tmp_path / "10", 10)
    view = _Index(tmp_path / "13", 10)
    tabs.of("1").set_view(view)
    layer = tmp_path / "14"
    layer.mkdir()
    tabs.of("1").layer = SimpleNamespace(out=layer)
    two = _plotted(tabs, "2", tmp_path / "11", 30)
    three = _plotted(tabs, "3", tmp_path / "12", 200)
    tabs.evict(100)
    assert three.out.exists()
    assert tabs.of("3").overview is three
    for gone in (one.out, view.out, layer, two.out):
        assert not gone.exists()


def test_a_closed_tab_drops_its_results(tmp_path: Path) -> None:
    """Closing a tab removes its results' directories and forgets its table of every row; another tab's stay."""
    tabs = TabResults(_same)
    one = _plotted(tabs, "1", tmp_path / "10", 5)
    tabs.of("1").all = SimpleNamespace(generation=1)
    two = _plotted(tabs, "2", tmp_path / "11", 5)
    tabs.close_tab("1")
    assert not one.out.exists()
    assert tabs.tabs() == ["2"]
    assert tabs.of("1").all is None
    assert two.out.exists()


def test_a_result_coming_after_its_tab_closed_is_removed(tmp_path: Path) -> None:
    """A plot, view or layer of a request that was running when its tab closed is removed as it comes, not kept."""
    tabs = TabResults(_same)
    results = tabs.of("1")
    tabs.close_tab("1")
    plot, view = _Index(tmp_path / "10"), _Index(tmp_path / "11")
    results.set_plot(plot)
    results.set_view(view)
    layer = tmp_path / "12"
    layer.mkdir()
    results.set_layer(SimpleNamespace(out=layer), SimpleNamespace())
    assert (results.overview, results.view, results.layer) == (None, None, None)
    for gone in (plot.out, view.out, layer):
        assert not gone.exists()


def test_closing_a_tab_never_seen_does_nothing(tmp_path: Path) -> None:
    """A tab the server holds nothing of closes without an error."""
    tabs = TabResults(_same)
    one = _plotted(tabs, "1", tmp_path / "10", 5)
    tabs.close_tab("9")
    assert one.out.exists()


def test_a_tab_shown_again_drops_its_results_of_changed_data(tmp_path: Path) -> None:
    """A tab whose data changed while another was shown loses its results once shown again; one whose data did not keeps them."""
    changed: set[str] = set()
    tabs = TabResults(lambda spec: spec not in changed)
    one = _plotted(tabs, "1", tmp_path / "10", 5, spec="a")
    two = _plotted(tabs, "2", tmp_path / "11", 5, spec="b")
    _plotted(tabs, "3", tmp_path / "12", 5, spec="c")
    changed.add("a")
    assert tabs.of("1").overview is None
    assert not one.out.exists()
    assert tabs.of("2").overview is two


def test_the_tab_shown_keeps_its_results_while_its_data_changes(tmp_path: Path) -> None:
    """A change of data while a tab is shown leaves its results to its page, which draws again what it needs."""
    changed: set[str] = set()
    tabs = TabResults(lambda spec: spec not in changed)
    one = _plotted(tabs, "1", tmp_path / "10", 5, spec="a")
    changed.add("a")
    assert tabs.of("1").overview is one


def test_a_dropped_tab_moves_its_plot_id(tmp_path: Path) -> None:
    """Results dropped move the plot's number on, so that a view or selection of the dropped plot still running is dropped too."""
    tabs = TabResults(_same)
    _plotted(tabs, "1", tmp_path / "10", 50)
    before = tabs.of("1").plot_id
    _plotted(tabs, "2", tmp_path / "11", 100)
    tabs.evict(100)
    assert tabs.of("1").plot_id == before + 1
