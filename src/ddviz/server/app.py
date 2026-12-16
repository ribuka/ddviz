"""UI server: serves the page, runs plot tasks in workers, and answers hovers.

This process never imports polars; it only reads the files the workers
write. The routes live in `ddviz.server.api_source` (the columns),
`ddviz.server.api_join` (the join of another table),
`ddviz.server.api_plot` (drawing and hovers), `ddviz.server.api_export` (the
plot's data), `ddviz.server.api_events` (the progress events),
`ddviz.server.api_selection` (the selection), `ddviz.server.api_table`
(the table of the selected rows),
`ddviz.server.api_drawfile` (the file of the drawing settings) and, in the
window, `ddviz.server.api_saves` (the saved files). Every request needs the
token of the run
(`ddviz.server.auth`).
"""

from __future__ import annotations

import shutil
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from awesome_datatable_large import STATIC_DIR as LARGE_TABLE_STATIC
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from ddviz.server.admission import Admission
from ddviz.server.api_drawfile import drawfile_router
from ddviz.server.api_events import events_router
from ddviz.server.api_export import export_router
from ddviz.server.api_flags import flags_router
from ddviz.server.api_history import history_router
from ddviz.server.api_join import join_router
from ddviz.server.api_memory import memory_router
from ddviz.server.api_plot import plot_router
from ddviz.server.api_saves import SaveActions, saves_router
from ddviz.server.api_selection import selection_router
from ddviz.server.api_source import source_router
from ddviz.server.api_table import table_router
from ddviz.server.api_transforms import transforms_router
from ddviz.server.auth import TokenAuth
from ddviz.server.broker import TaskBroker
from ddviz.server.exporting import Exporting
from ddviz.server.history import SearchHistory, history_file
from ddviz.server.memory import FrontendPids, MemoryMeter
from ddviz.server.page import index_page
from ddviz.server.results import TabResults
from ddviz.server.settings_store import SettingsStore
from ddviz.server.source import Source
from ddviz.shared.inputs import input_label
from ddviz.workers.jobs import WorkerJob
from ddviz.workers.slots import HeavySlots
from ddviz.workers.system_memory import physical_memory

STATIC = Path(__file__).parents[1] / "static"
#: The cookie that carries the token (`ddviz.server.auth.TokenAuth`).
COOKIE = "ddviz-token"


def _mount_static(app: FastAPI) -> None:
    """Serve the files of the page: the large table's, the app's and the title bar's row."""
    # The large table's script and stylesheet (`ddviz.server.api_table`);
    # mounted first, since the first mount whose path matches answers.
    app.mount("/static/large", StaticFiles(directory=LARGE_TABLE_STATIC), name="large")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    # The title bar's row (`ddviz.desktop.titlebar.STATIC`), which the
    # windows' own pages embed.
    app.mount("/common", StaticFiles(directory=STATIC / "common"), name="common")


def create_app(
    data_paths: list[str],
    recursive: bool,
    root: Path,
    cache_root: Path,
    history_root: Path,
    settings: SettingsStore,
    token: str,
    frontend_pids: FrontendPids | None = None,
    desktop: bool = False,
    saves: SaveActions | None = None,
    initial_draw: dict | None = None,
) -> FastAPI:
    """Create the UI server for a Parquet file, a folder of them or several files.

    Parameters
    ----------
    data_paths : list of str
        Parquet file, folder of Parquet files, or several Parquet files, to
        plot (`ddviz.server.source.Source`).
    recursive : bool
        For a folder, also read the files in its subfolders.
    root : pathlib.Path
        Empty directory for task outputs and the worker log; removed on shutdown.
    cache_root : pathlib.Path
        Directory of the column cache; kept across runs.
    history_root : pathlib.Path
        Directory of the column list's search histories, one file per input
        (`ddviz.server.history`); kept across runs.
    settings : SettingsStore
        The settings in effect, which the routes read when a task or request
        starts (`ddviz.server.settings_store`).
    token : str
        Secret of this run; requests without it are refused with 403.
    frontend_pids : callable or None
        Returns the ids of the window's WebView2 processes for the memory in
        the footer (`ddviz.server.memory`); None in a browser.
    desktop : bool
        Serving the desktop window: the page draws its title bar
        (`ddviz.server.page.index_page`).
    saves : SaveActions or None
        The window's saves of the plot's data, which the page opens, shows
        in their folder or cancels (`ddviz.server.api_saves`); None in a
        browser, which has no such routes.
    initial_draw : dict or None
        The content of the file of the drawing settings opened with the input
        on the window's chooser (`ddviz.shared.drawfile`), which the page
        applies once loaded (``/api/initial-draw``); None otherwise.

    Returns
    -------
    fastapi.FastAPI
        The application.
    """
    broker = TaskBroker(root)
    source = Source(
        data_paths,
        recursive,
        cache_root,
        root / "level-index",
        lambda: settings.current.cache,
        broker,
        root / "transform-types",
    )
    tabs = TabResults(lambda spec: source.reads_same(spec.files))
    exporting = Exporting()
    meter = MemoryMeter(frontend_pids)
    history = SearchHistory(
        history_file(history_root, source.paths),
        source.paths,
        lambda: settings.current.columns.max_history,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        job = WorkerJob(settings.current.workers.memory_limit(physical_memory()))
        log = open(root / "workers.log", "ab")  # noqa: ASYNC230, SIM115 - kept open while serving
        server = settings.current.server
        # One user needs no slot: their tasks never meet another's.
        slots = HeavySlots(server.max_heavy_jobs if server.max_users > 1 else None)
        broker.start(
            job,
            log,
            admission=Admission(slots, server),
            idle_minutes=lambda: settings.current.workers.idle_minutes,
        )
        meter.job = job
        try:
            yield
        finally:
            meter.job = None
            # The background tasks first: one still running could give a
            # task to a pool already closed (Issue #593).
            await source.close()
            broker.close()
            await source.clear_table_caches()
            job.close()
            tabs.close()
            log.close()
            shutil.rmtree(root, ignore_errors=True)

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(TokenAuth, token=token, cookie=COOKIE)
    _mount_static(app)

    title = f"ddviz - {input_label(data_paths)}" if desktop else None

    @app.get("/")
    async def index() -> HTMLResponse:
        return HTMLResponse(index_page(STATIC / "index.html", title))

    @app.get("/api/settings")
    async def page_settings() -> dict:
        """Return the settings the page draws with: the opacity of the legend's inactive series, the DPI of the copied graph image, the most intervals of a numeric color column and the most graph tabs."""
        plot = settings.current.plot
        return {
            "inactive_opacity": plot.legend.inactive_opacity,
            "max_levels": plot.max_levels,
            "image_copy_dpi": plot.image_copy.dpi,
            "max_tabs": plot.max_tabs,
        }

    app.include_router(source_router(source, lambda: settings.current.columns.max_listed))
    app.include_router(join_router(source, lambda: settings.current.columns.max_listed))
    app.include_router(flags_router(source, tabs))
    app.include_router(transforms_router(source))
    app.include_router(history_router(history))
    app.include_router(drawfile_router(source, initial_draw))
    app.include_router(memory_router(meter))
    app.include_router(
        plot_router(
            source,
            tabs,
            broker,
            lambda: settings.current,
        )
    )
    app.include_router(export_router(source, tabs, broker, exporting))
    app.include_router(events_router(broker))
    app.include_router(selection_router(source, tabs, broker))
    app.include_router(
        table_router(source, tabs, broker, exporting, lambda: settings.current.table.idle_minutes)
    )
    if saves is not None:
        app.include_router(saves_router(saves))
    return app
