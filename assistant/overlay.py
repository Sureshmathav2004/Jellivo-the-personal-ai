"""What the assistant draws over the screen: a pointer of its own, and numbers on the controls.

Clicks go straight through it, and it isn't in the pictures that the AI gets.
"""

from __future__ import annotations

import ctypes
import queue
import threading
import time
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

COLOUR, INK = (92, 70, 245, 255), (255, 255, 255, 255)
ARROW = [(0, 0), (0, 25), (6, 19.5), (9.8, 28), (14.6, 26), (10.8, 17.8), (18.5, 17.8)]
STAYS_SECONDS = 1.6
Box = tuple[int, int, int, int]


def font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype("segoeuib.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def pointer(label: str, scale: float) -> Image.Image:
    """An arrow with its tip in the corner, and next to it what is being clicked."""
    big, letters = 4, font(round(13 * scale))
    label = label if len(label) <= 32 else label[:31] + "…"
    wide = round(letters.getlength(label)) if label else 0
    image = Image.new("RGBA", (round(30 * scale) + wide, round(50 * scale)))
    arrow = Image.new("RGBA", (round(21 * scale) * big, round(31 * scale) * big))
    shape = [((x + 1) * scale * big, (y + 1) * scale * big) for x, y in ARROW]
    ImageDraw.Draw(arrow).polygon(shape, COLOUR, INK, round(1.3 * scale * big))
    image.paste(arrow.resize((arrow.width // big, arrow.height // big), Image.LANCZOS))
    if label:
        left, top = round(16 * scale), round(28 * scale)
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((left, top, left + wide + 12 * scale, top + 20 * scale), 6 * scale, COLOUR)
        draw.text((left + 6 * scale, top + 10 * scale), label, INK, letters, anchor="lm")
    return image


def badges(size: tuple[int, int], marks: list[tuple[int, Box]], scale: float) -> Image.Image:
    """The number of each control at its upper left corner."""
    image, letters, taken = Image.new("RGBA", size), font(round(12 * scale)), []
    draw = ImageDraw.Draw(image)
    for number, (left, top, right, bottom) in marks:
        wide, high = round(letters.getlength(str(number)) + 8 * scale), round(16 * scale)
        # Beside a small control, so that you still see what it is.
        x, y = (left - wide, top) if right - left < 2.5 * wide and left >= wide else (left, top - high // 3)
        x, y = min(max(x, 0), size[0] - wide), min(max(y, 0), size[1] - high)
        while any(abs(x - a) < wide and abs(y - b) < high for a, b in taken) and y + 2 * high < size[1]:
            y += high
        taken.append((x, y))
        draw.rounded_rectangle((x, y, x + wide, y + high), 4 * scale, COLOUR, INK)
        draw.text((x + wide / 2, y + high / 2), str(number), INK, letters, anchor="mm")
    return image


def windows_own():
    """The parts of Windows that draw on the screen."""
    from ctypes import wintypes

    u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    handle, number = ctypes.c_void_p, ctypes.c_int
    for function, result, *given in [
            (u.CreateWindowExW, handle, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[number] * 4, *[handle] * 4),
            (u.GetDC, handle, handle), (u.ReleaseDC, number, handle, handle), (u.ShowWindow, number, handle, number),
            (u.SetWindowDisplayAffinity, number, handle, wintypes.DWORD),
            (u.SetWindowPos, number, handle, handle, *[number] * 4, wintypes.UINT),
            (u.UpdateLayeredWindow, number, handle, handle, handle, handle, handle, handle, wintypes.DWORD, handle, wintypes.DWORD),
            (g.CreateCompatibleDC, handle, handle), (g.SelectObject, handle, handle, handle), (g.DeleteObject, number, handle),
            (g.DeleteDC, number, handle), (g.CreateDIBSection, handle, handle, handle, wintypes.UINT, handle, handle, wintypes.DWORD)]:
        function.restype, function.argtypes = result, given
    return u, g


def see_through(u, kind: str = "Static") -> int:
    """A window without a frame that clicks go through, and that never takes the focus."""
    layered, click_through, on_top, no_taskbar, no_focus, popup = 0x80000, 0x20, 0x8, 0x80, 0x8000000, 0x80000000
    return u.CreateWindowExW(layered | click_through | on_top | no_taskbar | no_focus, kind, None, popup, 0, 0, 1, 1, None, None, None, None)


class Overlay:
    """Two see-through windows, in a thread that does nothing else."""

    def __init__(self):
        self.unseen = False  # do pictures of the screen leave it out?
        self._jobs: queue.Queue[Callable[[], None]] = queue.Queue()
        self._ready, self._thread = threading.Event(), None
        self._at: tuple[int, int] | None = None

    def point(self, x: int, y: int, label: str, scale: float) -> None:
        """Glide there. Nobody waits for it."""
        self._do(lambda: self._glide(x, y, pointer(label, scale)))

    def number(self, left: int, top: int, size: tuple[int, int], marks: list[tuple[int, Box]], scale: float) -> None:
        self._do(lambda: self._draw(self._badges, badges(size, marks, scale), left, top))

    def clear(self) -> None:
        if self._thread:
            self._do(lambda: self._hide(self._badges))

    def _do(self, job: Callable[[], None]) -> None:
        if not self._thread:
            self._thread = threading.Thread(target=self._run, name="overlay", daemon=True)
            self._thread.start()
            self._ready.wait(5)
        self._jobs.put(job)
        self._user32.PostThreadMessageW(self._number, 0x8000, 0, 0)  # WM_APP: there is something to do

    # ---- in its own thread ---------------------------------------------------
    def _run(self) -> None:
        from ctypes import wintypes

        self._user32, self._gdi32 = u, g = windows_own()
        self._arrow, self._badges = see_through(u), see_through(u)
        self.unseen = all([u.SetWindowDisplayAffinity(window, 0x11) for window in (self._arrow, self._badges)])
        self._number = ctypes.windll.kernel32.GetCurrentThreadId()
        message, timer = wintypes.MSG(), 0x113
        u.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # only now can others send it messages
        self._ready.set()
        while u.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            while not self._jobs.empty():
                try:
                    self._jobs.get()()
                except Exception as error:  # a drawing is never worth a stop
                    print("overlay:", error)
            if message.message == timer and not message.hWnd:
                u.KillTimer(None, message.wParam)
                if time.monotonic() > self._until:
                    self._hide(self._arrow)
            u.DispatchMessageW(ctypes.byref(message))

    def _glide(self, x: int, y: int, image: Image.Image) -> None:
        x0, y0 = self._at or (x + 60, y + 60)
        self._at, self._until = (x, y), time.monotonic() + STAYS_SECONDS - 0.1
        self._draw(self._arrow, image, x0, y0)
        for i in range(1, 13):
            t = i / 12
            ease = t * t * (3 - 2 * t)
            self._user32.SetWindowPos(self._arrow, -1, round(x0 + (x - x0) * ease), round(y0 + (y - y0) * ease), 0, 0, 0x1 | 0x10)  # only move
            time.sleep(0.012)
        self._user32.SetTimer(None, 0, round(STAYS_SECONDS * 1000), None)

    def _hide(self, window: int) -> None:
        self._user32.ShowWindow(window, 0)

    def _draw(self, window: int, image: Image.Image, left: int, top: int) -> None:
        u, g, (wide, high) = self._user32, self._gdi32, image.size
        alpha = image.getchannel("A")
        flat = Image.new("RGB", image.size)
        flat.paste(image.convert("RGB"), mask=alpha)  # Windows wants the colours multiplied by how solid they are
        red, green, blue = flat.split()
        pixels = Image.merge("RGBA", (blue, green, red, alpha)).tobytes()
        header = (ctypes.c_int32 * 10)(40, wide, -high, 1 | 32 << 16, 0, 0, 0, 0, 0, 0)
        screen, bits = u.GetDC(None), ctypes.c_void_p()
        memory = g.CreateCompatibleDC(screen)
        bitmap = g.CreateDIBSection(screen, header, 0, ctypes.byref(bits), None, 0)
        try:
            ctypes.memmove(bits, pixels, len(pixels))
            old = g.SelectObject(memory, bitmap)
            place, size, start = (ctypes.c_int32 * 2)(left, top), (ctypes.c_int32 * 2)(wide, high), (ctypes.c_int32 * 2)(0, 0)
            blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)
            if not u.UpdateLayeredWindow(window, screen, place, size, memory, start, 0, blend, 2):
                raise ctypes.WinError()
            u.ShowWindow(window, 8)  # without taking the focus
            u.SetWindowPos(window, -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)  # above windows that came later
            g.SelectObject(memory, old)
        finally:
            g.DeleteObject(bitmap)
            g.DeleteDC(memory)
            u.ReleaseDC(None, screen)
