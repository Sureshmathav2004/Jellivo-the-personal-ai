"""Paint, the app: where its tools are, and your mouse as the pen.

While Paint's colour window is open, nobody may ask Windows what is in Paint's window: Paint freezes for good. So that window is worked by its place and the keyboard.
"""

from __future__ import annotations

import time
from typing import Callable

import numpy as np

from .desktop import PAINT, WINDOWS, Desktop
from .strokes import Layer, Path

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _Mouse(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("wheel", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("mouse", _Mouse)]

    def _press(which: int) -> _Input:
        return _Input(0, _Mouse(0, 0, 0, which, 0, 0))

MOVE, DOWN, UP = 0x0001 | 0x8000 | 0x4000 | 0x2000, 0x0002, 0x0004  # move: to a place on all screens, and don't leave out any on the way
AT_ONCE = 120  # moves and presses that go out together, about a tenth of a second
GRABBED = 40  # so far from where it was put, somebody else has moved the mouse
MARGIN = 12  # between the canvas and the end of what is in view
OPENS_SECONDS, ANSWERS_SECONDS, CATCHES_UP_SECONDS, COVERED_SECONDS = 25, 5, 3, 6
LATE_SECONDS = 0.4, 0.8, 1.6, 3  # how long to wait for a new colour to show, before its first stroke is drawn once more
# In the colour window, from the middle of Paint's window in units of a 100 % screen: the field for the colour's number, a spot that shows the colour, the blue button and the dark next to it.
NUMBER, SHOWN, BUTTON, DARK = (118, -241), (-19, -129), (-237, 283), (0, 200)


class Easel:
    """One Paint window with an empty canvas. All of this runs in the thread of the hands."""

    def __init__(self, desktop: Desktop, ok: Callable[[], None] = lambda: None):
        self.desktop, self.ok = desktop, ok  # ok: raises when you said stop
        self.window, self.canvas, self._at = 0, (0, 0, 0, 0), None  # canvas: left, top, width and height on the screen
        self.old = False  # it was open already
        self._beyond: list = []  # the colours just outside of the canvas
        self.spent = {"colours": 0.0, "strokes": 0.0, "all": 0.0}  # seconds
        self.scale = 1.0  # how much Windows enlarges that window
        self.late, self.pulled, self.lost = 0, 0, False  # how often Paint was late with a colour, and how often a stroke pulled at the edge of the canvas, and whether that cut off what was drawn
        self._user = ctypes.windll.user32
        self._screens = [self._user.GetSystemMetrics(i) for i in (76, 77, 78, 79)]
        self._colour, self._pen, self._tool = None, None, ""

    # ---- the window --------------------------------------------------------
    def _papers(self) -> list[int]:
        d = self.desktop
        return [h for h, _ in d.windows() if d._program(h) == PAINT and d._class(h) == "MSPaintApp"]

    def _front(self, window: int) -> None:
        self._user.ShowWindow(ctypes.c_void_p(window), 3)  # as large as it gets
        self.desktop._to_front(window, "Paint")
        time.sleep(0.6)

    def _empty(self, window: int) -> bool:
        """Is there nothing on it? Seen in a picture first, since a window that asks something may be open in it."""
        if self.desktop.frozen(window) or self._user.IsIconic(ctypes.c_void_p(window)):
            return False
        self._front(window)
        left, top, right, bottom = self.desktop._box(window)
        middle = self.desktop.grab().crop((left + (right - left) * 2 // 5, top + (bottom - top) * 2 // 5, left + (right - left) * 3 // 5, top + (bottom - top) * 3 // 5))
        if middle.getextrema() != ((255, 255),) * 3:
            return False
        self._read(window)
        return self._find_canvas()

    def open(self, wide: int, high: int) -> tuple[int, int]:
        """An empty canvas of about this size: in the Paint window on top if there is nothing on it, else in a new one. It says how large it is."""
        there = self._papers()
        if there and self._empty(there[0]):
            self.old = True
        else:
            self.desktop.open_app("Paint")
            end = time.monotonic() + OPENS_SECONDS
            while not (new := [h for h in self._papers() if h not in there]):
                self.ok()
                if time.monotonic() > end:
                    raise RuntimeError("Paint didn't open")
                time.sleep(0.1)
            time.sleep(1)
            self._front(new[0])
            self._read(new[0])
        return self.prepare(wide, high)

    def prepare(self, wide: int, high: int) -> tuple[int, int]:
        self._zoom()
        if view := self._parts.get("scrollViewer"):  # Paint puts the canvas in the middle. If that is between two dots of the screen, its edges are blurred
            left, top, right, bottom = view[1]
            wide, high = min(wide, right - left - 2 * MARGIN), min(high, bottom - top - 2 * MARGIN)
            wide, high = wide - (right - left - wide) % 2, high - (bottom - top - high) % 2
        if self._size() != (wide, high):
            self._resize(wide, high)
        end = time.monotonic() + 2 * ANSWERS_SECONDS
        while not self._find_canvas():
            self.ok()
            if time.monotonic() > end:
                raise RuntimeError("the canvas in Paint isn't empty, or part of it is out of view")
            self._repaint()
            self._read(self.window)
        self.take("Pencil")
        return wide, high

    def _read(self, window: int) -> None:
        """Where everything is. Once is enough, as nothing moves while the window stays as large as it is."""
        U, client, *_ = self.desktop._uia()
        cache = client.CreateCacheRequest()
        for one in (U.UIA_NamePropertyId, U.UIA_AutomationIdPropertyId, U.UIA_BoundingRectanglePropertyId, U.UIA_ControlTypePropertyId):
            cache.AddProperty(one)
        found = client.ElementFromHandle(window).FindAllBuildCache(U.TreeScope_Descendants, client.CreateTrueCondition(), cache)
        self.window, self._parts = window, {}
        self.scale = self._user.GetDpiForWindow(ctypes.c_void_p(window)) / 96 or 1.0
        for item in (found.GetElement(i) for i in range(found.Length)):
            r, slider = item.CachedBoundingRectangle, item.CachedControlType == U.UIA_SliderControlTypeId
            for name in {item.CachedAutomationId, f"{'slider ' * slider}{item.CachedName}"} - {""}:
                self._parts.setdefault(name, (item, (r.left, r.top, r.right, r.bottom)))

    def _part(self, *names: str) -> tuple:
        for name in names:
            if name in self._parts:
                return self._parts[name]
        raise LookupError(f"Paint has no {names[0]!r} here")

    def _slide(self, name: str, value: float) -> None:
        U, *_ = self.desktop._uia()
        slider = self._part(name)[0].GetCurrentPattern(U.UIA_RangeValuePatternId).QueryInterface(U.IUIAutomationRangeValuePattern)
        for _ in range(3):
            slider.SetValue(float(value))
            time.sleep(0.05)
            if slider.CurrentValue == value:
                return
        raise RuntimeError(f"Paint doesn't let itself be set to {value:g}")

    def _zoom(self) -> None:
        self._slide("ZoomSliderControl", 100)
        time.sleep(0.2)
        self._read(self.window)

    def _repaint(self) -> None:
        """After a change of size Paint can go on showing the old canvas, until it has to draw it anew."""
        U, *_ = self.desktop._uia()
        left, top, right, bottom = self._part("image")[1]
        middle = (left + right) // 2, (top + bottom) // 2
        self._send([self._to(*middle)], middle)
        self._part("ZoomSliderControl")[0].GetCurrentPattern(U.UIA_RangeValuePatternId).QueryInterface(U.IUIAutomationRangeValuePattern).SetValue(200.0)
        time.sleep(0.4)
        self._slide("ZoomSliderControl", 100)
        time.sleep(0.5)

    def _size(self) -> tuple[int, int]:
        words = self._part("CanvasSizeTextBlock")[0].CurrentName
        return tuple(int("".join(c for c in part if c.isdigit()) or 0) for part in words.split("×"))

    def _resize(self, wide: int, high: int) -> None:
        """In Paint's window with the properties of the picture. It begins at the units, and the fields come next."""
        self.desktop.press("ctrl+e")
        time.sleep(0.7)
        for number in (wide, high):
            self.desktop.press("tab")
            self.desktop.press("ctrl+a")
            self.desktop.type(str(number))
            time.sleep(0.05)
        self.desktop.press("enter")
        end = time.monotonic() + ANSWERS_SECONDS
        time.sleep(0.7)
        self._read(self.window)
        while self._size() != (wide, high) and time.monotonic() < end:
            time.sleep(0.2)
            self._read(self.window)
        if self._size() != (wide, high):
            raise RuntimeError(f"Paint made the canvas {self._size()} and not {(wide, high)}")

    def _find_canvas(self) -> bool:
        """Exactly where the canvas is on the screen. Windows' own numbers can be one off. False if there is something on it."""
        (left, top, *_), (wide, high) = self._part("image")[1], self._size()
        self._park()
        time.sleep(0.15)
        white = np.asarray(self.desktop.grab().crop((left - 3, top - 3, left + wide + 4, top + high + 4))).min(2) == 255
        x, y = int(white[high // 2].argmax()), int(white[:, wide // 2].argmax())
        self.canvas = left - 3 + x, top - 3 + y, wide, high
        # Around it there is something else. If not, that is still the canvas as it was before, and a larger one.
        beside = white[high // 2, :x].size and white[:y, wide // 2].size and not white[high // 2, x + wide + 1:].any() and not white[y + high + 1:, wide // 2].any()
        return x < 7 and y < 7 and bool(beside and white[y:y + high - 1, x:x + wide - 1].all())

    # ---- the mouse -----------------------------------------------------------
    def _to(self, x: int, y: int):
        left, top, wide, high = self._screens
        return _Input(0, _Mouse(-(-(x - left) * 65536 // wide), -(-(y - top) * 65536 // high), 0, MOVE, 0, 0))

    def _send(self, events: list, at: tuple[int, int] | None = None) -> None:
        """at: where the mouse is after that."""
        self.desktop.last_action = time.monotonic()
        self._at = at or self._at
        if self._user.SendInput(len(events), (_Input * len(events))(*events), ctypes.sizeof(_Input)) != len(events):
            raise RuntimeError("Windows didn't take the movements of the mouse")

    def _mine(self) -> None:
        """Is the mouse where it was left, and Paint under it?"""
        self.ok()
        place = wintypes.POINT()
        for again in (True, False):
            self._user.GetCursorPos(ctypes.byref(place))
            if not self._at or abs(place.x - self._at[0]) + abs(place.y - self._at[1]) <= GRABBED:
                return
            if again:
                time.sleep(0.05)
        print(f"paint: the mouse was left at {self._at} and is at {(place.x, place.y)}")
        self._at = None
        raise InterruptedError("the user took the mouse, so the drawing stopped there. Do nothing more until they ask")

    def _clear_way(self, x: int, y: int) -> None:
        """Something can pop up over Paint. It gets a few seconds to go away again."""
        self.desktop._make_way()
        end = time.monotonic() + COVERED_SECONDS
        while (there := self.desktop._window_at(x, y)) != self.window and self.desktop._program(there) != PAINT:
            self.ok()
            if time.monotonic() > end:
                title = next((t for h, t in self.desktop.windows() if h == there), "") or "another window"
                raise RuntimeError(f"“{title}” lies over Paint, so the drawing stopped there")
            time.sleep(0.2)

    def click(self, x: int, y: int) -> None:
        self._mine()
        self._clear_way(x, y)
        self._send([self._to(x, y)], (x, y))
        time.sleep(0.03)
        self._send([_press(DOWN)])
        time.sleep(0.02)
        self._send([_press(UP)])

    def _park(self) -> None:
        """Off the canvas, where Paint would show the pen."""
        left, _, right, bottom = self.desktop._box(self.window)
        at = (left + right) // 2, bottom - 20
        self._send([self._to(*at)], at)

    def _spot(self, x: int, y: int) -> tuple[int, int, int]:
        """The colour of one spot of the screen."""
        shot = self.desktop._mss().grab({"left": x, "top": y, "width": 1, "height": 1})
        return shot.pixel(0, 0)

    # ---- the tools -------------------------------------------------------------
    def take(self, tool: str) -> None:
        if self._tool == tool:
            return
        left, top, right, bottom = self._part(*{"Pencil": ("PencilTool", "Pencil")}.get(tool, (tool,)))[1]
        self.click((left + right) // 2, (top + bottom) // 2)
        time.sleep(0.3)
        self._tool = tool
        if tool == "Pencil":
            self._pen = None
            self._read(self.window)  # only now there is a slider for its size
            self._slide("slider Opacity", 100)

    def pen(self, wide: int) -> None:
        self.take("Pencil")
        if wide != self._pen:
            self._slide("slider Size", wide - 1)  # it says 1 and draws 2
            time.sleep(0.08)
            self._pen = wide

    def _place(self, of: tuple[int, int]) -> tuple[int, int]:
        left, top, right, bottom = self._inside
        return round((left + right) / 2 + of[0] * self.scale), round((top + bottom) / 2 + of[1] * self.scale)

    @property
    def _inside(self) -> tuple[int, int, int, int]:
        """Paint's window without its title."""
        left, top, right, bottom = self.desktop._box(self.window)
        title = self._parts.get("TitleBar")
        return left, title[1][3] if title else top + 30, right, bottom

    def _asks_colour(self) -> bool:
        button, dark = self._spot(*self._place(BUTTON)), self._spot(*self._place(DARK))
        return button[2] > 200 and button[0] < 160 and max(dark) < 80

    def colour(self, rgb: tuple[int, int, int]) -> None:
        if rgb == self._colour:
            return
        left, top, right, bottom = self._part("Edit colors", "Edit colours")[1]
        for again in (True, False):
            self.click((left + right) // 2, (top + bottom) // 2)
            if self._until(self._asks_colour, ANSWERS_SECONDS / 2):
                break
            if not again:
                raise RuntimeError("Paint's colour window didn't open")
        self.click(*self._place(NUMBER))
        time.sleep(0.04)
        self.desktop.press("ctrl+a")
        self.desktop.type("#%02X%02X%02X" % rgb)
        right_one = self._until(lambda: sum(abs(a - b) for a, b in zip(self._spot(*self._place(SHOWN)), rgb)) < 9, ANSWERS_SECONDS / 2)
        self.desktop.press("enter" if right_one else "esc")
        if not self._until(lambda: not self._asks_colour(), ANSWERS_SECONDS):
            raise RuntimeError("Paint's colour window didn't close")
        if not right_one:
            raise RuntimeError("Paint didn't take the colour")
        time.sleep(0.05)
        self._colour = rgb

    def _until(self, true: Callable[[], bool], seconds: float) -> bool:
        end = time.monotonic() + seconds
        while not true():
            self.ok()
            if time.monotonic() > end:
                return False
            time.sleep(0.015)
        return True

    def flood(self, rgb: tuple[int, int, int]) -> None:
        """The whole canvas in one colour, as long as there is nothing on it."""
        if rgb == (255, 255, 255):
            return
        self.colour(rgb)
        self.take("Fill")
        x, y, wide, high = self.canvas
        for _ in range(2):  # the colour can come late here too
            self.click(x + wide // 2, y + high // 2)
            if self._until(lambda: self._has((5, 5), rgb), CATCHES_UP_SECONDS):
                return

    @staticmethod
    def _near(one, other) -> bool:
        return sum(abs(int(a) - int(b)) for a, b in zip(one, other)) < 9

    # ---- drawing -----------------------------------------------------------------
    def draw(self, layer: Layer) -> None:
        """All paths of one colour and one pen."""
        if not layer.pen:
            return self.flood(layer.colour)
        new, paths, began = layer.colour != self._colour, layer.paths, time.monotonic()
        if not self._beyond:
            self._moved()
        self.colour(layer.colour)
        self.spent["colours"] += time.monotonic() - began
        self.pen(layer.pen)
        if new:
            paths = self._first(paths, layer.colour)
        shows = self._shows([path[::-1] for path in reversed(paths)], layer.colour)
        self._paths(paths)
        self._park()
        if shows:  # before anything else is set, Paint has to be done with this
            self._until(lambda: self._has(shows[1], layer.colour), CATCHES_UP_SECONDS)
        self._as_large_as_before()
        self.spent["all"] += time.monotonic() - began

    def _first(self, paths: list[Path], rgb: tuple[int, int, int]) -> list[Path]:
        """Draw until the new colour shows, and say what is left. When the laptop is busy, Paint takes the colour a moment late, and the first strokes come out in the old one."""
        if not (shows := self._shows(paths, rgb)):
            return paths
        first, rest = paths[:shows[0] + 1], paths[shows[0] + 1:]
        for seconds in LATE_SECONDS:
            self._paths(first)
            self._park()
            if self._until(lambda: self._has(shows[1], rgb), seconds):
                break
            self.late += 1
        return rest  # if it never did, the comparison at the end puts it right

    def _shows(self, paths: list[Path], rgb: tuple[int, int, int]) -> tuple[int, tuple[int, int]] | None:
        """The first of these paths that changes the picture, and a place where it does. The outermost line can look blurred on the screen, so that says nothing."""
        other = np.abs(self._now().astype(np.int16) - np.array(rgb, np.int16)).sum(2) >= 9
        other[-2:], other[:, -2:] = False, False
        return next(((number, (x, y)) for number, path in enumerate(paths) for x, y in path if other[y, x]), None)

    def _has(self, place: tuple[int, int], rgb: tuple[int, int, int]) -> bool:
        return self._near(self._spot(self.canvas[0] + place[0], self.canvas[1] + place[1]), rgb)

    def _now(self) -> np.ndarray:
        """The canvas on the screen, at once."""
        x, y, wide, high = self.canvas
        shot = self.desktop._mss().grab({"left": x, "top": y, "width": wide, "height": high})
        return np.frombuffer(shot.bgra, np.uint8).reshape(high, wide, 4)[..., 2::-1]

    def _clear_of_edge(self, path: Path) -> list[Path]:
        """Paint's canvas can be pulled larger or smaller in the middle of each side and at its corners, and also elsewhere at the right and lower edge.
        So a stroke that would do it begins further in, goes to its beginning first, and then all the way."""
        *_, wide, high = self.canvas
        deep, corner, middle = round(10 * self.scale), round(25 * self.scale), round(60 * self.scale)
        across, down = len({x for x, _ in path}) > 1, len({y for _, y in path}) > 1

        def pulls(x: int, y: int) -> bool:
            if (across or down) and min(x, wide - 1 - x) < corner and min(y, high - 1 - y) < corner and (min(x, wide - 1 - x) < deep or min(y, high - 1 - y) < deep):
                return True
            return (across and (x >= wide - deep or x < deep and abs(y - high // 2) < middle)
                    or down and (y >= high - deep or y < deep and abs(x - wide // 2) < middle))
        if not pulls(*path[0]):
            return [path]
        if not pulls(*path[-1]):
            return [path[::-1]]
        if away := next((number for number, place in enumerate(path) if not pulls(*place)), 0):
            return [path[away:0:-1] + path]
        for number, ((x0, y0), (x1, y1)) in enumerate(zip(path, path[1:])):
            for part in (0.5, 0.25, 0.75):
                inside = round(x0 + (x1 - x0) * part), round(y0 + (y1 - y0) * part)
                if not pulls(*inside):
                    return [[inside, *path[number::-1], *path[1:]]]
        # All of it lies there. Single dots don't pull at anything.
        places = {(x, y) for (x0, y0), (x1, y1) in zip(path, path[1:]) for x in range(min(x0, x1), max(x0, x1) + 1) for y in range(min(y0, y1), max(y0, y1) + 1)}
        return [[place] for place in sorted(places)]

    def _paths(self, paths: list[Path]) -> None:
        (left, top, *_), events, begins, held, began = self.canvas, [], None, False, time.monotonic()
        paths = [part for path in paths for part in self._clear_of_edge(path)]
        try:
            for path in paths:
                for number, (x, y) in enumerate(path, 1):
                    at = left + x, top + y
                    if not events:
                        begins = at if number == 1 else None
                    events.append(self._to(*at))
                    if number == 1:
                        events.append(_press(DOWN))
                    if number == len(path):
                        events.append(_press(UP))
                    if len(events) >= AT_ONCE or path is paths[-1] and number == len(path):
                        self._mine()
                        if begins:
                            self._clear_way(*begins)
                        held = number < len(path)
                        self._send(events, at)
                        events = []
        finally:
            if held:
                self._send([_press(UP)])
            self.spent["strokes"] += time.monotonic() - began

    def _moved(self) -> bool:
        """Whether it can be that the canvas isn't where it was. That is seen at once, while asking Paint for its size takes long. Paint keeps the canvas in the middle, so its edges move."""
        x, y, wide, high = self.canvas
        there = [self._spot(x + a, y + b) for a, b in ((wide + 3, high // 4), (wide // 4, high + 3))]
        now = there + [self._spot(x + a, y + b) for a, b in ((wide - 4, high // 4), (wide // 4, high - 4))]
        if not self._beyond:
            self._beyond = there
        return now[:2] != self._beyond or now[2] == self._beyond[0] or now[3] == self._beyond[1]

    def _as_large_as_before(self, all_of_it: bool = False) -> None:
        """If a stroke has pulled at the edge after all, everything that comes next would miss the canvas."""
        *_, wide, high = self.canvas
        if not all_of_it and not self._moved():
            return
        if (now := self._size()) == (wide, high):
            return
        self.pulled += 1
        self.lost = self.lost or now[0] < wide or now[1] < high
        print(f"paint: a stroke made the canvas {now} instead of {(wide, high)}")
        self._resize(wide, high)
        self._repaint()
        self._park()
        time.sleep(0.25)

    def anew(self) -> None:
        """An empty canvas again, to draw all of it once more."""
        if not self.wipe():
            raise RuntimeError("Paint doesn't answer")
        time.sleep(0.3)
        self.lost, self._tool = False, ""  # to select all, Paint has put the pen away

    def look(self) -> np.ndarray:
        """What is on the canvas now."""
        self._mine()
        self._park()
        time.sleep(0.25)
        self._as_large_as_before(True)
        x, y, wide, high = self.canvas
        return np.asarray(self.desktop.grab().crop((x, y, x + wide, y + high)))

    def wipe(self) -> bool:
        """Take the whole drawing away again."""
        if not self.desktop.still_open(self.window) or self.desktop.frozen(self.window):
            return False
        self._front(self.window)
        self.desktop.press("ctrl+a")
        self.desktop.press("delete")
        return True
