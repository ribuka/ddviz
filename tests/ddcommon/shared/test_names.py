"""The free names of the columns an app adds (`ddcommon.shared.names`)."""

from __future__ import annotations

from ddcommon.shared.names import free_name


def test_a_free_base_stays() -> None:
    """`base` free is the name, whatever `first` is."""
    assert free_name("duplicated", "duplicated", {"n"}) == "duplicated"


def test_a_taken_base_moves_to_the_first_free_one_of_first() -> None:
    """A taken `base` gives `first` when free, else `first_2`, `first_3`, ... (case counts)."""
    assert free_name("n", "n_joined", {"n"}) == "n_joined"
    assert free_name("d", "d", {"d", "d_2", "D_3"}) == "d_3"
