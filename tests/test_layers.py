"""Boundaries between the packages (ddcommon, ddviz, ddviewer), their subpackages and the processes."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"

# The packages each package may import: the shared one, ddcommon, imports
# neither app, and the apps import ddcommon but not each other.
PACKAGES = {
    "ddcommon": {"ddcommon"},
    "ddviz": {"ddcommon", "ddviz"},
    "ddviewer": {"ddcommon", "ddviewer"},
}
# The subpackages each subpackage may import, besides itself; the same rule
# holds within a package and across them (`ddviz.server` may import
# `ddcommon.workers`, `ddviz.desktop` only `ddcommon.desktop`).
ALLOWED = {
    "shared": set(),
    "compute": {"shared"},
    "workers": set(),
    "server": {"shared", "workers"},
    "desktop": set(),
}
# Modules that may import more subpackages of their own package: the worker's
# entry point imports the tasks once the worker has started.
EXCEPTIONS = {"ddviz.workers.worker": {"compute"}, "ddviewer.workers.worker": {"compute"}}
# The awesome-datatable modules (and the modules under them) a package must not
# import. The reading side and awesome_datatable import polars, which the UI
# process never loads; the worker's entry point counts as `workers` here.
FORBIDDEN_IN_UI = ("awesome_datatable_large.reader", "awesome_datatable")
FORBIDDEN_IN_COMPUTE = ("awesome_datatable",)


def _modules() -> list[tuple[str, Path]]:
    """Return the name and file of every module in the subpackages of `ALLOWED` of each package, theirs too."""
    return [
        (".".join(p.relative_to(SRC).with_suffix("").parts).removesuffix(".__init__"), p)
        for package in PACKAGES
        for subpackage in ALLOWED
        for p in sorted((SRC / package / subpackage).rglob("*.py"))
    ]


def _imported_modules(source: str) -> set[str]:
    """Return the absolute names of the modules a source imports, also inside functions.

    ``from a import b`` gives both ``a`` and ``a.b``: ``b`` may be a submodule.
    """
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module)
            found.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
    return found


def _import_violations(module: str, source: str) -> set[str]:
    """Return what the source of a module imports from a package or subpackage it must not.

    Parameters
    ----------
    module : str
        The module's name, ``<package>.<subpackage>...``.
    source : str
        Its source.

    Returns
    -------
    set of str
        The imported ``<package>.<subpackage>`` (or ``<package>``) that break
        `PACKAGES` or `ALLOWED`.
    """
    package, subpackage = module.split(".")[:2]
    found = set()
    for name in _imported_modules(source):
        parts = name.split(".")
        if parts[0] not in PACKAGES:
            continue
        if parts[0] not in PACKAGES[package]:
            found.add(".".join(parts[:2]))
            continue
        if len(parts) == 1:
            continue
        allowed = {subpackage} | ALLOWED[subpackage]
        if parts[0] == package:
            allowed |= EXCEPTIONS.get(module, set())
        if parts[1] not in allowed:
            found.add(".".join(parts[:2]))
    return found


def _forbidden_imports(package: str, source: str) -> set[str]:
    """Return the awesome-datatable modules a source of a subpackage must not import.

    Only the child process (`compute`) reads tables with polars, so only it
    may import the reading side of the large table,
    ``awesome_datatable_large.reader``. No package imports ``awesome_datatable``
    itself: the apps use it only through ``awesome_datatable_large``.
    """
    forbidden = FORBIDDEN_IN_COMPUTE if package == "compute" else FORBIDDEN_IN_UI
    return {
        name
        for name in _imported_modules(source)
        if any(name == f or name.startswith(f"{f}.") for f in forbidden)
    }


@pytest.mark.parametrize(
    ("module", "path"), [pytest.param(m, p, id=m) for m, p in _modules()]
)
def test_package_imports_only_lower_layers(module: str, path: Path) -> None:
    """A module imports only the packages and subpackages its own may import."""
    assert _import_violations(module, path.read_text(encoding="utf-8")) == set()


@pytest.mark.parametrize(
    ("module", "source", "violates"),
    [
        ("ddcommon.desktop.x", "from ddviz.desktop.window import X", True),
        ("ddcommon.shared.x", "import ddviewer.shared.x", True),
        ("ddcommon.shared.x", "import ddviz", True),
        ("ddviz.server.x", "from ddviewer.server import x", True),
        ("ddviewer.server.x", "import ddviz.server.app", True),
        ("ddviz.desktop.x", "from ddcommon.server.auth import TokenAuth", True),
        ("ddcommon.workers.x", "def f():\n    from ddviz.server import app", True),
        ("ddviz.shared.x", "from ddviz.server.app import COOKIE", True),
        ("ddviz.workers.worker", "from ddcommon.compute import x", True),
        ("ddviz.server.x", "from ddcommon.compute.flagexpr import kept_type", True),
        ("ddviewer.server.x", "from ddcommon.compute.temporal import temporal_kind", True),
        ("ddcommon.compute.x", "from ddcommon.workers.runner import WorkerPool", True),
        ("ddcommon.compute.x", "from ddviz.compute.temporal import as_number", True),
        ("ddcommon.compute.x", "from ddcommon.shared.flagexpr import check_expression", False),
        ("ddviz.compute.x", "from ddcommon.compute.flagexpr import typed", False),
        ("ddviewer.compute.x", "from ddcommon.compute.flagexpr import typed", False),
        ("ddviz.server.x", "from ddcommon.workers.runner import WorkerPool", False),
        ("ddviz.compute.x", "from ddcommon.shared.natural import natural_key", False),
        ("ddviz.workers.worker", "from ddviz.compute.tasks import run", False),
        ("ddviz.desktop.x", "from ddcommon.desktop import messages", False),
        ("ddviewer.server.x", "from ddcommon.server.auth import TokenAuth", False),
        ("ddviewer.workers.worker", "from ddviewer.compute.table import answer", False),
        ("ddviewer.workers.worker", "from ddviewer.shared.tasks import TableTask", True),
        ("ddviewer.workers.worker", "from ddviz.compute.tasks import run", True),
    ],
)
def test_import_violations(module: str, source: str, violates: bool) -> None:
    """The check finds an import across the packages or subpackages against the rules, and only those."""
    assert bool(_import_violations(module, source)) is violates


@pytest.mark.parametrize(
    ("module", "path"), [pytest.param(m, p, id=m) for m, p in _modules()]
)
def test_package_imports_only_allowed_awesome_datatable_modules(
    module: str, path: Path
) -> None:
    """Only `compute` imports the reading side of the large table, and no subpackage awesome_datatable."""
    package = module.split(".")[1]
    assert _forbidden_imports(package, path.read_text(encoding="utf-8")) == set()


@pytest.mark.parametrize(
    ("package", "source", "violates"),
    [
        ("server", "import awesome_datatable_large.reader", True),
        ("server", "from awesome_datatable_large.reader import LargeTableReader", True),
        ("server", "from awesome_datatable_large import reader", True),
        ("server", "import awesome_datatable", True),
        ("shared", "from awesome_datatable.state import TableState", True),
        (
            "workers",
            "def f():\n    from awesome_datatable_large import STATIC_DIR, reader",
            True,
        ),
        ("compute", "import awesome_datatable", True),
        (
            "compute",
            "from awesome_datatable_large.reader import LargeTableReader",
            False,
        ),
        ("compute", "from awesome_datatable_large import reader", False),
        ("server", "import awesome_datatable_large", False),
        (
            "server",
            "from awesome_datatable_large import STATIC_DIR, ReadRequest",
            False,
        ),
        ("desktop", "import awesome_datatable_large.messages", False),
        ("server", "from awesome_datatable_large.messages import ReadRequest", False),
    ],
)
def test_forbidden_imports(package: str, source: str, violates: bool) -> None:
    """The check finds every way to import a forbidden module, and only those."""
    assert bool(_forbidden_imports(package, source)) is violates


def test_ui_process_does_not_import_polars() -> None:
    """Every module of the UI process imports without polars, in a fresh interpreter.

    The modules outside `compute` of every package, and the apps' entry
    points. The large table's package is in the list before the UI process
    uses it.
    """
    modules = [m for m, _ in _modules() if m.split(".")[1] != "compute"]
    modules += ["ddviz.__main__", "ddviewer.__main__", "awesome_datatable_large"]
    code = (
        "import importlib, sys\n"
        f"for m in {modules!r}:\n"
        "    importlib.import_module(m)\n"
        "print('polars' in sys.modules)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "False"
