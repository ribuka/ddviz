"""The results each graph tab drew last: the overview, the zoomed view, the selection layer and the table of every row.

A plot first aggregates its overview (the whole data range). Zooming and
panning aggregate the view again in a worker; the overview's result is kept
so that going back to it needs no worker. Each result's files stay open
(`HoverIndex`) for hovers until a newer result replaces it, which removes its
directory: no worker reads a result's directory (a save carries the spec it
writes the rows of, `ddviz.shared.tasks.PlotDataTask`).

The window's page has graph tabs (docs/spec/ui-state.md, "グラフのタブ"),
and each request of the results names its tab (`TabResults`): the results of
a tab not shown stay, so that the page draws them again without a worker
when the tab is shown again, until their hover files are dropped for the
limit (`TabResults.evict`), the data they read changes, or the tab closes.
The browser's page has no tabs: its requests name the tab ``""``.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ddviz.server.hover import HoverIndex
from ddviz.server.tablecache import every_row_table, selection_table
from ddviz.shared.scatter import LocalFilter, ScatterSpec, Selection


@dataclass(frozen=True)
class Layer:
    """The selected rows aggregated over a drawn result.

    Parameters
    ----------
    out : pathlib.Path
        Directory of the selection task's result.
    spec : ScatterSpec
        The task's spec; the table reads the selected rows with it.
    images : list
        Where each series' PNG lies in the images file.
    rows : int
        Number of selected rows.
    """

    out: Path
    spec: ScatterSpec
    images: list
    rows: int


@dataclass(frozen=True)
class AllRows:
    """The table of every row the page registered last (``POST /api/table/all``).

    Parameters
    ----------
    generation : int
        Its number, raised by every registration.
    filters : list of LocalFilter
        The local filter its rows pass (`ddviz.server.plan.parse_filters`).
    """

    generation: int
    filters: list[LocalFilter]


def drop(index: HoverIndex | None) -> None:
    """Close a result's hover files and remove its directory."""
    if index is not None:
        index.close()
        shutil.rmtree(index.out, ignore_errors=True)


class Results:
    """The drawn results of a graph tab, the selection over them, and its table of every row."""

    def __init__(self) -> None:
        self.overview: HoverIndex | None = None
        self.view: HoverIndex | None = None
        # Bumped by every new plot's result, so that a view, a resized
        # overview or a selection of an older plot is dropped. A plot that
        # fails leaves it: the views of the drawn plot stay valid.
        self.plot_id = 0
        self.selection: Selection | None = None
        self.layer: Layer | None = None
        # The folders of the table's caches of every layer of the selection
        # (`ddviz.server.tablecache.selection_table`): a layer made again
        # for the same selection (a zoom, a filter) leaves its table the
        # same, so a read of an older layer may still run (Issue #782).
        self._selection_tables: set[str] = set()
        self.all: AllRows | None = None
        # Set once the tab closed (`TabResults.close_tab`): a result of a
        # request still running then is dropped as it comes.
        self.closed = False

    def opened(self, task: int) -> HoverIndex | None:
        """Return the open result (the overview or the view) of a task, if any."""
        return next(
            (
                i
                for i in (self.view, self.overview)
                if i is not None and i.out.name == str(task)
            ),
            None,
        )

    def set_plot(self, index: HoverIndex) -> None:
        """Make a new plot's result the overview, dropping the old results and the selection; drop it instead once the tab closed."""
        if self.closed:
            drop(index)
            return
        self.plot_id += 1
        # Open the new result before closing the old ones, whose files are
        # memory-mapped and cannot be removed while open on Windows.
        old = (self.overview, self.view)
        self.overview, self.view = index, None
        for o in old:
            drop(o)
        self.clear_selection()

    def set_view(self, index: HoverIndex) -> None:
        """Make a result the zoomed view, dropping the old one; drop it instead once the tab closed."""
        if self.closed:
            drop(index)
            return
        old, self.view = self.view, index
        drop(old)

    def set_overview(self, index: HoverIndex) -> None:
        """Make a result of the same plot at another size the overview, dropping the old one; drop it instead once the tab closed."""
        if self.closed:
            drop(index)
            return
        old, self.overview = self.overview, index
        drop(old)

    def set_layer(self, layer: Layer, selection: Selection) -> None:
        """Keep a selection and its layer, removing the old layer; remove it instead once the tab closed."""
        if self.closed:
            shutil.rmtree(layer.out, ignore_errors=True)
            return
        old, self.layer = self.layer, layer
        if selection is not self.selection:
            self._selection_tables = set()
        self._selection_tables.add(selection_table(layer.out))
        self.selection = selection
        if old is not None:
            shutil.rmtree(old.out, ignore_errors=True)

    def clear_selection(self) -> None:
        """Forget the selection and remove its layer."""
        self.selection = None
        if self.layer is not None:
            shutil.rmtree(self.layer.out, ignore_errors=True)
        self.layer = None
        self._selection_tables = set()

    def tables(self) -> set[str]:
        """Return the names of the folders of the caches of the tables the tab shows (`ddviz.server.tablecache`).

        Those of every layer of its selection, which the table shows until
        the selection changes (`ddviz.server.api_table.TableAnswers.current`),
        and its table of every row's.
        """
        names = set(self._selection_tables)
        if self.all is not None:
            names.add(every_row_table(self.all.generation))
        return names

    def hover_bytes(self) -> int:
        """Return the bytes the hover files of the open results take."""
        return sum(i.manifest.hover_bytes for i in (self.overview, self.view) if i is not None)

    def specs(self) -> list[ScatterSpec]:
        """Return the specs of the open results and of the selection layer."""
        opened = [i.manifest.spec for i in (self.overview, self.view) if i is not None]
        return opened + ([self.layer.spec] if self.layer is not None else [])

    def forget(self) -> None:
        """Drop the results and the selection, removing their directories; the table of every row stays.

        The plot's number moves on, so that a view, an overview or a
        selection of the dropped plot still running is dropped too.
        """
        self.plot_id += 1
        old = (self.overview, self.view)
        self.overview = self.view = None
        for o in old:
            drop(o)
        self.clear_selection()

    def close(self) -> None:
        """Close the hover files of the results."""
        for index in (self.overview, self.view):
            if index is not None:
                index.close()


