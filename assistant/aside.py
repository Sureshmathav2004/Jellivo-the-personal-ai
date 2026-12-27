"""Jellivo's window without the window: it listens and talks while you see only the creature on your desktop.

Chrome turns your voice into words, so a page has to be open for that. This one is started hidden, and Windows shows nothing of
it. It is the same page with the same settings, so if you open Jellivo's window meanwhile, everything that was said is in it. When you
have stopped talking, it goes away and gives its memory back.
"""

from __future__ import annotations

import asyncio
import ctypes
import functools
import subprocess
import sys
import threading
import time
from typing import Callable

START_SECONDS, STAY_SECONDS = 20, 20  # STAY: after you stopped it, in case you go on


class Aside:
    def __init__(self, note: Callable[..., None], title: str):
        self.open_hidden: Callable[[], subprocess.Popen | None] = lambda: None
        self.lent: Callable[[object], bool] = lambda page: False  # does it listen for the iPhone just now?
        self.note, self.title = note, title
        self.page = self.process = self._later = None
        self.starting = self.wanted = False  # wanted: you asked for the window while it was still starting
        self._hiding: threading.Event | None = None  # set when the window may be seen

    def open(self) -> bool:
        """Begin to listen. False if this laptop can't do it this way."""
        if self.starting:
            return True
        front = foreground()
        self.process = self.open_hidden()
        self.starting, self.wanted = self.process is not None, False
        if self.starting:
            self.note("One moment…", START_SECONDS)
            self._after(START_SECONDS, self.fail)
            self._hiding = threading.Event()
            if sys.platform == "win32":
                threading.Thread(target=stay_hidden, args=(self.process.pid, front, self._hiding), name="aside", daemon=True).start()
        return self.starting

    def came(self, page) -> None:
        """Its page is there."""
        self._cancel()
        self.page, self.starting = page, False
        if self._hiding:  # Chrome opens nothing more once its page is there
            asyncio.get_running_loop().call_later(2, self._hiding.set)

    def fail(self) -> None:
        self.note("I couldn’t start to listen. Open my window and try it there.", 10, True)
        self.starting = False
        self.close()

    def listens(self, on: bool) -> None:
        """You began to talk, or stopped."""
        self._cancel()
        if not on and self.page:
            self._after(STAY_SECONDS, lambda: self.listens(False) if self.lent(self.page) else self.close())

    def show(self) -> bool:
        """You want to see the window after all. False if there is none."""
        if self.starting:
            self.wanted = True
            return True
        if not self.page:
            return False
        self._hiding.set()
        if not reveal(self.title):
            return False
        self.page.aside = False
        self.page.push({"t": "shown"})
        self.gone()
        return True

    def gone(self) -> None:
        """It has been closed, or it is an ordinary window now."""
        self._cancel()
        if self._hiding:
            self._hiding.set()
        self.page = self.process = None

    def close(self) -> None:
        page, process = self.page, self.process
        self.gone()
        self.starting = False
        if page:
            page.push({"t": "bye"})  # its page closes it. The Chrome behind it may have an ordinary window by now, so leave that alone
        elif process and process.poll() is None:
            process.terminate()

    def _after(self, seconds: float, do: Callable[[], None]) -> None:
        self._cancel()
        self._later = asyncio.get_running_loop().call_later(seconds, do)

    def _cancel(self) -> None:
        if self._later:
            self._later.cancel()
        self._later = None


@functools.cache
def windows():
    """Windows' functions for windows, set up once."""
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = user32.FindWindowExW.restype = ctypes.c_void_p
    user32.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    return user32


def chrome_windows(title: str | None = None):
    """Chrome's windows, hidden or not, and whether you can see them."""
    user32, window = windows(), None
    while window := user32.FindWindowExW(None, window, "Chrome_WidgetWin_1", title):
        yield ctypes.c_void_p(window), bool(user32.IsWindowVisible(ctypes.c_void_p(window)))


def reveal(title: str) -> bool:
    """Show the hidden window of this name, in front."""
    for window, seen in chrome_windows(title):
        if not seen:
            windows().ShowWindow(window, 5)
            windows().SetForegroundWindow(window)
            return True
    return False


def foreground() -> int:
    """The window you are working in."""
    return (windows().GetForegroundWindow() or 0) if sys.platform == "win32" else 0


def stay_hidden(program: int, front: int, over: threading.Event) -> None:
    """A new window of Chrome's gets the keyboard, even if nobody sees it: give that back at once to the window you are working in.

    And Chrome shows a window all the same if it filled the screen the last time. That is taken away at once.
    """
    user32, end, owner = windows(), time.monotonic() + START_SECONDS, ctypes.c_ulong()
    while time.monotonic() < end and not over.wait(0.01):
        for window, seen in chrome_windows():
            user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
            if seen and owner.value == program and not over.is_set():
                user32.ShowWindow(window, 0)
        user32.GetWindowThreadProcessId(ctypes.c_void_p(now := foreground()), ctypes.byref(owner))
        if now and front and owner.value == program and not over.is_set():
            user32.SetForegroundWindow(ctypes.c_void_p(front))
