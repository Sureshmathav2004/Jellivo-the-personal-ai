"""Lets Jellivo's creature swim over the desktop, in a thread of its own, and lets you talk to Jellivo through it.

Everything else only leaves it a message, which takes a few millionths of a second. It draws about 30 pictures a second while it
moves and none while it is still. It isn't in the pictures that Jellivo takes of the screen.

While it waits in its corner, you can use it: click it to talk, click with the right button for a menu, drag it elsewhere. It takes
a click only while your own mouse is right over its body or over a bubble with buttons. All other clicks go straight through it, and
so do Jellivo's own, always.
"""

from __future__ import annotations

import ctypes
import math
import threading
import time
from collections import deque
from typing import Callable

from . import bubble, creature
from .bubble import OPEN, Button, Card, Plan
from .companion import Box, Companion, Places
from .overlay import see_through, windows_own

SIZE, SCALE = 270, 0.7  # of its picture, at the creature's normal size, and how large it is on the desktop
FRAME, LOOK_SECONDS = 1 / 30, 1.0
SHY, FAINT, SHY_SECONDS, MIND_SECONDS = 85, 70, 0.5, 10  # when your mouse stays this near to it, but not on it, you see what is under it
REACH, DRAG = 50, 7  # how far from its middle a click counts, and how far the mouse moves before it is a drag
FADE = 0.2  # how much of the bubble comes with each picture
ASIDE_SECONDS = 1.0
MINE = ("status", "caption", "caption_end", "ask", "ask_done", "hush", "ring", "ring_done", "voice_off", "error", "not_you")
MOVED, DOWN, UP, RIGHT_UP, ACTIVATES, CAPTURE_LOST = 0x200, 0x201, 0x202, 0x205, 0x21, 0x215  # what Windows says about the mouse
KIND = "JellivoCreature"

_listeners: dict[int, Callable[[int], int | None]] = {}  # what to do with what Windows tells each of the windows
_kept: list = []  # Windows calls this one, so it has to stay


def touchable_kind(u) -> str:
    """A kind of window that hears about your mouse."""
    if _kept:
        return KIND
    number, handle = ctypes.c_ssize_t, ctypes.c_void_p
    u.DefWindowProcW.restype, u.DefWindowProcW.argtypes = number, [handle, ctypes.c_uint, ctypes.c_size_t, number]
    u.LoadCursorW.restype, u.LoadCursorW.argtypes = handle, [handle, handle]
    kind = ctypes.WINFUNCTYPE(number, handle, ctypes.c_uint, ctypes.c_size_t, number)

    class Window(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("style", ctypes.c_uint), ("procedure", kind), ("a", ctypes.c_int), ("b", ctypes.c_int), ("program", handle),
                    ("icon", handle), ("cursor", handle), ("background", handle), ("menu", ctypes.c_wchar_p), ("name", ctypes.c_wchar_p), ("small", handle)]

    @kind
    def procedure(window, what, w, l):
        answer = None
        if listener := _listeners.get(window):
            try:
                answer = listener(what)
            except Exception as error:
                print("creature:", type(error).__name__, error)
        return u.DefWindowProcW(window, what, w, l) if answer is None else answer

    window = Window(ctypes.sizeof(Window), 0, procedure, 0, 0, None, None, u.LoadCursorW(None, 32649), None, None, KIND, None)  # a hand as its pointer
    if not u.RegisterClassExW(ctypes.byref(window)):
        raise ctypes.WinError()
    _kept.extend((procedure, window, u))
    return KIND


