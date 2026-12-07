"""The names of the columns an app adds: the first free one of a series (case-sensitive, like the schema).

ddviz names the columns a join adds and its flags by it
(`ddviz.shared.joined`, `ddviz.server.flags`), and the Viewer its flags of
duplicates (`ddviewer.server.duplicates`).
"""

from __future__ import annotations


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
