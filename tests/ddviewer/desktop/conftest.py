"""The registry the association's tests use in place of the user's: a dictionary in memory, and Explorer's notice recorded."""

from __future__ import annotations

import pytest

from ddviewer.desktop import association


class FakeRegistry:
    r"""`ddviewer.desktop.association.Registry` over a dictionary ``{key: {name: value}}`` under ``HKEY_CURRENT_USER``.

    A key that is there is in `keys`, its parents too (as ``CreateKey``
    makes them). Deleting a missing key or value raises `FileNotFoundError`,
    as ``winreg`` does. `refused` makes every write raise it, as a key the
    user may not write.
    """

    def __init__(self, keys: dict[str, dict[str, str]] | None = None) -> None:
        self.keys: dict[str, dict[str, str]] = {}
        self.refused: OSError | None = None
        for key, values in (keys or {}).items():
            self._make(key)
            self.keys[key].update(values)

    def _make(self, key: str) -> None:
        parts = key.split("\\")
        for end in range(1, len(parts) + 1):
            self.keys.setdefault("\\".join(parts[:end]), {})

    def _under(self, key: str) -> list[str]:
        return [k for k in self.keys if k.startswith(key + "\\")]

    def read_value(self, key: str, name: str) -> str | None:
        """Return the value, None when missing."""
        return self.keys.get(key, {}).get(name)

    def write_value(self, key: str, name: str, value: str) -> None:
        """Write the value, making the key and its parents; raise `refused` when set."""
        if self.refused is not None:
            raise self.refused
        self._make(key)
        self.keys[key][name] = value

    def delete_value(self, key: str, name: str) -> None:
        """Delete the value."""
        if name not in self.keys.get(key, {}):
            raise FileNotFoundError(key, name)
        del self.keys[key][name]

    def delete_tree(self, key: str) -> None:
        """Delete the key and the keys under it."""
        if key not in self.keys:
            raise FileNotFoundError(key)
        for k in [key, *self._under(key)]:
            del self.keys[k]

    def has_key(self, key: str) -> bool:
        """Return whether the key is there."""
        return key in self.keys

    def is_empty(self, key: str) -> bool:
        """Return whether the key holds neither values nor keys."""
        if key not in self.keys:
            raise FileNotFoundError(key)
        return not self.keys[key] and not self._under(key)

    def snapshot(self) -> dict[str, dict[str, str]]:
        """Return a copy of every key and its values."""
        return {k: dict(v) for k, v in self.keys.items()}


@pytest.fixture
def registry() -> FakeRegistry:
    r"""Return a registry in memory that holds another app's association, ``Software\Classes\.csv``."""
    return FakeRegistry({r"Software\Classes\.csv": {"": "Excel.CSV"}})


@pytest.fixture(autouse=True)
def notified(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record Explorer's notices (`association.notify`) instead of sending them."""
    sent: list[str] = []
    monkeypatch.setattr(association, "notify", lambda: sent.append("changed"))
    return sent