class Sheet:
    """A see-through window with a picture that can change all the time."""

    def __init__(self, u, g, listener: Callable[[int], int | None] | None = None):
        """listener: hears what your mouse does with it, while clicks don't go through."""
        self.u, self.g, self.window, self.through = u, g, see_through(u, touchable_kind(u) if listener else "Static"), True
        if listener:
            _listeners[self.window] = listener
        self.unseen = bool(u.SetWindowDisplayAffinity(self.window, 0x11))
        self.memory, self.bitmap, self.canvas = g.CreateCompatibleDC(None), None, None
        self.wide = self.high = 0
        self.shown = False

    def size(self, wide: int, high: int) -> None:
        if (wide, high) == (self.wide, self.high):
            return
        self.empty()
        header, bits = (ctypes.c_int32 * 10)(40, wide, -high, 1 | 32 << 16, 0, 0, 0, 0, 0, 0), ctypes.c_void_p()
        self.bitmap = self.g.CreateDIBSection(None, header, 0, ctypes.byref(bits), None, 0)
        if not self.bitmap:
            raise ctypes.WinError()
        self._before = self.g.SelectObject(self.memory, self.bitmap)
        self.canvas, self.wide, self.high = creature.Canvas(wide, high, bits.value), wide, high

    def empty(self) -> None:
        if self.bitmap:
            self.canvas.close()
            self.g.SelectObject(self.memory, self._before)
            self.g.DeleteObject(self.bitmap)
            self.bitmap, self.wide, self.high = None, 0, 0

    def show(self, left: float, top: float, solid: int = 255) -> None:
        self.canvas.flush()
        place, size, start = (ctypes.c_int32 * 2)(round(left), round(top)), (ctypes.c_int32 * 2)(self.wide, self.high), (ctypes.c_int32 * 2)(0, 0)
        self.u.UpdateLayeredWindow(self.window, None, place, size, self.memory, start, 0, (ctypes.c_ubyte * 4)(0, 0, solid, 1), 2)
        if not self.shown:
            self.shown = True
            self.u.ShowWindow(self.window, 8)  # without taking the focus
            self.to_top()

    def let_through(self, through: bool) -> None:
        """Do clicks go through it to what is under it?"""
        if through != self.through:
            self.through, window = through, ctypes.c_void_p(self.window)
            style = self.u.GetWindowLongW(window, -20)
            self.u.SetWindowLongW(window, -20, style | 0x20 if through else style & ~0x20)

    def to_top(self) -> None:
        self.u.SetWindowPos(self.window, -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)

    def hide(self) -> None:
        if self.shown:
            self.shown = False
            self.u.ShowWindow(self.window, 0)

    def close(self) -> None:
        self.empty()
        self.g.DeleteDC(self.memory)
        self.u.DestroyWindow(ctypes.c_void_p(self.window))
        _listeners.pop(self.window, None)


