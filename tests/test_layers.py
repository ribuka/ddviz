"""Boundaries between the subpackages of ddviz and the processes."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"

# The package whose subpackages are checked.
PACKAGE = "ddviz"
# The subpackages each subpackage may import, besides itself (`ddviz.server`
# may import `ddviz.workers`, `ddviz.desktop` only `ddviz.desktop`).
ALLOWED = {
    "shared": set(),
    "compute": {"shared"},
    "workers": set(),
    "server": {"shared", "workers"},
    "desktop": set(),
}
# Modules that may import more subpackages: the worker's entry point imports
# the tasks once the worker has started.
EXCEPTIONS = {"ddviz.workers.worker": {"compute"}}
# The awesome-datatable modules (and the modules under them) a package must not
# import. The reading side and awesome_datatable import polars, which the UI
# process never loads; the worker's entry point counts as `workers` here.
FORBIDDEN_IN_UI = ("awesome_datatable_large.reader", "awesome_datatable")
FORBIDDEN_IN_COMPUTE = ("awesome_datatable",)


def _modules() -> list[tuple[str, Path]]:
    """Return the name and file of every module in the subpackages of `ALLOWED`, theirs too."""
    return [
        (".".join(p.relative_to(SRC).with_suffix("").parts).removesuffix(".__init__"), p)
        for subpackage in ALLOWED
        for p in sorted((SRC / PACKAGE / subpackage).rglob("*.py"))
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
    """Return what the source of a module imports from a subpackage it must not.

    Parameters
    ----------
    module : str
        The module's name, ``ddviz.<subpackage>...``.
    source : str
        Its source.

    Returns
    -------
    set of str
        The imported ``ddviz.<subpackage>`` that break `ALLOWED`.
    """
    subpackage = module.split(".")[1]
    allowed = {subpackage} | ALLOWED[subpackage] | EXCEPTIONS.get(module, set())
    found = set()
    for name in _imported_modules(source):
        parts = name.split(".")
        if parts[0] != PACKAGE or len(parts) == 1:
            continue
        if parts[1] not in allowed:
            found.add(".".join(parts[:2]))
    return found


def _forbidden_imports(package: str, source: str) -> set[str]:
    """Return the awesome-datatable modules a source of a subpackage must not import.

    Only the child process (`compute`) reads tables with polars, so only it
    may import the reading side of the large table,
    ``awesome_datatable_large.reader``. No subpackage imports ``awesome_datatable``
    itself: the app uses it only through ``awesome_datatable_large``.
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
    """A module imports only the subpackages its own may import."""
    assert _import_violations(module, path.read_text(encoding="utf-8")) == set()


@pytest.mark.parametrize(
    ("module", "source", "violates"),
    [
        ("ddviz.shared.x", "from ddviz.desktop.window import X", True),
        ("ddviz.shared.x", "import ddviz.server", True),
        ("ddviz.desktop.x", "from ddviz.server.auth import TokenAuth", True),
        ("ddviz.workers.x", "def f():\n    from ddviz.server import app", True),
        ("ddviz.shared.x", "from ddviz.server.app import COOKIE", True),
        ("ddviz.workers.runner", "from ddviz.compute import x", True),
        ("ddviz.server.x", "from ddviz.compute.polarsexpr import kept_type", True),
        ("ddviz.compute.x", "from ddviz.workers.runner import WorkerPool", True),
        ("ddviz.shared.x", "from ddviz.compute.temporal import as_number", True),
        ("ddviz.compute.x", "from ddviz.shared.flagexpr import check_expression", False),
        ("ddviz.compute.x", "from ddviz.compute.polarsexpr import typed", False),
        ("ddviz.server.x", "from ddviz.workers.runner import WorkerPool", False),
        ("ddviz.compute.x", "from ddviz.shared.natural import natural_key", False),
        ("ddviz.workers.worker", "from ddviz.compute.tasks import run", False),
        ("ddviz.desktop.x", "from ddviz.desktop import messages", False),
        ("ddviz.server.x", "from ddviz.server.auth import TokenAuth", False),
        ("ddviz.workers.worker", "from ddviz.shared.flags import SAME_FLAG", True),
    ],
)
def test_import_violations(module: str, source: str, violates: bool) -> None:
    """The check finds an import across the subpackages against the rules, and only those."""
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

    The modules outside `compute`, and the app's entry point. The large
    table's package is in the list before the UI process uses it.
    """
    modules = [m for m, _ in _modules() if m.split(".")[1] != "compute"]
    modules += ["ddviz.__main__", "awesome_datatable_large"]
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
