"""A file of the drawing settings opened from the graph in a new graph tab (docs/spec/ui-state.md, "グラフのタブ").

A file of the same data as the graph's opens in a new tab of the graph
(`same_data`); one of other data leaves every tab for the chooser. Pure but
for `same_data`, which resolves paths to compare them.
"""

from __future__ import annotations

import os
from pathlib import Path


def _same_paths(a: list[str], b: list[str]) -> bool:
    """Return whether two lists of paths name the same files, in order (resolved, compared as Windows does)."""
    if len(a) != len(b):
        return False
    return all(os.path.normcase(Path(x).resolve()) == os.path.normcase(Path(y).resolve()) for x, y in zip(a, b, strict=True))


# What makes two joins the same, besides their paths.
_JOIN_KEYS = ("recursive", "kind", "keys", "columns", "same_names")


def _same_join(file: dict | None, found: list[str], now: dict | None) -> bool:
    """Return whether the join of a file (``source.join``, its table found at `found`) is the graph's join `now`; both null is the same."""
    if file is None or now is None:
        return file is None and now is None
    return _same_paths(found or file["paths"], now["paths"]) and all(file[k] == now[k] for k in _JOIN_KEYS)


def _transforms(flags: list[dict]) -> list[dict]:
    """Return the transformations of columns of ``source.flags``, in order."""
    return [f for f in flags if f["kind"] == "transform"]


def same_data(content: dict, found: list[str], join_found: list[str], now: dict) -> bool:
    """Return whether a file of the drawing settings is of the graph's data.

    The four conditions of the graph tabs: the file's inputs found and
    ``recursive`` are the graph's; its join is the graph's (both null, or
    the same paths found, ``recursive``, ``kind``, ``keys``, ``columns`` and
    ``same_names``); its transformations of columns are the graph's, in
    order; and each of its other flag columns that the graph has by name
    has the same definition. Its flags the graph lacks are made once it
    opens (`new_flags`).

    Parameters
    ----------
    content : dict
        The file's content (`ddviz.shared.drawfile.parse`).
    found : list of str
        The paths its inputs were found at; empty when any is missing.
    join_found : list of str
        The paths its table joined was found at; empty without a join or
        when any is missing.
    now : dict
        The graph's data, as a file of its drawing settings would keep it
        (``GET /api/draw-file/source``): ``{paths, recursive, join, flags}``.

    Returns
    -------
    bool
        Whether the file opens in a new tab of the graph.
    """
    source = content["source"]
    if not found or source["recursive"] != now["recursive"] or not _same_paths(found, now["paths"]):
        return False
    if not _same_join(source["join"], join_found, now["join"]):
        return False
    if _transforms(source["flags"]) != _transforms(now["flags"]):
        return False
    made = {f["name"]: f for f in now["flags"] if f["kind"] != "transform"}
    return all(made.get(f["name"], f) == f for f in source["flags"] if f["kind"] != "transform")


def new_flags(content: dict, now: dict) -> list[dict]:
    """Return the flag columns of a file of the graph's data (`same_data`) that the graph lacks, in the file's order: the new tab makes them."""
    made = {f["name"] for f in now["flags"] if f["kind"] != "transform"}
    return [f for f in content["source"]["flags"] if f["kind"] != "transform" and f["name"] not in made]


def tab_name(json_path: Path) -> str:
    """Return the name of the tab a file of the drawing settings opens in: its name without ``.ddviz.json``, else ``.json`` (in any case)."""
    name = json_path.name
    for suffix in (".ddviz.json", ".json"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)] or name
    return name
