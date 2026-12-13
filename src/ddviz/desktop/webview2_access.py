r"""Find the WebView2 runtime: read access to a fixed version, or the installed one.

An administrator may place a fixed-version runtime in ``webview2`` next to the
exe (the app does not bundle one); without it, the exe uses the runtime
installed on the PC (Evergreen), found in the registry.

On Windows 10 and its servers (Server 2016 among them), the fixed-version
runtime 120 and later runs its renderers in an AppContainer, so the runtime
folder must be readable by ALL APPLICATION PACKAGES (``S-1-15-2-1``) and ALL
RESTRICTED APPLICATION PACKAGES (``S-1-15-2-2``); Windows 11 does not need it.
Before the window opens, the app reads the folder's ACL only (fast), grants
the access with ``icacls`` when it is missing (works when the user owns the
folder), and otherwise tells the administrator the command to run.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from pathlib import Path

# Windows 11 starts at this build; earlier ones are of the Windows 10 line.
_WINDOWS_11_BUILD = 22000

SIDS = ("S-1-15-2-2", "S-1-15-2-1")

_SE_FILE_OBJECT = 1
_DACL_SECURITY_INFORMATION = 0x4
_ACL_SIZE_INFORMATION = 2
_ACCESS_ALLOWED_ACE_TYPE = 0
_OBJECT_INHERIT_ACE = 0x1
_CONTAINER_INHERIT_ACE = 0x2
_INHERIT_ONLY_ACE = 0x8
# FILE_GENERIC_READ | FILE_GENERIC_EXECUTE, the (RX) of icacls.
_READ_EXECUTE = 0x1200A9
_GENERIC_ALL = 0x10000000
_GENERIC_EXECUTE = 0x20000000
_GENERIC_READ = 0x80000000
_FILE_GENERIC_READ = 0x120089
_FILE_GENERIC_EXECUTE = 0x1200A0


@dataclass(frozen=True)
class Ace:
    """An access-allowed entry of a DACL, as far as the check needs it.

    Attributes
    ----------
    sid : str
        The trustee, e.g. ``"S-1-15-2-1"``.
    mask : int
        The access mask; generic rights are not mapped yet.
    flags : int
        The ACE flags (inheritance).
    """

    sid: str
    mask: int
    flags: int


def needs_access(build: int) -> bool:
    """Tell whether the Windows build is of the Windows 10 line, which needs the access.

    Parameters
    ----------
    build : int
        The build number of Windows (``sys.getwindowsversion().build``).

    Returns
    -------
    bool
        True below Windows 11 (Server 2016 is 14393).
    """
    return build < _WINDOWS_11_BUILD


def _file_rights(mask: int) -> int:
    """Map the generic rights of an access mask to the file rights they stand for."""
    if mask & _GENERIC_ALL:
        mask |= _READ_EXECUTE
    if mask & _GENERIC_READ:
        mask |= _FILE_GENERIC_READ
    if mask & _GENERIC_EXECUTE:
        mask |= _FILE_GENERIC_EXECUTE
    return mask


def granted(aces: list[Ace], sid: str) -> bool:
    """Tell whether the entries give the SID read access to the folder and all inside it.

    The folder itself needs an entry that applies to it, and its files and
    subfolders need one that both kinds inherit; one ``(OI)(CI)(RX)`` entry,
    explicit or inherited, does both.

    Parameters
    ----------
    aces : list of Ace
        The access-allowed entries of the folder's DACL.
    sid : str
        The trustee.

    Returns
    -------
    bool
        Whether the SID can read and execute everything in the folder.
    """
    on_folder = on_children = False
    for ace in aces:
        if ace.sid != sid or _file_rights(ace.mask) & _READ_EXECUTE != _READ_EXECUTE:
            continue
        if not ace.flags & _INHERIT_ONLY_ACE:
            on_folder = True
        both = _OBJECT_INHERIT_ACE | _CONTAINER_INHERIT_ACE
        if ace.flags & both == both:
            on_children = True
    return on_folder and on_children


def missing_sids(aces: list[Ace]) -> list[str]:
    """Return the SIDs that lack read access, in the order of `SIDS`.

    Parameters
    ----------
    aces : list of Ace
        The access-allowed entries of the folder's DACL.

    Returns
    -------
    list of str
        Empty when the folder is ready.
    """
    return [sid for sid in SIDS if not granted(aces, sid)]


class _AclSizeInformation(ctypes.Structure):
    _fields_ = [
        ("AceCount", ctypes.c_uint32),
        ("AclBytesInUse", ctypes.c_uint32),
        ("AclBytesFree", ctypes.c_uint32),
    ]


class _AceHeader(ctypes.Structure):
    _fields_ = [
        ("AceType", ctypes.c_ubyte),
        ("AceFlags", ctypes.c_ubyte),
        ("AceSize", ctypes.c_uint16),
    ]


class _AccessAllowedAce(ctypes.Structure):
    _fields_ = [
        ("Header", _AceHeader),
        ("Mask", ctypes.c_uint32),
        ("SidStart", ctypes.c_uint32),
    ]


def read_aces(folder: Path) -> list[Ace]:
    """Read the access-allowed entries of a folder's DACL; files inside are not read.

    Parameters
    ----------
    folder : pathlib.Path
        The folder.

    Returns
    -------
    list of Ace
        The entries, explicit and inherited.

    Raises
    ------
    OSError
        When the DACL cannot be read.
    """
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    advapi32.GetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_int,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetAclInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_int,
    ]
    advapi32.GetAce.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]

    dacl = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
    error = advapi32.GetNamedSecurityInfoW(
        str(folder),
        _SE_FILE_OBJECT,
        _DACL_SECURITY_INFORMATION,
        None,
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(descriptor),
    )
    if error:
        raise ctypes.WinError(error)
    try:
        if not dacl.value:  # a null DACL lets everyone in
            inherit = _OBJECT_INHERIT_ACE | _CONTAINER_INHERIT_ACE
            return [Ace(sid, _GENERIC_ALL, inherit) for sid in SIDS]
        size = _AclSizeInformation()
        if not advapi32.GetAclInformation(
            dacl, ctypes.byref(size), ctypes.sizeof(size), _ACL_SIZE_INFORMATION
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        aces = []
        for index in range(size.AceCount):
            pointer = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, index, ctypes.byref(pointer)):
                raise ctypes.WinError(ctypes.get_last_error())
            ace = ctypes.cast(pointer, ctypes.POINTER(_AccessAllowedAce)).contents
            if ace.Header.AceType != _ACCESS_ALLOWED_ACE_TYPE:
                continue
            text = ctypes.c_void_p()
            # `GetAce` succeeded, so the pointer is set.
            assert pointer.value is not None
            sid = pointer.value + _AccessAllowedAce.SidStart.offset
            if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                sid_text = ctypes.wstring_at(text.value)
                aces.append(Ace(sid_text, ace.Mask, ace.Header.AceFlags))
            finally:
                kernel32.LocalFree(text)
        return aces
    finally:
        kernel32.LocalFree(descriptor)


def grant_command(folder: Path) -> list[str]:
    """Return the ``icacls`` command that grants the access, as Microsoft documents it.

    Parameters
    ----------
    folder : pathlib.Path
        The runtime folder.

    Returns
    -------
    list of str
        The arguments.
    """
    return ["icacls", str(folder), "/grant", *(f"*{sid}:(OI)(CI)(RX)" for sid in SIDS)]


def command_line(folder: Path) -> str:
    """Return the command for an administrator, quoted for both cmd and PowerShell.

    Parameters
    ----------
    folder : pathlib.Path
        The runtime folder.

    Returns
    -------
    str
        One line to paste.
    """
    grants = " ".join(f'"*{sid}:(OI)(CI)(RX)"' for sid in SIDS)
    return f'icacls "{folder}" /grant {grants}'


def denied_message(folder: Path, app: str) -> str:
    """Return the message shown when the access is missing and cannot be granted.

    Parameters
    ----------
    folder : pathlib.Path
        The runtime folder.
    app : str
        The app's name, which tells who could not grant the access.

    Returns
    -------
    str
        The text of the message box.
    """
    return (
        "The WebView2 runtime folder lacks the read permission needed to show the screen.\n"
        f"{app} could not grant it because it has no right to change this folder's permissions.\n\n"
        "An administrator should run this once in a Command Prompt or PowerShell "
        "opened as administrator:\n\n"
        f"{command_line(folder)}\n\n"
        "(Press Ctrl+C to copy this message.)"
    )


def ensure_access(folder: Path, build: int) -> bool:
    """Make sure app packages can read the runtime folder; grant the access if missing.

    Parameters
    ----------
    folder : pathlib.Path
        The fixed-version runtime next to the exe.
    build : int
        The build number of Windows.

    Returns
    -------
    bool
        True when the folder is ready (or the OS does not need the access);
        False when the access is missing and could not be granted.
    """
    if not needs_access(build) or not _missing(folder):
        return True
    subprocess.run(
        grant_command(folder),
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    return not _missing(folder)


def _missing(folder: Path) -> list[str]:
    """Return the SIDs that lack access; all of them when the DACL cannot be read."""
    try:
        return missing_sids(read_aces(folder))
    except OSError:
        return list(SIDS)


def windows_build() -> int:
    """Return the build number of the running Windows.

    Returns
    -------
    int
        E.g. 14393 on Server 2016.
    """
    return sys.getwindowsversion().build


# The stable channel's client of EdgeUpdate, as pywebview 6.2.1 looks it up
# (`webview.platforms.winforms._is_chromium`): per machine, then per user.
_RUNTIME_CLIENT = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_RUNTIME_KEYS = (
    ("HKEY_LOCAL_MACHINE", rf"SOFTWARE\WOW6432Node\{_RUNTIME_CLIENT}"),
    ("HKEY_CURRENT_USER", rf"SOFTWARE\{_RUNTIME_CLIENT}"),
)


def _read_pv(root: str, key: str) -> str | None:
    """Return the ``pv`` value of a registry key; None when the key or value is missing."""
    import winreg

    try:
        with winreg.OpenKey(getattr(winreg, root), key) as handle:
            value, _ = winreg.QueryValueEx(handle, "pv")
    except OSError:
        return None
    return str(value)


def installed_runtime_version() -> str | None:
    """Return the version of the WebView2 Runtime installed on the PC (Evergreen).

    Reads the registry as pywebview does, without importing pywebview's
    private function (which loads pythonnet).

    Returns
    -------
    str or None
        E.g. ``"156.0.4314.58"``; None when no runtime is installed. An
        empty version or ``0.0.0.0`` (left by an uninstall) is skipped, as
        pywebview skips it.
    """
    for root, key in _RUNTIME_KEYS:
        version = _read_pv(root, key)
        if version not in (None, "", "0.0.0.0"):
            return version
    return None


def no_runtime_message(app: str) -> str:
    """Return the message shown when the exe finds no WebView2 runtime.

    Parameters
    ----------
    app : str
        The app's name: its exe, ``<app>.exe``, is where the fixed version goes.

    Returns
    -------
    str
        The text of the message box, with both ways to get a runtime.
    """
    return (
        "The WebView2 runtime was not found.\n\n"
        "Do one of the following, then start the app again.\n"
        "- Install the Microsoft Edge WebView2 Runtime (Evergreen).\n"
        "- Download the WebView2 Fixed Version runtime from Microsoft, extract it, "
        f"and put the folder, named \"webview2\", in the same folder as {app}.exe.\n\n"
        "https://developer.microsoft.com/microsoft-edge/webview2/"
    )


def fixed_runtime() -> Path | None:
    """Return where an administrator may place a WebView2 fixed-version runtime.

    Returns
    -------
    pathlib.Path or None
        The ``webview2`` folder next to the exe, which may not exist; None in
        development, where the installed (Evergreen) runtime is used.
    """
    if not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable).parent / "webview2"


def choose_runtime(
    app: str, warn: Callable[[str], None], settings: MutableMapping[str, object]
) -> str | None:
    """Pick the WebView2 runtime: the fixed version next to the exe, else the installed one.

    Parameters
    ----------
    app : str
        The app's name, which the messages name.
    warn : callable
        Shows a message box (`ddviz.desktop.messages.show_warning` with
        the app's title).
    settings : MutableMapping
        pywebview's settings (``webview.settings``): the fixed version is
        set as ``WEBVIEW2_RUNTIME_PATH``. This module does not import
        pywebview.

    Returns
    -------
    str or None
        The runtime picked, for the run log (which opens only later), e.g.
        ``"the installed WebView2 Runtime 156.0.4314.58"``. None when neither
        is there, or the fixed version lacks the access that the Windows 10
        line needs and the user cannot grant it; the user has been told why.
        In development pywebview finds the installed runtime by itself.
    """
    runtime = fixed_runtime()
    if runtime is None:
        return "the WebView2 Runtime that pywebview finds"
    if runtime.is_dir():
        if not ensure_access(runtime, windows_build()):
            warn(denied_message(runtime, app))
            return None
        settings["WEBVIEW2_RUNTIME_PATH"] = str(runtime)
        return f"the WebView2 Runtime in {runtime}"
    version = installed_runtime_version()
    if version is None:
        warn(no_runtime_message(app))
        return None
    return f"the installed WebView2 Runtime {version}"
