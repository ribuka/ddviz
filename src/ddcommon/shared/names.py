"""The names of the columns an app adds: the first free one of a series (case-sensitive, like the schema), and the names of the columns a join adds.

ddviz names its flags by `free_name` (`ddviz.server.flags`), and the Viewer
its flags of duplicates (`ddviewer.server.duplicates`). A join of ddviz
(`ddviz.server.source.Source.join`) and of the Viewer
(`ddviewer.compute.join`) adds, after the columns of the table, in order:
``_joined`` (by keys only: ``both`` or ``left_only`` per row), the columns
of the joined table but its keys, and, for ddviz, its added columns
(``source_joined``, ``filename_joined``, for a joined table of several
files). A name already taken (case-sensitive, like the schema) moves to the
first free one of a series (a column left out takes no name):

- ``_joined``: ``_joined_2``, ``_joined_3``, ...
- a column ``n``: ``n_joined``, ``n_joined_2``, ...
- an added column of kind ``k``: always ``k_joined``, then ``k_joined_2``, ...
"""

from __future__ import annotations

from collections.abc import Iterable

#: The name of the column a join by keys adds first: ``both`` or ``left_only`` per row.
INDICATOR = "_joined"
#: What a column of the joined table whose name is taken gets after its name.
SUFFIX = "_joined"


def free_name(base: str, first: str, taken: set[str]) -> str:
    """Return `base` when free, else the first free name of `first`, `first_2`, ...

    Parameters
    ----------
    base : str
        The name wanted.
    first : str
        The first name of the series tried when `base` is taken.
    taken : set of str
        The names taken.

    Returns
    -------
    str
        The name.
    """
    if base not in taken:
        return base
    name, n = first, 1
    while name in taken:
        n += 1
        name = f"{first}_{n}"
    return name


def joined_names(
    taken: Iterable[str],
    columns: list[str],
    generated: dict[str, str],
    indicator: bool,
) -> dict[str, str | None]:
    """Return the names of the columns a join adds, in order, with the column of the joined table each holds.

    Parameters
    ----------
    taken : iterable of str
        The columns of the table, its added columns included.
    columns : list of str
        The columns of the joined table to add, in its order: its keys and
        its added columns are left out.
    generated : dict of str to str
        The added columns of the joined table to add, with their kinds
        (ddviz's ``source`` and ``filename``: `ddviz.shared.generated`);
        empty for the Viewer.
    indicator : bool
        Whether ``_joined`` comes first (a join by keys).

    Returns
    -------
    dict of str to str or None
        Per added column, in order, the column of the joined table; None for
        ``_joined``.
    """
    used = set(taken)
    names: dict[str, str | None] = {}

    def add(name: str, source: str | None) -> None:
        used.add(name)
        names[name] = source

    if indicator:
        add(free_name(INDICATOR, INDICATOR, used), None)
    for column in columns:
        add(free_name(column, column + SUFFIX, used), column)
    for column, kind in generated.items():
        first = kind + SUFFIX
        add(free_name(first, first, used), column)
    return names
