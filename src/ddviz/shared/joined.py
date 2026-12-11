"""The columns a join adds to the input, and what names their parts.

An input can take the columns of another table (the joined table) side by
side, by keys or by the order of the rows (`ddviz.server.source.Source.join`).
The names of the columns it adds are those of the Viewer's join
(`ddcommon.shared.names.joined_names`).
"""

from __future__ import annotations

import hashlib
import json

KINDS = ("key", "rows")
# What a join adding all the columns of the joined table does with one named
# like a column of the input: leave it out when it holds the same values in
# the rows joined, else add it renamed (the default); or leave it out.
SAME_NAMES = ("skip_equal", "skip")
# What a join adding all the columns does when no `SAME_NAMES` is given.
SAME_NAMES_DEFAULT = "skip_equal"
# The values of the indicator, as `polars_helpers.merge` writes them.
BOTH = "both"
LEFT_ONLY = "left_only"
# The state of a row of the joined table no row of the input matches, in
# the rows of both tables of a dry run (`ddviz.compute.joinrows`).
RIGHT_ONLY = "right_only"
# Types that cannot be keys, as their text starts: nested values.
NESTED = ("List", "Array", "Struct")
# The column of a part of the map (`ddviz.compute.join`): per row of the
# input, the row of the joined table, or null.
MAP_COLUMN = "row"


def join_id(
    kind: str,
    input_key: str,
    files: dict,
    keys: list[dict[str, str]],
    rows: list[int],
    paths: list[str],
    orders: list[list[str]],
) -> str:
    """Return what tells a join apart from another: it names the parts the join writes.

    Parameters
    ----------
    kind : str
        ``"key"`` or ``"rows"``.
    input_key : str
        What names the joined table's input in the column cache
        (`ddviz.shared.cache.ColumnCache.key`).
    files : dict
        The size and modification time of each file of the joined table
        (``files`` of its ``source.json``): a changed file makes another join.
    keys : list of dict of str to str
        Per pair of keys, ``{"left", "right", "left_dtype", "right_dtype"}``:
        the two types decide the type they are compared in.
    rows : list of int
        The rows of each file of the input, for a join by rows: a part of a
        file holds the joined table's rows from those of the files before.
        Empty for a join by keys, whose parts depend on the file alone.
    paths : list of str
        The paths of the input and of the joined table as given, absolute
        (`ddviz.shared.generated.part_key`): the cache knows an input by its
        resolved paths, while the values of their added columns
        (``source``), and so a key on them and the rows it matches, hold
        the paths as given.
    orders : list of list of str
        The names of the files of the input and of the joined table in
        reading order (``order`` of their ``source.json``): a join by keys
        holds row numbers of the joined table, and a join by rows cuts the
        joined table by the rows of the input's files before, so another
        order of either makes another join.

    Returns
    -------
    str
        32 hexadecimal digits.
    """
    text = json.dumps(
        {
            "kind": kind,
            "input": input_key,
            "files": files,
            "keys": keys,
            "rows": rows,
            "paths": paths,
            "orders": orders,
        },
        sort_keys=True,
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def joined_part_key(dtype: str, join: str, column: str | None) -> str:
    """Return what names the parts of a column a join adds, besides its name (`ddviz.shared.cache.ColumnCache.parts`).

    Parameters
    ----------
    dtype : str
        The type of the column.
    join : str
        The join (`join_id`).
    column : str or None
        The column of the joined table it holds; None for ``_joined``.

    Returns
    -------
    str
        The key.
    """
    held = "\0indicator" if column is None else f"\0column:{column}"
    return f"{dtype}\0joined:{join}{held}"


def map_part_key(join: str) -> str:
    """Return what names the parts of a join's map (`MAP_COLUMN`), besides `MAP_COLUMN`."""
    return f"map\0joined:{join}"
