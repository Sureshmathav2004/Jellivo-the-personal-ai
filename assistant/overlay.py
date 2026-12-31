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
FADE_SECONDS, RING_SECONDS = 0.18, 0.32
RING = 26  # how far the ring around a click grows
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


def eased(t: float) -> float:
    """The way a hand moves: it sets off gently and arrives gently."""
    t = min(max(t, 0.0), 1.0)
    return t * t * t * (t * (6 * t - 15) + 10)


def travel(x0: int, y0: int, x: int, y: int) -> float:
    """Seconds for this way. A long one takes longer, but never long."""
    return min(0.32, 0.12 + ((x - x0) ** 2 + (y - y0) ** 2) ** 0.5 / 6000)


def ring(part: float, scale: float) -> Image.Image:
    """What spreads from the place that was clicked, a part of the way."""
    big, wide = 3, round(2 * RING * scale) + 4
    image = Image.new("RGBA", (wide * big, wide * big), (*COLOUR[:3], 0))
    far, middle = (0.25 + 0.75 * part) * RING * scale * big, wide * big / 2
    ImageDraw.Draw(image).ellipse((middle - far, middle - far, middle + far, middle + far), (*COLOUR[:3], round(70 * (1 - part))), (*COLOUR[:3], round(230 * (1 - part))), max(1, round(3 * scale * big * (1 - part / 2))))
    return image.resize((wide, wide), Image.LANCZOS)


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
    """Three see-through windows, in a thread that does nothing else."""

    def __init__(self):
        self.unseen = False  # do pictures of the screen leave it out?
        self._jobs: queue.Queue[Callable[[], None]] = queue.Queue()
        self._ready, self._thread = threading.Event(), None
        self._at: tuple[int, int] | None = None

    def point(self, x: int, y: int, label: str, scale: float) -> None:
        """Glide there. Nobody waits for it."""
        self._do(lambda: self._glide(x, y, pointer(label, scale), scale))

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
        self._arrow, self._badges, self._ring = see_through(u), see_through(u), see_through(u)
        self.unseen = all([u.SetWindowDisplayAffinity(window, 0x11) for window in (self._arrow, self._badges, self._ring)])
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
                    self._fade()
            u.DispatchMessageW(ctypes.byref(message))

    def _frame(self) -> None:
        """Until the screen shows the next picture, so that a movement is as even as the screen can be."""
        try:
            if ctypes.windll.dwmapi.DwmFlush() == 0:
                return
        except (AttributeError, OSError):
            pass
        time.sleep(0.008)

    def _frames(self, seconds: float):
        """How far it is, from 0 to 1, for each picture of the screen. By the clock, so a busy laptop shows fewer of them and not a slower movement."""
        began = time.monotonic()
        while (t := (time.monotonic() - began) / seconds) < 1:
            yield t
            self._frame()
        yield 1.0

    def _fade(self) -> None:
        for t in self._frames(FADE_SECONDS):
            if not self._jobs.empty():  # it is needed again
                break
            self._draw(self._arrow, self._image, *self._at, solid=round(255 * (1 - t)))
        self._hide(self._arrow)

    def _glide(self, x: int, y: int, image: Image.Image, scale: float = 1.0) -> None:
        x0, y0 = self._at or (x + 60, y + 60)
        self._at, self._until, self._image = (x, y), time.monotonic() + STAYS_SECONDS - 0.1, image
        self._draw(self._arrow, image, x0, y0)
        for t in self._frames(travel(x0, y0, x, y)):
            far = eased(t)
            self._user32.SetWindowPos(self._arrow, -1, round(x0 + (x - x0) * far), round(y0 + (y - y0) * far), 0, 0, 0x1 | 0x10)  # only move
        for t in self._frames(RING_SECONDS):
            if not self._jobs.empty():  # the next one comes first
                break
            spread = ring(t, scale)
            self._draw(self._ring, spread, x - spread.width // 2, y - spread.height // 2)
        self._hide(self._ring)
        self._user32.SetTimer(None, 0, round(STAYS_SECONDS * 1000), None)

    def _hide(self, window: int) -> None:
        self._user32.ShowWindow(window, 0)

    def _draw(self, window: int, image: Image.Image, left: int, top: int, solid: int = 255) -> None:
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
            blend = (ctypes.c_ubyte * 4)(0, 0, solid, 1)
            if not u.UpdateLayeredWindow(window, screen, place, size, memory, start, 0, blend, 2):
                raise ctypes.WinError()
            u.ShowWindow(window, 8)  # without taking the focus
            u.SetWindowPos(window, -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)  # above windows that came later
            g.SelectObject(memory, old)
        finally:
            g.DeleteObject(bitmap)
            g.DeleteDC(memory)
            u.ReleaseDC(None, screen)