class Swimmer:
    def __init__(self, title: str, enlarged: float = 1.0, gone: Callable[[bool], None] = lambda out: None,
                 told: Callable[..., None] = lambda *what: None, spot: tuple[float, float] | None = None):
        """title: of Jellivo's own window, where it lives while you can see that. gone: hears when it leaves that window and comes back.

        told: hears what you want when you click it or a button, such as ("talk",). spot: where you have dragged it, as parts of the screen.
        """
        self.title, self.gone, self.told, self.on, self.frames = title, gone, told, False, 0
        self._spot = tuple(spot) if spot else None
        # Where your mouse counts: a circle, and the bubble if it has buttons. Read from other threads.
        self._round, self._area = (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0)
        self._pointed, self._aside_until = "", 0.0
        self.enlarged, self.scale = enlarged, SCALE * enlarged
        self._jobs: deque[Callable[[], None]] = deque()
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._orb: tuple[float, float] | None = None  # where Jellivo's window shows it: from its left, and up from its lower edge

    # ---- called from anywhere, and never waits -----------------------------------
    def start(self) -> None:
        if not self._thread:
            self._ready.clear()
            self._thread = threading.Thread(target=self._run, name="creature", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        if self._thread:
            thread, self._thread = self._thread, None
            self._leave(None)
            thread.join(2)

    def act(self, what: str, box: Box | None = None) -> None:
        if self.on:
            self._leave(lambda: self._act(what, box))

    def heed(self, message: dict) -> None:
        if self.on and message["t"] in MINE:
            self._leave(lambda: self.body.heed(message))

    def hear(self, text: str = "") -> None:
        if self.on:
            self._leave(lambda: self.body.hear(text))

    def listen(self, on: bool, note: str = "") -> None:
        """You talk to the laptop from now on, or no longer."""
        if self.on:
            self._leave(lambda: self.body.bubble.listen(on, note))

    def note(self, text: str, seconds: float = bubble.NOTE_SECONDS, open_too: bool = False) -> None:
        if self.on:
            self._leave(lambda: self.body.bubble.note(text, seconds, buttons=(OPEN,) if open_too else ()))

    @property
    def seen(self) -> bool:
        """Can you see it, and so a bubble beside it?"""
        return self.on and self.body.visible and not self.body.places.full_screen

    def mouse_at(self, x: int, y: int) -> None:
        """Your own mouse has moved. This is called for every step of it, so nearly always it ends here."""
        if self.on and self._over(x, y) != self._pointed:
            self._leave(self._mind_the_mouse)

    def stand_aside(self) -> None:
        """Jellivo is about to click by itself. When this is over, its clicks go through."""
        self._aside_until = time.monotonic() + ASIDE_SECONDS
        if self.on:
            self._it.let_through(True)
            self._card.let_through(True)

    def _over(self, x: float, y: float) -> str:
        """Is this on its body, or on a bubble with buttons?"""
        (cx, cy, r), (left, top, right, bottom) = self._round, self._area
        return "body" if self.grab or math.hypot(x - cx, y - cy) < r else "card" if left <= x < right and top <= y < bottom else ""

    def speak(self, aloud: bool) -> None:
        if self.on:
            self._leave(lambda: self.body.speak(aloud))

    def live_at(self, x: float, up: float) -> None:
        """Jellivo's window says where in it the creature is."""
        self._orb = x, up
        self._leave(self._look_around)

    def _leave(self, job: Callable[[], None] | None) -> None:
        self._jobs.append(job)
        if self._ready.is_set():
            self._user32.PostThreadMessageW(self._number, 0x8000, 0, 0)

    # ---- in its own thread -------------------------------------------------------
    def _run(self) -> None:
        try:
            self._swim()
        except Exception as error:  # a drawing is never worth a stop
            print("creature:", type(error).__name__, error)
        finally:
            self.on = False
            self._thread = None if self._thread is threading.current_thread() else self._thread

    def _swim(self) -> None:
        from ctypes import wintypes

        self._user32, g = u, _ = windows_own()
        u.GetForegroundWindow.restype = u.FindWindowW.restype = u.WindowFromPoint.restype = u.GetAncestor.restype = ctypes.c_void_p
        u.WindowFromPoint.argtypes, u.GetAncestor.argtypes = [wintypes.POINT], [ctypes.c_void_p, wintypes.UINT]
        u.IsWindowVisible.argtypes = u.IsIconic.argtypes = [ctypes.c_void_p]
        self._number, message = ctypes.windll.kernel32.GetCurrentThreadId(), wintypes.MSG()
        u.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # only now can others send it messages
        u.GetAsyncKeyState.restype = ctypes.c_short
        for function, given in ((u.GetWindowLongW, 2), (u.SetWindowLongW, 3), (u.SetCapture, 1)):
            function.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int][:given]
        self._it, self._ring, self._card = sheets = Sheet(u, g, self._on_body), Sheet(u, g), Sheet(u, g, self._on_card)
        self._ringed: tuple[Box, float] | None = None
        self.body = Companion(scale=self.scale)
        self._nothing = (ctypes.c_ubyte * 4)()
        self._scratch = creature.Canvas(1, 1, ctypes.addressof(self._nothing))  # only to see how much room words take
        try:
            if not all(sheet.unseen for sheet in sheets):  # an older Windows: then it would be in Jellivo's way
                print("creature: this Windows can't leave it out of pictures of the screen, so it stays in Jellivo's window")
                return
            self._look_around()
            self.body.settle()
            self._ready.set()
            self.on, last, looked, still = True, time.monotonic(), time.monotonic(), False
            while True:
                while self._jobs:
                    if not (job := self._jobs.popleft()):
                        return
                    job()
                now = time.monotonic()
                if now - looked > LOOK_SECONDS:
                    self._look_around()
                    looked = now
                out = self.body.out
                if not still or not self.body.still or self._ringed or self._it.shown != self.body.visible:
                    self.body.step(FRAME if still else now - last)
                    if self.calm and not self.grab:  # you have turned moving things off in Windows, so it is there at once
                        for _ in range(40):
                            self.body.step(FRAME)
                    still = self.body.still
                    self._draw(now)
                self._mind_the_mouse()
                fading = self._draw_card()
                if out != self.body.out or out != getattr(self, "_told", False):
                    self._told = self.body.out
                    self.gone(self._told)
                last = now
                rest = max(1, round((now + FRAME - time.monotonic()) * 1000)) if not still or self._ringed else 250 if self._it.shown else 1000
                if self.calm and not self._ringed:
                    rest = max(rest, 250)
                if fading or self._minds or self.grab or self.body.bubble.menu:
                    rest = min(rest, 33)
                u.MsgWaitForMultipleObjects(0, None, False, rest, 0x4FF)
                while u.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    u.DispatchMessageW(ctypes.byref(message))
        finally:
            self.on = False
            self._ready.clear()
            self._scratch.close()
            for sheet in sheets:
                sheet.close()

    def _act(self, what: str, box: Box | None) -> None:
        self.body.act(what, box)
        self._it.to_top()  # above windows that came later
        if box and what == "working":
            self._ringed = box, time.monotonic()
            self._ring.size(*(math.ceil(v + 2 * creature.RING_PAD * self.enlarged + 14 * self.enlarged) for v in (min(box[2] - box[0], 1600), min(box[3] - box[1], 900))))
            self._ring.to_top()

    def _draw(self, now: float) -> None:
        body = self.body
        if body.visible:
            side = math.ceil(SIZE * self.scale)
            self._it.size(side, side)
            self._it.canvas.begin(self.scale, body.body.x, body.body.y)
            creature.draw(body.body, self._it.canvas)
            self._it.show(body.body.x * self.scale - side / 2, body.body.y * self.scale - side / 2, self._solid)
            self.frames += 1
        else:
            self._it.hide()
        if self._ringed:
            (left, top, right, bottom), began = self._ringed
            if now - began > creature.RING_SECONDS:
                self._ringed = None
                self._ring.hide()
                return
            self._ring.canvas.begin(self.enlarged, 0, 0)
            creature.ring(self._ring.canvas, min(right - left, 1600) / self.enlarged, min(bottom - top, 900) / self.enlarged, now - began)
            self._ring.show((left + right - self._ring.wide) / 2, (top + bottom - self._ring.high) / 2)

    # ---- your mouse ----------------------------------------------------------------
    _solid, _near_since, _clicked, _last_at, _moved, _minds = 255, None, 0.0, None, 0.0, False
    grab: tuple[tuple[int, int], tuple[float, float], bool] | None = None  # where you took hold of it, how far that is from its middle, and are you dragging it?

    def _mouse(self) -> tuple[int, int]:
        at = (ctypes.c_int32 * 2)()
        self._user32.GetCursorPos(at)
        return at[0], at[1]

    def _mind_the_mouse(self) -> None:
        now, at, body, notes = time.monotonic(), self._mouse(), self.body.body, self.body.bubble
        if at != self._last_at:
            self._last_at, self._moved = at, now
        x, y = at
        self._round = (body.x * self.scale, (body.y - 4) * self.scale, REACH * self.scale) if self.body.touchable else (0.0, 0.0, 0.0)
        self._pointed = over = self._over(x, y) if now > self._aside_until else ""
        for sheet, name in ((self._it, "body"), (self._card, "card")):
            sheet.let_through(over != name)
            if over == name and time.monotonic() < self._aside_until:  # Jellivo began to click at this very moment
                sheet.let_through(True)
        self._minds = bool(over) and now - self._moved < MIND_SECONDS  # a mouse that lies still on it lets it sleep
        self.body.point(at if self._minds and over == "body" else None)
        notes.hover(over if self._minds else "")
        if notes.menu and not over and any(self._user32.GetAsyncKeyState(key) & 0x8000 for key in (1, 2, 0x1B)):  # a click elsewhere, or Esc
            notes.menu = None
        near = not self.body.out and not over and math.hypot(x - body.x * self.scale, y - body.y * self.scale - 12) < SHY * self.scale
        self._near_since = (self._near_since or now) if near else None
        solid = FAINT if near and now - self._near_since > SHY_SECONDS else 255
        if solid != self._solid and self._it.shown:
            self._solid, side = solid, self._it.wide
            self._it.show(body.x * self.scale - side / 2, body.y * self.scale - side / 2, solid)

    def _on_body(self, what: int) -> int | None:
        if what == ACTIVATES:
            return 3  # the window you work in keeps the keyboard
        if what == CAPTURE_LOST and self.grab:  # something came in between, such as the lock screen
            self._let_go()
        if what not in (MOVED, DOWN, UP, RIGHT_UP):
            return None
        (x, y), body = self._mouse(), self.body.body
        if what == DOWN:
            self.grab = (x, y), (x - body.x * self.scale, y - body.y * self.scale), False
            self._user32.SetCapture(ctypes.c_void_p(self._it.window))
        elif what == MOVED and self.grab:
            start, off, dragging = self.grab
            if dragging or math.hypot(x - start[0], y - start[1]) > DRAG * self.enlarged:
                self.grab = start, off, True
                self.body.bubble.menu = None
                self.body.carry(x - off[0], y - off[1])
        elif what == UP and self.grab:
            if not self._let_go() and time.monotonic() - self._clicked > self._user32.GetDoubleClickTime() / 1000:  # a double click is one click
                self._clicked = time.monotonic()
                self.body.bubble.menu = None
                self.told("talk")
        elif what == RIGHT_UP:
            self.body.bubble.open_menu(self._spot is not None)
        return 0

    def _let_go(self) -> bool:
        """Did you drag it? Then it stays there."""
        (_, _, dragged), self.grab = self.grab, None
        self._user32.ReleaseCapture()
        if dragged:
            self._spot = self.body.drop(self.body.held[0] * self.scale, self.body.held[1] * self.scale)
            self.told("moved", self._spot)
        return dragged

    # ---- the bubble ------------------------------------------------------------------
    _shows: tuple[Card, Button | None, bool, int] | None = None  # what is drawn now
    _plan: Plan | None = None
    _corner, _there = (0.0, 0.0), 0.0  # its upper left corner, and how much of it is there already

    def _draw_card(self) -> bool:
        """Is it still coming or going?"""
        body, scale = self.body, self.enlarged
        card = body.bubble.card if body.visible and (not body.out or body.bubble.urgent) and not body.held else None
        goal = 1.0 if card else 0.0
        if not card and not self._there:
            return False
        if card:
            if not self._shows or card != self._shows[0]:
                self._plan = bubble.arrange(card, self._scratch.measure)
            x, y = (body.body.x * self.scale, body.body.y * self.scale) if body.out else body.places.home
            left, top, under = bubble.beside(self._plan, x / scale, y / scale, 58 * self.scale / scale, 88 * self.scale / scale, tuple(v / scale for v in body.places.work))
            mx, my = self._mouse()
            shows = card, self._plan.at(mx / scale - left, my / scale - top) if self._pointed == "card" else None, under, round(x / scale - left)
            if shows != self._shows:
                self._shows, plan, sheet = shows, self._plan, self._card
                sheet.size(math.ceil((plan.wide + 2 * bubble.EDGE) * scale), math.ceil((plan.high + 2 * bubble.EDGE + 2 * bubble.TIP) * scale))
                sheet.canvas.begin(scale, plan.wide / 2, plan.high / 2)
                bubble.draw(card, plan, sheet.canvas, shows[3], under, shows[1])
            self._corner = left, top
            self._area = (left * scale, top * scale, (left + self._plan.wide) * scale, (top + self._plan.high) * scale) if card.buttons else (0.0, 0.0, 0.0, 0.0)
        else:
            self._area = 0.0, 0.0, 0.0, 0.0
        self._there = goal if self.calm else min(goal, self._there + FADE) if goal else max(0.0, self._there - FADE)
        if self._there:
            (left, top), sheet, plan = self._corner, self._card, self._plan
            place = round((left + plan.wide / 2) * scale - sheet.wide / 2), round((top + plan.high / 2) * scale - sheet.high / 2), round(255 * self._there)
            if (place, self._shows) != self._placed:
                sheet.show(*place)
                self._placed = place, self._shows
        else:
            self._card.hide()
            self._card.empty()
            self._shows = self._placed = None
        return self._there != goal

    _placed: tuple | None = None

    def _on_card(self, what: int) -> int | None:
        if what == ACTIVATES:
            return 3
        if what != UP or not self._plan:
            return None
        (x, y), (left, top) = self._mouse(), self._corner
        if button := self._plan.at(x / self.enlarged - left, y / self.enlarged - top):
            self._press(button.does)
        return 0

    def _press(self, does: tuple) -> None:
        notes = self.body.bubble
        if (does[0] == "quit" or does[0] == "answer" and does[2]) and not self._yours():
            return notes.note("Windows says that this click didn’t come from your mouse, so it doesn’t count. Answer in my window, please.", buttons=(OPEN,))
        if not (wish := notes.press(does)):
            return
        if wish[0] == "corner":
            self._spot = None
            self._look_around()
            wish = "moved", None
        self.told(*wish)

    def _yours(self) -> bool:
        """Did a real mouse, touchpad or finger press this, and not a program? Nobody else may allow something in your name."""
        source = (ctypes.c_int * 2)()
        return bool(self._user32.GetCurrentInputMessageSource(source)) and source[1] == 1

    # ---- the screen --------------------------------------------------------------------
    def _filled(self) -> bool:
        """As Desktop.fills_screen, in this thread."""
        u, box, name = self._user32, (ctypes.c_int32 * 4)(), ctypes.create_unicode_buffer(40)
        front = ctypes.c_void_p(u.GetForegroundWindow())
        u.GetWindowRect(front, box)
        u.GetClassNameW(front, name, 40)
        return bool(front) and name.value not in ("Progman", "WorkerW") and not (u.IsZoomed(front) and u.GetWindowLongW(front, -16) & 0xC00000 == 0xC00000) and (
            box[0] <= 0 and box[1] <= 0 and box[2] >= u.GetSystemMetrics(0) and box[3] >= u.GetSystemMetrics(1))

    def _look_around(self) -> None:
        """Where is there room, is Jellivo's own window open, and does something fill the whole screen?"""
        u, work, moves = self._user32, (ctypes.c_int32 * 4)(), ctypes.c_int32(1)
        u.SystemParametersInfoW(0x30, 0, work, 0)  # the screen without the taskbar
        u.SystemParametersInfoW(0x1042, 0, ctypes.byref(moves), 0)  # "Animation effects" in Windows' settings
        saver = (ctypes.c_ubyte * 12)()
        ctypes.windll.kernel32.GetSystemPowerStatus(saver)
        self.calm = not moves.value or saver[3] == 1  # or the battery saver is on
        doing = ctypes.c_int32()
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(doing))
        left, top, right, bottom = work
        home, inside = Companion.home((left, top, right, bottom), self.scale, self._spot), False
        if self._orb and (window := u.FindWindowW("Chrome_WidgetWin_1", self.title)) and u.IsWindowVisible(window) and not u.IsIconic(window):
            box = (ctypes.c_int32 * 4)()
            ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(window), 9, box, 16)
            from ctypes import wintypes

            x, y = box[0] + self._orb[0], box[3] - self._orb[1]
            if u.GetAncestor(u.WindowFromPoint(wintypes.POINT(round(x), round(y))), 2) == window:  # and nothing covers it there
                home, inside = (x, y), True
        self.body.look_around(Places(home, inside, (left, top, right, bottom), doing.value in (2, 3, 4) or self._filled()))
