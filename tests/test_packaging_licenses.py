r"""Tests of the licenses copied next to the exe (``packaging/bundled_licenses.py``).

The smoke test's check that the built folder has them is tested here too
(``packaging/smoke.py``, `check_licenses`).
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import sys
from pathlib import Path
from types import ModuleType

import pytest

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"

# SHA-256 of LICENSE.txt in github.com/jtushman/proxy_tools at commit
# db43f1e35d4f90a65c5a4d56d9e9af88212ec6e6 (LF line breaks, as it is there).
_PROXY_TOOLS_SHA256 = "a428fb8a2e762af3eb0a6edbbb88e9b42ccfee80fd9b423958bcacf9b9abbfe4"


@pytest.fixture
def licenses(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import ``packaging/bundled_licenses.py``, which is not in a package."""
    monkeypatch.syspath_prepend(str(PACKAGING))
    monkeypatch.delitem(sys.modules, "bundled_licenses", raising=False)
    import bundled_licenses

    return bundled_licenses


def _install(site: Path, name: str, version: str, files: dict[str, str]) -> None:
    """Write a distribution into ``site`` as an installer does: its files, ``METADATA`` and ``RECORD``.

    Parameters
    ----------
    site : Path
        The site-packages folder.
    name, version : str
        The distribution's name, as its metadata writes it, and version.
    files : dict of str to str
        The text of each file, by its path in ``site``; those under
        ``<metadata>/`` go into the distribution's ``.dist-info``.
    """
    info = f"{name.replace('-', '_')}-{version}.dist-info"
    written = {
        f"{info}/METADATA": f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n",
        **{path.replace("<metadata>", info): text for path, text in files.items()},
    }
    for path, text in written.items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text, encoding="utf-8")
    record = "".join(f"{path},,\n" for path in [*written, f"{info}/RECORD"])
    (site / info / "RECORD").write_text(record, encoding="utf-8")


@pytest.fixture
def site(tmp_path: Path) -> Path:
    """Make a site-packages folder of five distributions.

    - ``purelib``: a module only, which goes into the PYZ; ``licenses/`` in
      its metadata, with a subfolder.
    - ``Bin_Only``: binaries only, in ``bin_only.libs``; ``LICENSE.txt`` and
      ``AUTHORS`` next to ``METADATA``, and ``README`` that is not taken.
    - ``ddviz`` and ``polars_helpers``: excluded, with no license.
    - ``unused``: not bundled, with no license.
    """
    site = tmp_path / "site-packages"
    _install(
        site,
        "purelib",
        "1.0",
        {
            "purelib/__init__.py": "",
            "<metadata>/licenses/LICENSE": "purelib license",
            "<metadata>/licenses/vendored/COPYING": "vendored license",
        },
    )
    _install(
        site,
        "Bin_Only",
        "2.0",
        {
            "bin_only.libs/core.dll": "MZ",
            "<metadata>/LICENSE.txt": "bin license",
            "<metadata>/AUTHORS": "bin authors",
            "<metadata>/README": "not a license",
        },
    )
    _install(site, "ddviz", "0.3.1", {"ddviz/__init__.py": ""})
    _install(site, "polars_helpers", "0.4.0", {"polars_helpers/__init__.py": ""})
    _install(site, "unused", "1.0", {"unused/__init__.py": ""})
    return site


def _distributions(site: Path) -> list[importlib.metadata.Distribution]:
    """Return the distributions installed in ``site``."""
    return list(importlib.metadata.distributions(path=[str(site)]))


def _bundled(site: Path) -> list[str]:
    """Return the source paths of the bundled files: a module, a binary, and ddviz's and polars-helpers' modules."""
    return [
        str(site / "purelib" / "__init__.py"),
        str(site / "bin_only.libs" / "core.dll"),
        str(site / "ddviz" / "__init__.py"),
        str(site / "polars_helpers" / "__init__.py"),
        str(Path(sys.base_prefix) / "python3.dll"),  # Python's, in no distribution
    ]


def test_a_distribution_is_bundled_by_a_module_or_a_binary(
    licenses: ModuleType, site: Path
) -> None:
    """A module of the PYZ and a binary of ``.libs`` each make their distribution bundled; the excluded ones and an unused one are left out."""
    found = licenses.bundled_distributions(_bundled(site), _distributions(site))
    assert [d.metadata["Name"] for d in found] == ["Bin_Only", "purelib"]


