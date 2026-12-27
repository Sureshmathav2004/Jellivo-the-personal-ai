"""Makes what other apps play softer while you talk to Jellivo, and as loud as before afterwards.

It only turns down what sounds at that moment, each app for itself, so Jellivo's own voice stays as it is. How loud they were is also kept in a
file: Windows remembers an app's volume, so if Jellivo were ended in the meantime, that app would stay soft.
"""

from __future__ import annotations

import ctypes
import functools
import json
import os
import sys
from ctypes import POINTER, c_float, c_int, c_uint, c_void_p, c_wchar_p
from pathlib import Path

from .sound import output_device

SOFTER = 0.18  # of what it was
ACTIVE = 1


@functools.cache
def _interfaces():
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    method = lambda name, *given: COMMETHOD([], HRESULT, name, *given)
    any_, number, out = (["in"], c_void_p), (["in"], c_int), lambda kind: (["out"], POINTER(kind))

    class Volume(IUnknown):
        _iid_ = GUID("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")
        _methods_ = [method("SetMasterVolume", (["in"], c_float), any_), method("GetMasterVolume", out(c_float)), method("SetMute", number, any_), method("GetMute", out(c_int))]

    class Session(IUnknown):
        _iid_ = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
        _methods_ = [method("GetState", out(c_int)), method("GetDisplayName", out(c_void_p)), method("SetDisplayName", any_, any_), method("GetIconPath", out(c_void_p)),
                     method("SetIconPath", any_, any_), method("GetGroupingParam", any_), method("SetGroupingParam", any_, any_),
                     method("RegisterAudioSessionNotification", any_), method("UnregisterAudioSessionNotification", any_),
                     method("GetSessionIdentifier", out(c_void_p)), method("GetSessionInstanceIdentifier", out(c_void_p)), method("GetProcessId", out(c_uint)),
                     method("IsSystemSoundsSession"), method("SetDuckingPreference", number)]

    class Sessions(IUnknown):
        _iid_ = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}")
        _methods_ = [method("GetCount", out(c_int)), method("GetSession", number, out(POINTER(IUnknown)))]

    class Manager(IUnknown):
        _iid_ = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
        _methods_ = [method("GetAudioSessionControl", any_, any_, out(c_void_p)), method("GetSimpleAudioVolume", any_, any_, out(c_void_p)), method("GetSessionEnumerator", out(POINTER(Sessions)))]

    return Manager, Session, Volume


def _parents() -> dict[int, int]:
    """Which program has started which."""
    class Entry(ctypes.Structure):
        _fields_ = [("size", c_uint), ("usage", c_uint), ("pid", c_uint), ("heap", c_void_p), ("module", c_uint), ("threads", c_uint), ("parent", c_uint),
                    ("priority", c_int), ("flags", c_uint), ("name", ctypes.c_wchar * 260)]

    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateToolhelp32Snapshot.restype = c_void_p
    all_, entry, found = c_void_p(kernel.CreateToolhelp32Snapshot(2, 0)), Entry(ctypes.sizeof(Entry)), {}
    going = kernel.Process32FirstW(all_, ctypes.byref(entry))
    while going:
        found[entry.pid] = entry.parent
        going = kernel.Process32NextW(all_, ctypes.byref(entry))
    kernel.CloseHandle(all_)
    return found


def _mine(pid: int, parents: dict[int, int]) -> bool:
    for _ in range(8):
        if pid == os.getpid():
            return True
        pid = parents.get(pid, 0)
    return False


def _apps() -> list[tuple[str, bool, object]]:
    """Every app that has something to play: its name for Windows, does it sound just now, and its volume control."""
    import comtypes

    Manager, Session, Volume = _interfaces()
    comtypes.CoInitializeEx(sys.coinit_flags)
    sessions = output_device().Activate(Manager._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(Manager).GetSessionEnumerator()
    parents, found = _parents(), []
    for i in range(sessions.GetCount()):
        one = sessions.GetSession(i)
        session = one.QueryInterface(Session)
        if (pid := session.GetProcessId()) and not _mine(pid, parents):
            text = session.GetSessionIdentifier()
            name = ctypes.cast(text, c_wchar_p).value or ""
            ctypes.windll.ole32.CoTaskMemFree(c_void_p(text))
            found.append((name, session.GetState() == ACTIVE, one.QueryInterface(Volume)))
    return found


class Softer:
    """Everything here takes a moment, so it runs in one thread of its own, see server.py."""

    def __init__(self, path: Path, apps=_apps):
        self.path, self.apps = path, apps
        self.before: dict[str, float] = {}  # how loud each was
        try:
            self.before = {str(name): float(loud) for name, loud in json.loads(path.read_text("utf-8")).items()}
        except (OSError, ValueError, AttributeError):
            pass

    def down(self) -> int:
        """How many apps are softer now."""
        now = [(name, volume, loud) for name, sounds, volume in self.apps() if sounds and name and name not in self.before and (loud := volume.GetMasterVolume()) > 0.02]
        if now:
            self.before |= {name: loud for name, _, loud in now}
            self._keep()  # first, in case that was the last thing that Jellivo could do
            for _, volume, loud in now:
                volume.SetMasterVolume(loud * SOFTER, None)
        return len(now)

    def up(self) -> None:
        if not self.before:
            return
        there = set()
        for name, _, volume in self.apps():
            there.add(name)
            if name in self.before and volume.GetMasterVolume() < self.before[name] * (SOFTER + 0.05):  # else you have changed it yourself meanwhile
                volume.SetMasterVolume(self.before[name], None)
        self.before = {name: loud for name, loud in self.before.items() if name not in there}  # one that has been closed is put right when it is back
        self._keep()

    def _keep(self) -> None:
        if self.before:
            self.path.write_text(json.dumps(self.before), "utf-8")
        else:
            self.path.unlink(missing_ok=True)
