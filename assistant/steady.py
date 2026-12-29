"""Against the kind of crash that ends the assistant without a word.

Windows' newer services, such as its voices, notifications and text recognition, are remembered by the package that speaks to them. When the last thread that uses
COM says goodbye, Windows throws them away, and the next use reaches into freed memory: https://devblogs.microsoft.com/oldnewthing/20211105-00/?p=105878
Holding on to COM for as long as the assistant runs prevents that. Should it crash all the same, the log says where."""

from __future__ import annotations

import ctypes
import faulthandler
import sys

_held: list = []


def hold() -> None:
    """Once, before anything else uses COM."""
    if sys.platform != "win32" or _held:
        return
    cookie = ctypes.c_void_p()
    if state := ctypes.windll.ole32.CoIncrementMTAUsage(ctypes.byref(cookie)):
        print(f"COM can't be held: {state & 0xFFFFFFFF:#x}")
    _held.append(cookie)


def tell_crashes() -> None:
    try:
        faulthandler.enable(sys.stderr, all_threads=False)
    except (AttributeError, OSError, ValueError):  # what it writes to is no file
        pass
