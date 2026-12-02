"""Tests of the drawn results' lifetimes."""

from __future__ import annotations

from pathlib import Path

from ddviz.server.results import Results


class _Index:
    """Stands for a `HoverIndex`: a result's directory and its files to close."""

    def __init__(self, out: Path) -> None:
        out.mkdir()
        self.out = out
        self.closed = False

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
