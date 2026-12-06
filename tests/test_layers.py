"""Boundaries between the packages of ddviz and between its processes."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
PACKAGE = SRC / "ddviz"

# The ddviz packages each package may import, besides itself.
ALLOWED = {
    "shared": set(),
    "compute": {"shared"},
    "workers": set(),
    "server": {"shared", "workers"},
    "desktop": set(),
}
# Modules that may import more than their package: the worker's entry point
# imports the tasks once the worker has started.
EXCEPTIONS = {"ddviz.workers.worker": {"compute"}}
# The awesome-datatable modules (and the modules under them) a package must not
# import. The reading side and awesome_datatable import polars, which the UI
# process never loads; the worker's entry point counts as `workers` here.
FORBIDDEN_IN_UI = ("awesome_datatable_large.reader", "awesome_datatable")
FORBIDDEN_IN_COMPUTE = ("awesome_datatable",)


def _modules() -> list[tuple[str, Path]]:
    """Return the name and file of every module in the packages of `ALLOWED`, subpackages too."""
    return [
        (
            ".".join(
                ("ddviz", *p.relative_to(PACKAGE).with_suffix("").parts)
            ).removesuffix(".__init__"),
            p,
        )
        for package in ALLOWED
        for p in sorted((PACKAGE / package).rglob("*.py"))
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


def _imported_packages(path: Path) -> set[str]:
    """Return the ddviz packages a module imports, also inside functions."""
    return {
        parts[1]
        for name in _imported_modules(path.read_text(encoding="utf-8"))
        if (parts := name.split("."))[0] == "ddviz" and len(parts) > 1
    }


def _forbidden_imports(package: str, source: str) -> set[str]:
    """Return the awesome-datatable modules a source of a ddviz package must not import.

    Only the child process (`compute`) reads tables with polars, so only it
    may import the reading side of the large table,
    ``awesome_datatable_large.reader``. No package imports ``awesome_datatable``
    itself: ddviz uses it only through ``awesome_datatable_large``.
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
    """A module imports only its own package and the ones below it."""
    package = module.split(".")[1]
    allowed = {package} | ALLOWED[package] | EXCEPTIONS.get(module, set())
    assert _imported_packages(path) <= allowed


@pytest.mark.parametrize(
    ("module", "path"), [pytest.param(m, p, id=m) for m, p in _modules()]
)
def test_package_imports_only_allowed_awesome_datatable_modules(
    module: str, path: Path
) -> None:
    """Only `compute` imports the reading side of the large table, and no package awesome_datatable."""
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

    The large table's package is in the list before the UI process uses it.
    """
    modules = [m for m, _ in _modules() if not m.startswith("ddviz.compute")]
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
