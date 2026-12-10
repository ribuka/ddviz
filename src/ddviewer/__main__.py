"""Command line entry of the Viewer.

``ddviewer <path>`` opens a Parquet file or folder (with its subfolders) in a
window; without a path the window shows the start screen and the file
dialog; with several, this process opens the first and starts one more
Viewer process for each of the others. ``ddviewer --port N <path>`` only
serves the UI on that port, for a browser in development, and prints the URL
with the token to open. ``--worker`` (not in ``--help``) runs a child
process of the table; with ``--reuse`` too, one that answers task after task
(`ddviewer.workers.worker`).
"""

from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path


def _parser() -> argparse.ArgumentParser:
    """Return the parser of the command line (without ``--worker``, taken before it)."""
    parser = argparse.ArgumentParser(prog="ddviewer")
    parser.add_argument(
        "paths",
        nargs="*",
        metavar="path",
        help="Parquet file or folder to view; each path after the first opens in a window of its own",
    )
    parser.add_argument(
        "--port",
        type=int,
        help="serve one path on this port for a browser, without a window",
    )
    return parser


def _window(paths: list[str]) -> int:
    """Open the first path (or the start screen) in the window, and the others in processes of their own."""
    from ddcommon.desktop.dll_access import unblock_or_warn
    from ddviewer.desktop.appdir import app_dir, show_warning
    from ddviewer.desktop.cache import process_cache
    from ddviewer.desktop.launch import open_viewer
    from ddviewer.shared.dataset import dataset_label, open_problem

    for other in paths[1:]:
        open_viewer(other)
    path = paths[0] if paths else None
    problem = None if path is None else open_problem(path)
    if problem is not None:
        show_warning(problem)
        return 1
    # Before the window module: pywebview loads pythonnet's DLLs.
    if not unblock_or_warn(show_warning):
        return 1
    from ddviewer.desktop.window import run_window
    from ddviewer.server.app import SHUTDOWN_SECONDS, create_app

    with process_cache(app_dir()) as cache_dir:
        return run_window(
            path,
            lambda p, token, port: create_app(p, cache_dir, token, port, desktop=True),
            open_problem,
            dataset_label,
            SHUTDOWN_SECONDS,
        )


def _serve(path: str, port: int) -> int:
    """Serve one path on `port` for a browser until stopped."""
    from ddviewer.desktop.appdir import app_dir, show_warning
    from ddviewer.desktop.cache import process_cache
    from ddviewer.shared.dataset import open_problem

    problem = open_problem(path)
    if problem is not None:
        show_warning(problem)
        return 1
    import uvicorn

    from ddviewer.server.app import SHUTDOWN_SECONDS, create_app

    token = secrets.token_urlsafe(32)
    with process_cache(app_dir()) as cache_dir:
        # Opening this URL once moves the token into a cookie of the browser.
        print(f"ddviewer: http://127.0.0.1:{port}/?token={token}", flush=True)
        uvicorn.run(
            create_app(path, cache_dir, token, port, desktop=False),
            host="127.0.0.1",
            port=port,
            timeout_graceful_shutdown=SHUTDOWN_SECONDS,
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse the command line and run the window, the server or a child process.

    Parameters
    ----------
    argv : list of str or None
        The arguments; None reads ``sys.argv``.

    Returns
    -------
    int
        Exit code: 0 when the run ended normally, 1 for a path that cannot
        be opened or a failed run, 2 for wrong arguments.
    """
    from ddcommon.desktop.splash import close_splash

    args = sys.argv[1:] if argv is None else argv
    if "--worker" in args:
        close_splash()  # a start that opens no window
        from ddviewer.workers.worker import main as worker_main

        return worker_main(args)
    parser = _parser()
    parsed = parser.parse_args(args)
    paths = [str(Path(p).resolve()) for p in parsed.paths]
    if parsed.port is None:
        return _window(paths)
    close_splash()
    if len(paths) != 1:
        parser.error("--port needs exactly one Parquet file or folder")
    return _serve(paths[0], parsed.port)


if __name__ == "__main__":
    sys.exit(main())
