"""Datasets the Viewer's tests open (a Parquet file, a folder of hive partitions), and the guard that keeps them off the real registry."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest


@pytest.fixture
def table_file(tmp_path: Path) -> Path:
    """Write a Parquet file of 25 rows: ``n`` 0 to 24, ``name`` ``r0`` to ``r24`` and ``kind`` a, b, c in turn.

    Its row groups hold 10 rows, so reads cross them.
    """
    path = tmp_path / "table.parquet"
    pl.DataFrame(
        {
            "n": list(range(25)),
            "name": [f"r{i}" for i in range(25)],
            "kind": [["a", "b", "c"][i % 3] for i in range(25)],
        }
    ).write_parquet(path, row_group_size=10)
    return path


@pytest.fixture
def hive_folder(tmp_path: Path) -> Path:
    """Write a folder of hive partitions: ``year=2024`` (``n`` 0, 1) and ``year=2025/month=10`` (``n`` 2, 3, 4).

    A file named ``_SUCCESS`` and a hidden folder hold nothing to read.
    """
    folder = tmp_path / "hive"
    first = folder / "year=2024"
    second = folder / "year=2025" / "month=10"
    hidden = folder / ".hidden"
    for made in (first, second, hidden):
        made.mkdir(parents=True)
    pl.DataFrame({"n": [0, 1]}).write_parquet(first / "part-0.parquet")
    pl.DataFrame({"n": [2, 3, 4]}).write_parquet(second / "part-0.parquet")
    pl.DataFrame({"n": [99]}).write_parquet(hidden / "part-0.parquet")
    (folder / "_SUCCESS").write_text("", encoding="utf-8")
    return folder


# The functions of ``winreg`` that change the registry.
_WINREG_WRITES = ("CreateKey", "CreateKeyEx", "SetValue", "SetValueEx", "DeleteKey", "DeleteKeyEx", "DeleteValue")


@pytest.fixture(autouse=True)
def no_registry_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the real ``winreg``'s writes fail in every Viewer test: no test changes this machine's registry (Issue #553)."""
    try:
        import winreg
    except ImportError:  # off Windows there is no registry to change
        return

    def refuse(*args: object, **kwargs: object) -> None:
        pytest.fail(f"a test wrote the real registry: {args}")

    for name in _WINREG_WRITES:
        monkeypatch.setattr(winreg, name, refuse)