class TabResults:
    """The results of each graph tab, by the tab's name, and the tab shown.

    The tab shown is the one whose request came last (`of`): the page
    sends no request for a tab it does not show. When a tab is shown again
    after another, its results are dropped if the data they read changed
    meanwhile (a column transformed, a flag painted or made again).

    Parameters
    ----------
    same_data : callable
        Returns whether the columns a spec reads are still those it read
        (`ddviz.server.source.Source.reads_same`).
    """

    def __init__(self, same_data: Callable[[ScatterSpec], bool]) -> None:
        self.same_data = same_data
        # In the order the tabs were shown, the one shown longest ago first.
        self._tabs: dict[str, Results] = {}
        self.shown: str | None = None

    def of(self, tab: str) -> Results:
        """Return the results of the tab `tab` (new ones for a tab not seen yet), as the tab shown now.

        A tab shown after another drops its results whose data changed
        since (`same_data`).
        """
        results = self._tabs.pop(tab, None) or Results()
        self._tabs[tab] = results
        if tab != self.shown:
            self.shown = tab
            if not all(self.same_data(spec) for spec in results.specs()):
                results.forget()
        return results

    def tabs(self) -> list[str]:
        """Return the tabs with results, the one shown longest ago first."""
        return list(self._tabs)

    def tables(self) -> set[str]:
        """Return the names of the folders of the caches of the tables every tab shows (`Results.tables`)."""
        return set().union(*(r.tables() for r in self._tabs.values()))

    def hover_bytes(self) -> int:
        """Return the bytes the hover files of every tab's open results take."""
        return sum(r.hover_bytes() for r in self._tabs.values())

    def evict(self, max_bytes: int) -> None:
        """Drop the results of the tabs not shown, the one shown longest ago first, until the hover files of every tab take at most `max_bytes`.

        The results of the tab shown are never dropped.
        """
        for tab, results in self._tabs.items():
            if self.hover_bytes() <= max_bytes:
                return
            if tab != self.shown:
                results.forget()

    def close_tab(self, tab: str) -> None:
        """Drop the results of a tab closed, its table of every row too."""
        results = self._tabs.pop(tab, None)
        if results is not None:
            results.forget()
            results.closed = True
        if self.shown == tab:
            self.shown = None

    def close(self) -> None:
        """Close the hover files of every tab's results."""
        for results in self._tabs.values():
            results.close()
