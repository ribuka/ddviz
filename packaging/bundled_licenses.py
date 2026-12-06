r"""Copy the licenses of the third-party packages bundled into the exe: ``dist\ddviz\licenses``.

``ddviz.spec`` writes the source paths of every file the build bundled
(modules, the PYZ's too, binaries and data: PyInstaller's Analysis) to
`BUNDLED_FILES`. ``build.py`` then calls `copy_licenses`: a distribution is
bundled when one of those files is in its ``RECORD``. For each, the license
documents of its metadata (everything under ``.dist-info/licenses``, or else
the ``LICENSE*``, ``LICENCE*``, ``COPYING*``, ``NOTICE*`` and ``AUTHORS*``
files next to ``METADATA``) are copied to ``licenses\<name>-<version>``, and
Python's own ``LICENSE.txt`` to ``licenses\python-<version>``. A distribution
whose metadata has none takes the files of ``extra-licenses\<name>`` in the
repository, written by hand; with neither, nothing is copied and the build
fails, naming the distributions.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Iterable
from importlib.metadata import Distribution, PackagePath
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
#: The source paths of the bundled files, a JSON list that ddviz.spec writes
#: at this fixed path. Outside build/ddviz, which PyInstaller's --clean removes.
BUNDLED_FILES = ROOT / "build" / "bundled-files.json"
#: The license documents of the distributions whose metadata has none, one
#: folder per distribution, named by its normalized name.
EXTRA_LICENSES = Path(__file__).resolve().parent / "extra-licenses"
#: The distributions that need no license here, by normalized name: ddviz,
#: polars-helpers and awesome-datatable, by the same author.
EXCLUDED = frozenset({"ddviz", "polars-helpers", "awesome-datatable"})
#: The names (lower case) of the license documents next to ``METADATA``,
#: taken when the metadata has no ``licenses`` folder.
LICENSE_PREFIXES = ("license", "licence", "copying", "notice", "authors")


class MissingLicensesError(RuntimeError):
    """Bundled distributions with no license document to copy."""

    def __init__(self, names: list[str]) -> None:
        """Name the distributions.

        Parameters
        ----------
        names : list of str
            The normalized names of the distributions.
        """
        super().__init__(
            "no license document in the metadata of the bundled distributions "
            f"{', '.join(names)}; add them under packaging/extra-licenses/<name>"
        )
        self.names = names


def normalized_name(name: str) -> str:
    """Return a distribution's name normalized as PyPI does (PEP 503).

    Parameters
    ----------
    name : str
        The name, as its metadata writes it.

    Returns
    -------
    str
        The name in lower case, with each run of ``-``, ``_`` and ``.`` as ``-``.
    """
    return re.sub(r"[-_.]+", "-", name).lower()


def _key(path: str | os.PathLike[str]) -> str:
    """Return the form of a path in which two spellings of one file are equal."""
    return os.path.normcase(os.path.abspath(path))


def bundled_distributions(
    paths: Iterable[str], distributions: Iterable[Distribution]
) -> list[Distribution]:
    """Return the distributions that own a bundled file, but the excluded ones.

    Parameters
    ----------
    paths : iterable of str
        The source paths of the bundled files.
    distributions : iterable of Distribution
        The installed distributions.

    Returns
    -------
    list of Distribution
        One per normalized name, sorted by it.
    """
    owners = {}
    for dist in distributions:
        for file in dist.files or ():
            owners[_key(dist.locate_file(file))] = dist
    found = {}
    for path in paths:
        dist = owners.get(_key(path))
        if dist is not None:
            found[normalized_name(dist.metadata["Name"])] = dist
    return [found[name] for name in sorted(found) if name not in EXCLUDED]


def license_files(dist: Distribution) -> list[PackagePath]:
    """Return the license documents in a distribution's metadata.

    Parameters
    ----------
    dist : Distribution
        The distribution.

    Returns
    -------
    list of PackagePath
        Its ``RECORD``'s files under ``.dist-info/licenses``, or else its
        ``LICENSE*``-like files next to ``METADATA``; sorted.
    """
    meta = [f for f in dist.files or () if f.parts[0].endswith(".dist-info")]
    under = [f for f in meta if len(f.parts) > 2 and f.parts[1] == "licenses"]
    if under:
        return sorted(under)
    return sorted(
        f for f in meta if len(f.parts) == 2 and f.name.lower().startswith(LICENSE_PREFIXES)
    )


def _sources(dist: Distribution, extra: Path) -> dict[Path, Path]:
    r"""Return the license documents of a distribution, by their path in its folder.

    Parameters
    ----------
    dist : Distribution
        The distribution.
    extra : Path
        The folder of the hand-written license documents, one folder per
        normalized name.

    Returns
    -------
    dict of Path to Path
        The path under ``licenses\<name>-<version>`` of each document, and the
        file to copy there; empty when there are none.
    """
    files = license_files(dist)
    if files:
        return {
            Path(*f.parts[2 if f.parts[1] == "licenses" else 1 :]): Path(dist.locate_file(f))
            for f in files
        }
    folder = extra / normalized_name(dist.metadata["Name"])
    return {p.relative_to(folder): p for p in sorted(folder.rglob("*")) if p.is_file()}


def copy_licenses(
    paths: Iterable[str],
    distributions: Iterable[Distribution],
    target: Path,
    extra: Path = EXTRA_LICENSES,
) -> list[str]:
    r"""Copy the license documents of the bundled distributions to ``target``.

    Parameters
    ----------
    paths : iterable of str
        The source paths of the bundled files.
    distributions : iterable of Distribution
        The installed distributions.
    target : Path
        The folder to copy into, ``dist\ddviz\licenses``.
    extra : Path
        The folder of the hand-written license documents, for the
        distributions whose metadata has none.

    Returns
    -------
    list of str
        The folders made under ``target``, ``<name>-<version>``.

    Raises
    ------
    MissingLicensesError
        If a bundled distribution has no license document; nothing is copied.
    """
    bundled = bundled_distributions(paths, distributions)
    names = [normalized_name(d.metadata["Name"]) for d in bundled]
    found = [_sources(d, extra) for d in bundled]
    missing = [name for name, files in zip(names, found, strict=True) if not files]
    if missing:
        raise MissingLicensesError(missing)
    sources = {
        f"{name}-{d.version}": files for name, d, files in zip(names, bundled, found, strict=True)
    }
    for folder, files in sources.items():
        for name, source in files.items():
            copy = target / folder / name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, copy)
    return list(sources)


def copy_python_license(base_prefix: Path, version: str, target: Path) -> Path:
    r"""Copy Python's ``LICENSE.txt`` to ``target\python-<version>``.

    Parameters
    ----------
    base_prefix : Path
        The folder of the Python installation, ``sys.base_prefix``.
    version : str
        Python's version, ``3.13.13``.
    target : Path
        The folder to copy into, ``dist\ddviz\licenses``.

    Returns
    -------
    Path
        The copy.
    """
    copy = target / f"python-{version}" / "LICENSE.txt"
    copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(base_prefix / "LICENSE.txt", copy)
    return copy


def read_bundled_files(path: Path = BUNDLED_FILES) -> list[str]:
    """Read the source paths of the bundled files that ddviz.spec wrote.

    Parameters
    ----------
    path : Path
        The JSON list.

    Returns
    -------
    list of str
        The paths.
    """
    return json.loads(path.read_text(encoding="utf-8"))