def test_the_licenses_are_copied_by_distribution(
    licenses: ModuleType, site: Path, tmp_path: Path
) -> None:
    """Everything under ``licenses/`` is copied keeping its subfolders; without it, the ``LICENSE*``-like files next to ``METADATA``."""
    target = tmp_path / "dist" / "licenses"
    made = licenses.copy_licenses(_bundled(site), _distributions(site), target, tmp_path / "none")
    assert made == ["bin-only-2.0", "purelib-1.0"]
    files = {p.relative_to(target).as_posix(): p.read_text(encoding="utf-8") for p in target.rglob("*") if p.is_file()}
    assert files == {
        "bin-only-2.0/AUTHORS": "bin authors",
        "bin-only-2.0/LICENSE.txt": "bin license",
        "purelib-1.0/LICENSE": "purelib license",
        "purelib-1.0/vendored/COPYING": "vendored license",
    }


def test_a_bundled_distribution_without_a_license_fails_naming_it(
    licenses: ModuleType, site: Path, tmp_path: Path
) -> None:
    """Bundled distributions with no license document fail the copy, named; the excluded ones are not named, and nothing is copied."""
    _install(site, "No.License", "1.0", {"no_license/__init__.py": ""})
    _install(site, "bare", "1.0", {"bare/__init__.py": "", "<metadata>/README": ""})
    paths = [*_bundled(site), str(site / "no_license" / "__init__.py"), str(site / "bare" / "__init__.py")]
    target = tmp_path / "dist" / "licenses"
    with pytest.raises(licenses.MissingLicensesError) as caught:
        licenses.copy_licenses(paths, _distributions(site), target, tmp_path / "none")
    assert caught.value.names == ["bare", "no-license"]
    assert "bare, no-license" in str(caught.value)
    assert not target.exists()


def test_a_distribution_without_a_license_takes_the_hand_written_one(
    licenses: ModuleType, site: Path, tmp_path: Path
) -> None:
    """A bundled distribution with no license document in its metadata takes the files of its folder in ``extra-licenses``."""
    _install(site, "No_License", "1.0", {"no_license/__init__.py": ""})
    extra = tmp_path / "extra"
    (extra / "no-license").mkdir(parents=True)
    (extra / "no-license" / "LICENSE.txt").write_text("hand-written", encoding="utf-8")
    target = tmp_path / "dist" / "licenses"
    paths = [*_bundled(site), str(site / "no_license" / "__init__.py")]
    made = licenses.copy_licenses(paths, _distributions(site), target, extra)
    assert made == ["bin-only-2.0", "no-license-1.0", "purelib-1.0"]
    assert (target / "no-license-1.0" / "LICENSE.txt").read_text(encoding="utf-8") == "hand-written"


def test_pythons_license_is_copied(licenses: ModuleType, tmp_path: Path) -> None:
    r"""Python's ``LICENSE.txt`` goes to ``python-<version>\LICENSE.txt``."""
    base = tmp_path / "python"
    base.mkdir()
    (base / "LICENSE.txt").write_bytes(b"PSF\r\n")
    copy = licenses.copy_python_license(base, "3.13.13", tmp_path / "licenses")
    assert copy == tmp_path / "licenses" / "python-3.13.13" / "LICENSE.txt"
    assert copy.read_bytes() == b"PSF\r\n"


def test_proxy_tools_license_is_the_upstream_one() -> None:
    """The hand-written license of proxy_tools, whose distribution has none, is byte for byte the upstream repository's."""
    data = (PACKAGING / "extra-licenses" / "proxy-tools" / "LICENSE.txt").read_bytes()
    assert hashlib.sha256(data).hexdigest() == _PROXY_TOOLS_SHA256


# --- the smoke test's check of the built folder


@pytest.fixture
def smoke(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import ``packaging/smoke.py``, which is not in a package."""
    monkeypatch.syspath_prepend(str(PACKAGING))
    monkeypatch.delitem(sys.modules, "smoke", raising=False)
    import smoke

    return smoke


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    """Make a built folder with pyarrow's notice and Python's license."""
    folder = tmp_path / "ddviz"
    for path in ("pyarrow-26.0.0/NOTICE.txt", "python-3.13.13/LICENSE.txt"):
        (folder / "licenses" / path).parent.mkdir(parents=True)
        (folder / "licenses" / path).write_bytes(b"license\n")
    return folder


def test_the_license_check_passes_with_both(smoke: ModuleType, dist: Path) -> None:
    """A folder with pyarrow's notice and Python's license passes."""
    smoke.check_licenses(dist)


@pytest.mark.parametrize("path", ["pyarrow-26.0.0/NOTICE.txt", "python-3.13.13/LICENSE.txt"])
def test_the_license_check_fails_without_one(smoke: ModuleType, dist: Path, path: str) -> None:
    """A missing or empty notice or license fails the check, naming it."""
    name = path.split("/")[1]
    (dist / "licenses" / path).unlink()
    with pytest.raises(RuntimeError, match=name):
        smoke.check_licenses(dist)
    (dist / "licenses" / path).write_bytes(b"")
    with pytest.raises(RuntimeError, match=name):
        smoke.check_licenses(dist)
