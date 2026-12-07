"""The free names of the columns an app adds, and the names of the columns a join adds (`ddcommon.shared.names`)."""

from __future__ import annotations

from ddcommon.shared.names import free_name, joined_names


def test_a_free_base_stays() -> None:
    """`base` free is the name, whatever `first` is."""
    assert free_name("duplicated", "duplicated", {"n"}) == "duplicated"


def test_a_taken_base_moves_to_the_first_free_one_of_first() -> None:
    """A taken `base` gives `first` when free, else `first_2`, `first_3`, ... (case counts)."""
    assert free_name("n", "n_joined", {"n"}) == "n_joined"
    assert free_name("d", "d", {"d", "d_2", "D_3"}) == "d_3"


def test_the_example_of_the_issue() -> None:
    """``lot, temp`` joined by ``lot`` to ``lot, temp, vendor`` add ``_joined, temp_joined, vendor``."""
    names = joined_names(["lot", "temp"], ["temp", "vendor"], {}, True)
    assert names == {"_joined": None, "temp_joined": "temp", "vendor": "vendor"}


def test_free_names_stay() -> None:
    """Columns whose names are free keep them; a join by rows adds no ``_joined``."""
    names = joined_names(["a"], ["b", "c"], {}, False)
    assert names == {"b": "b", "c": "c"}


def test_taken_names_move_to_the_first_free_one() -> None:
    """A taken name gets ``_joined``, then ``_joined_2``, ...; ``_joined`` itself ``_joined_2``, ..."""
    taken = ["n", "n_joined", "m", "_joined", "_joined_2"]
    names = joined_names(taken, ["n", "m", "N"], {}, True)
    assert list(names) == ["_joined_3", "n_joined_2", "m_joined", "N"]
    assert names["_joined_3"] is None


def test_names_decided_earlier_are_taken() -> None:
    """A name a column took is taken for the next ones: ``x`` then ``x_joined`` of the joined table."""
    names = joined_names(["x"], ["x_joined", "x"], {}, False)
    assert names == {"x_joined": "x_joined", "x_joined_2": "x"}


def test_the_joined_tables_files_are_always_renamed() -> None:
    """A joined table of several files adds ``source_joined`` and ``filename_joined`` last, free or not."""
    names = joined_names(["a"], ["b"], {"source": "source", "filename": "filename"}, True)
    assert list(names) == ["_joined", "b", "source_joined", "filename_joined"]
    assert names["source_joined"] == "source"
    names = joined_names(
        ["source_joined"], ["filename_joined"], {"source_2": "source", "filename": "filename"}, False
    )
    assert names == {
        "filename_joined": "filename_joined",
        "source_joined_2": "source_2",
        "filename_joined_2": "filename",
    }


def test_one_file_adds_no_file_columns() -> None:
    """A joined table of one file has no added columns to add."""
    assert list(joined_names(["a"], ["source", "filename"], {}, False)) == [
        "source",
        "filename",
    ]
