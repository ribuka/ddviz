"""The third-party distributions that the exe leaves out, and their top-level modules.

``ddviz.spec`` passes `EXCLUDES` to its Analysis, and ``smoke.py``
checks with `EXCLUDED` that no distribution of it is in the built folder: one
list for both, so that the check cannot miss a name the build leaves out.
The exe uses none of these distributions: PyInstaller follows every import of the
bundled libraries, their test modules and their optional imports too, and the
build would bundle them, and copy their licenses, without these excludes.
Issue #525 found where each comes from in the import graph.
"""

from __future__ import annotations

#: The distributions by normalized name (PEP 503), and all of their top-level
#: modules: one module left in would still bundle the distribution's files and
#: copy its license.
EXCLUDED = {
    # pyarrow's tests (pyarrow.conftest) and anyio's pytest plugin, which
    # imports _pytest.outcomes inside the plugin's test runner.
    "pytest": ("_pytest", "py", "pytest"),
    # pytest's alone.
    "colorama": ("colorama",),
    "iniconfig": ("iniconfig",),
    "pluggy": ("pluggy",),
    "pygments": ("pygments",),
    # pytest's and setuptools' alone.
    "packaging": ("packaging",),
    # cffi's compiler of extension modules (_shimmed_dist_utils, imported
    # inside the functions that compile; clr_loader only loads a DLL) and
    # pydantic's mypy plugin.
    "setuptools": ("_distutils_hack", "setuptools"),
    # pyarrow.util's download of the time zone data, which falls back to
    # urllib when requests is missing and which neither exe calls.
    "requests": ("requests",),
    # requests' alone.
    "certifi": ("certifi",),
    "urllib3": ("urllib3",),
    # requests' and numpy's Fortran wrapper generator (numpy.f2py).
    "charset-normalizer": ("charset_normalizer",),
    # requests' and anyio's, which imports it inside a function only for a
    # host name that is not ASCII; the exe resolves no host names with anyio.
    "idna": ("idna",),
}
#: The top-level modules to leave out, the Analysis's excludes.
EXCLUDES = sorted(module for modules in EXCLUDED.values() for module in modules)
