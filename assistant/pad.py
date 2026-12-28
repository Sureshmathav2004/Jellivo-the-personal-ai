"""Writes live into Notepad, also while you work in another window: nothing is clicked or typed, Notepad gets the words as a message.

It only ever writes into an empty page, or one that it began itself. Your own notes stay as they are."""

from __future__ import annotations

import ctypes
import subprocess
import time

BOXES = ("RichEditD2DPT", "Edit", "RICHEDIT50W")  # the text field of the new Notepad, and of the one before
OPEN_SECONDS = 10
GET_LENGTH, GET_SELECTION, SELECT, REPLACE, SHOW_CURSOR = 0x000E, 0x00B0, 0x00B1, 0x00C2, 0x00B7


def _send(box: int, message: int, first=0, second=0) -> int | None:
    """None if Notepad doesn't answer or is gone."""
    done = ctypes.c_size_t()
    ask = ctypes.windll.user32.SendMessageTimeoutW
    ask.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
    return done.value if ask(box, message, first, second, 2, 2000, ctypes.byref(done)) else None


def boxes() -> list[int]:
    """The text fields that can be seen now, of every Notepad window, front to back."""
    from ctypes import wintypes

    user32, found = ctypes.windll.user32, []
    kind = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def name(window) -> str:
        text = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(ctypes.c_void_p(window), text, 64)
        return text.value

    @kind
    def inside(window, _):
        if name(window) in BOXES and user32.IsWindowVisible(ctypes.c_void_p(window)):
            found.append(window)
        return True

    @kind
    def visit(window, _):
        if name(window) == "Notepad" and user32.IsWindowVisible(ctypes.c_void_p(window)):
            user32.EnumChildWindows(ctypes.c_void_p(window), inside, 0)
        return True

    user32.EnumWindows(visit, 0)
    return found


class Pad:
    """One page in Notepad."""

    def __init__(self) -> None:
        self.box = 0

    def there(self) -> bool:
        return bool(self.box) and bool(ctypes.windll.user32.IsWindow(ctypes.c_void_p(self.box)))

    def open(self) -> bool:
        """The page that it writes on already, an empty one that is open, or a new one. False if there is none to be had. True also if it had to open one."""
        if self.there():
            return True
        empty = lambda: next((b for b in boxes() if _send(b, GET_LENGTH) == 0), 0)
        self.box = empty()
        if not self.box:
            subprocess.Popen(["notepad.exe"])
            until = time.monotonic() + OPEN_SECONDS
            while not self.box and time.monotonic() < until:
                time.sleep(0.2)
                self.box = empty()
        return bool(self.box)

    def add(self, text: str) -> bool:
        """At the end. Where your cursor is, or what you have marked, stays as it is."""
        if not self.there() or (before := _send(self.box, GET_LENGTH)) is None:
            return False
        start, end = ctypes.c_uint(), ctypes.c_uint()
        _send(self.box, GET_SELECTION, ctypes.addressof(start), ctypes.addressof(end))
        words = ctypes.create_unicode_buffer(text.replace("\n", "\r\n"))
        _send(self.box, SELECT, before, before)
        _send(self.box, REPLACE, 1, ctypes.addressof(words))
        if start.value < before:
            _send(self.box, SELECT, start.value, end.value)
        else:
            _send(self.box, SHOW_CURSOR)
        return (_send(self.box, GET_LENGTH) or 0) > before
