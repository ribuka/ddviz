"""Fixtures of the tests in `tests/server`: the UI server they start, and a clock of their own for what runs after minutes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Generator, Sequence
from contextlib import AbstractContextManager, contextmanager
from itertools import count
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ddviz.server.app import create_app
from ddviz.server.settings import Settings
from ddviz.server.settings_store import SettingsStore


class Clock:
    """Calls scheduled for later (as ``loop.call_later`` schedules them), run as the test moves the time on."""

    def __init__(self) -> None:
        self.now = 0.0
        self.calls: list[Call] = []

    def schedule(self, delay: float, call: Callable[[], None]) -> Call:
        """Schedule `call` after `delay` seconds."""
        scheduled = Call(self.now + delay, call)
        self.calls.append(scheduled)
        return scheduled

    async def advance(self, seconds: float) -> None:
        """Move the time on, run the calls due, and let the stops they start end."""
        self.now += seconds
        for scheduled in [c for c in self.calls if c.at <= self.now and not c.cancelled]:
            self.calls.remove(scheduled)
            scheduled.call()
        for _ in range(3):
            await asyncio.sleep(0)


class Call:
    """A call scheduled at `at`."""

    def __init__(self, at: float, call: Callable[[], None]) -> None:
        self.at = at
        self.call = call
        self.cancelled = False

    def cancel(self) -> None:
        """Cancel the call."""
        self.cancelled = True


@pytest.fixture
def clock() -> Clock:
    """Return a clock of the test's own, at 0 with nothing scheduled."""
    return Clock()


@pytest.fixture
def token() -> str:
    """Return the token of the run that the served pages need."""
    return "secret-of-the-run"


@pytest.fixture
def serve(
    tmp_path: Path, token: str
) -> Callable[..., AbstractContextManager[TestClient]]:
    """Return a function that starts the UI server for an input under `tmp_path`.

    Each call writes the task output under its own folder: ``run`` for the
    first, then ``run2``, ``run3`` and so on. All calls share the column
    cache ``cache`` (unless given another) and the history ``history``, so a
    server started after another one finds what that one kept.
    """
    calls = count(1)

    @contextmanager
    def start(
        paths: Sequence[Path | str],
        *,
        settings: Settings | SettingsStore | None = None,
        recursive: bool = False,
        visit: bool = True,
        cache: Path | None = None,
        **options: object,
    ) -> Generator[TestClient]:
        """Serve `paths` until the block ends.

        Parameters
        ----------
        paths : Sequence[Path | str]
            The input: files, folders or both.
        settings : Settings | SettingsStore | None
            The settings, as they are or already in a store; the defaults when None.
        recursive : bool
            Whether folders are read with their subfolders.
        visit : bool
            Whether to open the page with the token first, so the client
            sends it in a cookie; when False the client has never used it.
        cache : Path | None
            The root of the column cache; ``cache`` under `tmp_path` when None.
        **options : object
            The keyword arguments of `create_app` after the token.

        Yields
        ------
        TestClient
            The client of the started server.
        """
        call = next(calls)
        root = tmp_path / ("run" if call == 1 else f"run{call}")
        root.mkdir()
        if isinstance(settings, SettingsStore):
            store = settings
        else:
            store = SettingsStore(Settings() if settings is None else settings)
        app = create_app(
            [str(p) for p in paths],
            recursive,
            root,
            tmp_path / "cache" if cache is None else cache,
            tmp_path / "history",
            store,
            token,
            **options,
        )
        with TestClient(app) as client:
            if visit:
                assert client.get("/", params={"token": token}).status_code == 200
            yield client

    return start
