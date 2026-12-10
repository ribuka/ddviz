"""The Viewer's UI server: the page, its static files and the large table's routes, behind the token of the run.

This process never imports polars: the table's tasks and the transforms run
in child processes (`ddviewer.server.broker`). Every request needs the token of the run
(`ddcommon.server.auth.TokenAuth`), whose cookie is named after the port
(`cookie_name`).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from awesome_datatable_large import STATIC_DIR as LARGE_TABLE_STATIC
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from ddcommon.server.auth import TokenAuth
from ddcommon.server.static import mount_common
from ddcommon.workers.jobs import WorkerJob
from ddcommon.workers.system_memory import physical_memory
from ddviewer.server.api_table import TableAnswers, table_router
from ddviewer.server.api_transforms import transforms_router
from ddviewer.server.broker import TableBroker
from ddviewer.server.page import index_page
from ddviewer.server.transforms import Transforms
from ddviewer.shared.dataset import dataset_files
from ddviewer.shared.tasks import Op, TableTask

STATIC = Path(__file__).parents[1] / "static"
#: The share of the physical memory that the children of one Viewer may use
#: together (ddviz's default ``workers.max_memory_ratio``); not a setting.
MEMORY_RATIO = 0.5
#: How long the server waits for running requests when it stops (the window
#: closed, or Ctrl+C), before it cancels them; the app's shutdown then kills
#: their children instead of waiting for a computation to end.
SHUTDOWN_SECONDS = 1.0


def cookie_name(port: int) -> str:
    """Return the name of the cookie that carries the token of the server on `port`.

    Cookies are not kept apart by port, and the Viewer's windows share
    WebView2's user data: with one name, a later window's cookie would
    replace an earlier one's, whose requests would then be refused.

    Parameters
    ----------
    port : int
        The server's port on 127.0.0.1.

    Returns
    -------
    str
        ``ddviewer-token-<port>``.
    """
    return f"ddviewer-token-{port}"


def memory_limit(total: int | None) -> int | None:
    """Return the cap on the children's memory: `MEMORY_RATIO` of the physical memory.

    Parameters
    ----------
    total : int or None
        Physical memory in bytes; None when unknown (off Windows).

    Returns
    -------
    int or None
        The cap in bytes; None without `total`.
    """
    return None if total is None else int(total * MEMORY_RATIO)


def create_app(path: str, cache_dir: Path, token: str, port: int, desktop: bool) -> FastAPI:
    """Create the UI server of a dataset.

    Parameters
    ----------
    path : str
        Absolute path of the Parquet file or folder, which can be opened
        (`ddviewer.shared.dataset.open_problem`).
    cache_dir : pathlib.Path
        The process's own folder, which exists: the reader's caches of sorts
        and filters, the transforms' files and the children's log.
    token : str
        Secret of this run; requests without it are refused with 403.
    port : int
        The port the server listens on, which names the token's cookie.
    desktop : bool
        Serving the window: the page leaves room for the caption buttons and
        its menu shows the window's items (`ddviewer.server.page.index_page`).
        The page's title is ``ddviewer - <path>`` either way.

    Returns
    -------
    fastapi.FastAPI
        The application.
    """
    files = tuple(dataset_files(path))
    broker = TableBroker(cache_dir / "tasks")

    def make_task(op: Op, request: dict) -> TableTask:
        return TableTask(op, files, str(cache_dir), request, transforms.current())

    answers = TableAnswers(broker, make_task)
    transforms = Transforms(broker, files, cache_dir, answers.info, answers.forget)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        job = WorkerJob(memory_limit(physical_memory()))
        log = open(cache_dir / "workers.log", "ab")  # noqa: ASYNC230, SIM115 - kept open while serving
        try:
            broker.start(job, log)
            yield
        finally:
            broker.close()
            job.close()
            log.close()

    app = FastAPI(lifespan=lifespan)
    app.add_middleware(TokenAuth, token=token, cookie=cookie_name(port))
    app.mount("/large", StaticFiles(directory=LARGE_TABLE_STATIC), name="large")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    mount_common(app)
    title = f"ddviewer - {path}"

    @app.get("/")
    async def index() -> HTMLResponse:
        return HTMLResponse(index_page(STATIC / "index.html", title, desktop))

    app.include_router(table_router(answers))
    app.include_router(transforms_router(transforms, path))
    return app
