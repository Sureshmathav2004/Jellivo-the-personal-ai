"""Jellivo's creature on the desktop: the small jellyfish of light from web/creature.js, so change both.

It is drawn with the lines and gradients that are part of Windows (GDI+): no pictures, no video, and nothing extra to load.
"""

from __future__ import annotations

import ctypes
import math
import random
import sys

RIBBONS, JOINTS, LINK, REACH = 7, 9, 7.4, 118
VIOLET, BLUE, PALE_VIOLET, PALE_BLUE = (150, 108, 255), (47, 155, 255), (205, 170, 255), (120, 210, 255)
MOODS = {  # how it leans, how fast and how far its ribbons sway
    "rest": (0, 2.2, 0.32), "listening": (0.1, 5, 0.42), "thinking": (0, 4.2, 0.5), "working": (0, 3.4, 0.3), "typing": (0.14, 3, 0.22),
    "speaking": (-0.04, 3.2, 0.4), "unsure": (0.36, 2, 0.34), "done": (0, 5, 0.5), "waiting": (0, 0, 0.14), "sleep": (0, 0, 0.12)}
Colour = tuple[int, int, int]


def near(now: float, goal: float, speed: float, time: float) -> float:
    return now + (goal - now) * (1 - math.exp(-speed * time))


class Creature:
    def __init__(self, x: float = 0, y: float = 0):
        self.x, self.y, self.goal, self.look = x, y, (x, y), (0.0, 0.0)
        self.vx = self.vy = self.tilt = self.squash = self.wave = self.loud = self.swirl = self.since = self.stroke = 0.0
        self.time, self.mood, self.sparks = 1.0, "rest", []
        self.ribbons = [[[x + (i - 3) * 11.5, y + 14 + j * LINK] for j in range(JOINTS)] for i in range(RIBBONS)]

    def be(self, mood: str) -> None:
        if mood == self.mood:
            return
        self.mood, self.since = mood, 0.0
        if mood == "done":
            for i in range(14):
                far = 70 + 25 * (i % 3)
                self.spark(math.cos(i * 0.449) * far, math.sin(i * 0.449) * far, 0.9, 34)

    def spark(self, vx: float, vy: float, life: float, away: float = 0) -> None:
        far = math.hypot(vx, vy) or 1
        if len(self.sparks) < 40:
            self.sparks.append([self.x + vx / far * away, self.y + vy / far * away, vx, vy, life, life, len(self.sparks) % 2])

    @property
    def speed(self) -> float:
        return math.hypot(self.vx, self.vy)

    @property
    def still(self) -> bool:
        return self.mood in ("sleep", "waiting") and self.since > 1.6 and self.speed < 2 and not self.sparks

    def put(self, x: float, y: float) -> None:
        """Be there at once, for example when it comes back into view."""
        dx, dy = x - self.x, y - self.y
        self.x, self.y, self.goal, self.vx, self.vy = x, y, (x, y), 0.0, 0.0
        for ribbon in self.ribbons:
            for p in ribbon:
                p[0] += dx
                p[1] += dy

    def step(self, time: float) -> None:
        time = min(time, 0.05)
        self.time += time
        self.since += time
        (lean, pace, sway), awake, t, sin = MOODS[self.mood], self.mood not in ("sleep", "waiting"), self.time, math.sin
        self.wave = near(self.wave, self.loud if self.mood in ("listening", "speaking") else 0, 18 if self.loud > self.wave else 7, time)
        self.swirl = near(self.swirl, self.mood == "thinking", 5, time)
        # It swims: every stroke of the bell pushes it on.
        float_ = sin(t * 1.4) * 4 if awake else 0
        hop = abs(sin(self.since * 5.4)) * 40 * max(0, 1 - self.since / 1.4) if self.mood == "done" else 0
        dx, dy, stroke = self.goal[0] - self.x, self.goal[1] + float_ - hop - self.y, 1 + 0.45 * sin(self.stroke * 2)
        self.vx += (dx * 62 * stroke - self.vx * 13) * time
        self.vy += (dy * 62 * stroke - self.vy * 13) * time
        fast = max(1, self.speed / 2600)
        self.vx, self.vy = self.vx / fast, self.vy / fast
        self.x, self.y, self.stroke = self.x + self.vx * time, self.y + self.vy * time, self.stroke + time * (1.2 + min(9, self.speed / 90))
        self.tilt = near(self.tilt, lean + max(-0.75, min(0.75, self.vx / 900)) + (sin(t * 2) * 0.1 if self.mood == "thinking" else sin(t * 0.8) * 0.05 if awake else 0), 8, time)
        self.squash = near(self.squash, (sin(t * 2.4) * 0.035 if awake else 0.05) + min(0.2, self.speed / 2600) * sin(self.stroke * 2)
                           + self.wave * 0.16 * sin(t * 13) + hop * 0.0015, 16, time)
        if self.speed > 260 and random.random() < time * 34:
            self.spark(-self.vx * 0.05 + (random.random() - 0.5) * 30, -self.vy * 0.05 + 20, 0.6, 20)
        for s in self.sparks:
            s[0], s[1], s[4] = s[0] + s[2] * time, s[1] + s[3] * time, s[4] - time
        self.sparks = [s for s in self.sparks if s[4] > 0]
        cos, si, wide, high = math.cos(self.tilt), sin(self.tilt), 1 + self.squash, 1 - self.squash
        follow = [1 - math.exp(-(30 - j * 1.7) * time) for j in range(JOINTS)]
        for i, ribbon in enumerate(self.ribbons):
            ax, ay, link = (i - 3) * 11.5 * wide, 13 * high, LINK * (0.8 + 0.16 * (i * 2 % 4))
            px, py = self.x + ax * cos - ay * si, self.y + ax * si + ay * cos
            ribbon[0][:] = px, py
            for j in range(1, JOINTS):
                p = ribbon[j]
                bend = ((sway + self.wave * 0.55) * (0.5 + j * 0.09) * sin(t * pace * (1 + self.wave) + i * 0.8 - j * 0.55) + (i - 3) * 0.05
                        - self.tilt * 0.35 + self.swirl * j * 0.16 * sin(t * 2.6 + i * 0.9))
                x, y = p[0] + (px + link * sin(bend) - p[0]) * follow[j], p[1] + (py + link * math.cos(bend) - p[1]) * follow[j]
                far, most = math.hypot(x - px, y - py), link * 1.12
                if far > most:
                    x, y = px + (x - px) * most / far, py + (y - py) * most / far
                p[0], p[1] = px, py = x, y


class Canvas:
    """The few things of GDI+ that the creature needs, on a picture whose pixels Windows can show at once."""

    _lib = None

    @classmethod
    def lib(cls):
        if not cls._lib:
            cls._lib = ctypes.WinDLL("gdiplus") if sys.platform == "win32" else ctypes.CDLL("libgdiplus.so.0")
            start, token = (ctypes.c_uint32 * 6)(1, 0, 0, 0, 0, 0), ctypes.c_size_t()
            cls._lib.GdiplusStartup(ctypes.byref(token), start, None)
        return cls._lib

    def __init__(self, wide: int, high: int, pixels: int):
        self.g, self.size = self.lib(), (wide, high)
        self._image, self._to = ctypes.c_void_p(), ctypes.c_void_p()
        self.g.GdipCreateBitmapFromScan0(wide, high, wide * 4, 0xE200B, ctypes.c_void_p(pixels), ctypes.byref(self._image))  # colours multiplied by how solid they are
        self.g.GdipGetImageGraphicsContext(self._image, ctypes.byref(self._to))
        self.g.GdipSetSmoothingMode(self._to, 4)
        self.g.GdipSetTextRenderingHint(self._to, 4)  # soft edges that also look right on something see-through
        self._path, self._fonts = ctypes.c_void_p(), {}
        self.g.GdipCreatePath(1, ctypes.byref(self._path))

    def close(self) -> None:
        for font, family, format_ in self._fonts.values():
            self.g.GdipDeleteStringFormat(format_)
            self.g.GdipDeleteFont(font)
            self.g.GdipDeleteFontFamily(family)
        self.g.GdipDeletePath(self._path)
        self.g.GdipDeleteGraphics(self._to)
        self.g.GdipDisposeImage(self._image)

    def begin(self, scale: float, x: float, y: float) -> None:
        """Empty, with x, y in the middle from now on."""
        self.g.GdipResetWorldTransform(self._to)
        self.g.GdipGraphicsClear(self._to, 0)
        self._scale(scale, scale)
        self._move(self.size[0] / 2 / scale - x, self.size[1] / 2 / scale - y)

    def flush(self) -> None:
        self.g.GdipFlush(self._to, 1)

    def _move(self, x: float, y: float) -> None:
        self.g.GdipTranslateWorldTransform(self._to, f(x), f(y), 0)

    def _scale(self, x: float, y: float) -> None:
        self.g.GdipScaleWorldTransform(self._to, f(x), f(y), 0)

    def inside(self, x: float, y: float, angle: float, wide: float, high: float):
        """From here to leave(), everything is turned and stretched around this point."""
        state = ctypes.c_uint32()
        self.g.GdipSaveGraphics(self._to, ctypes.byref(state))
        self._move(x, y)
        self.g.GdipRotateWorldTransform(self._to, f(math.degrees(angle)), 0)
        self._scale(wide, high)
        return state

    def leave(self, state) -> None:
        self.g.GdipRestoreGraphics(self._to, state)

    # ---- shapes: each begins with one of these and ends with fill or stroke ------
    def curves(self, start: tuple[float, float], *curves: tuple[float, ...]) -> Canvas:
        """Curves of 6 numbers, or of 4 as a web page has them, or 2 for a straight line."""
        self.g.GdipResetPath(self._path)
        x, y = start
        for c in curves:
            if len(c) == 4:
                c = (x + 2 / 3 * (c[0] - x), y + 2 / 3 * (c[1] - y), c[2] + 2 / 3 * (c[0] - c[2]), c[3] + 2 / 3 * (c[1] - c[3]), c[2], c[3])
            if len(c) == 2:
                self.g.GdipAddPathLine(self._path, *map(f, (x, y, *c)))
            else:
                self.g.GdipAddPathBezier(self._path, *map(f, (x, y, *c)))
            x, y = c[-2:]
        return self

    def oval(self, x: float, y: float, wide: float, high: float) -> Canvas:
        self.g.GdipResetPath(self._path)
        self.g.GdipAddPathEllipse(self._path, f(x - wide), f(y - high), f(2 * wide), f(2 * high))
        return self

    def arc(self, x: float, y: float, r: float, start: float, end: float) -> Canvas:
        self.g.GdipResetPath(self._path)
        self.g.GdipAddPathArc(self._path, f(x - r), f(y - r), f(2 * r), f(2 * r), f(math.degrees(start)), f(math.degrees(end - start)))
        return self

    def corners(self, points: list[tuple[float, float]], round_: bool = False) -> Canvas:
        self.g.GdipResetPath(self._path)
        flat = (ctypes.c_float * (2 * len(points)))(*[v for p in points for v in p])
        if round_:
            self.g.GdipAddPathClosedCurve2(self._path, flat, len(points), f(0.5))
        else:
            self.g.GdipAddPathPolygon(self._path, flat, len(points))
        return self

    def fill(self, colour: Colour, strength: float = 1.0) -> None:
        brush = ctypes.c_void_p()
        self.g.GdipCreateSolidFill(argb(colour, strength), ctypes.byref(brush))
        self._fill(brush)

    def fade(self, start: tuple[float, float], end: tuple[float, float], stops: list[tuple[float, Colour, float]]) -> None:
        """From one point to the other through these colours."""
        brush = ctypes.c_void_p()
        self.g.GdipCreateLineBrush((ctypes.c_float * 2)(*start), (ctypes.c_float * 2)(*end), argb(*stops[0][1:]), argb(*stops[-1][1:]), 3, ctypes.byref(brush))
        if len(stops) > 2:
            self.g.GdipSetLinePresetBlend(brush, (ctypes.c_uint32 * len(stops))(*[argb(c, s) for _, c, s in stops]), (ctypes.c_float * len(stops))(*[at for at, *_ in stops]), len(stops))
        self._fill(brush)

    def _fill(self, brush) -> None:
        if brush:
            self.g.GdipFillPath(self._to, brush, self._path)
            self.g.GdipDeleteBrush(brush)

    def glow(self, x: float, y: float, r: float, colour: Colour, strength: float) -> None:
        self.oval(x, y, r, r)
        brush, count = ctypes.c_void_p(), ctypes.c_int(1)
        self.g.GdipCreatePathGradientFromPath(self._path, ctypes.byref(brush))
        self.g.GdipSetPathGradientCenterColor(brush, argb(colour, strength))
        self.g.GdipSetPathGradientSurroundColorsWithCount(brush, (ctypes.c_uint32 * 1)(argb(colour, 0)), ctypes.byref(count))
        self.g.GdipSetPathGradientBlend(brush, (ctypes.c_float * 3)(0, 0.4, 1), (ctypes.c_float * 3)(0, 0.5, 1), 3)  # from the edge inwards
        self._fill(brush)

    def stroke(self, colour: Colour, thick: float, strength: float = 1.0, dash: tuple[float, float] | None = None) -> None:
        pen = ctypes.c_void_p()
        self.g.GdipCreatePen1(argb(colour, strength), f(thick), 0, ctypes.byref(pen))
        self.g.GdipSetPenLineCap197819(pen, 2, 2, 2)  # round
        self.g.GdipSetPenLineJoin(pen, 2)
        if dash:
            self.g.GdipSetPenDashArray(pen, (ctypes.c_float * 2)(*[max(0.01, d / thick) for d in dash]), 2)
        self.g.GdipDrawPath(self._to, pen, self._path)
        self.g.GdipDeletePen(pen)

    def slab(self, left: float, top: float, right: float, bottom: float, r: float, tip: tuple[float, float] | None = None) -> Canvas:
        """A rectangle with round corners. tip: where a corner of it reaches out to, below or above it."""
        k = r * 0.4477
        over = [(tip[0] - 8, top), tip, (tip[0] + 8, top)] if tip and tip[1] < top else []
        under = [(tip[0] + 8, bottom), tip, (tip[0] - 8, bottom)] if tip and tip[1] > bottom else []
        return self.curves((left + r, top), *over, (right - r, top), (right - k, top, right, top + k, right, top + r), (right, bottom - r), (right, bottom - k, right - k, bottom, right - r, bottom),
                           *under, (left + r, bottom), (left + k, bottom, left, bottom - k, left, bottom - r), (left, top + r), (left, top + k, left + k, top, left + r, top))

    # ---- words: Windows breaks the lines, and finds the letters of other languages in its other fonts --------
    def _font(self, size: float, bold: bool):
        if (size, bold) not in self._fonts:
            font, family, format_ = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
            if self.g.GdipCreateFontFamilyFromName(wide_("Segoe UI Semibold" if bold else "Segoe UI"), None, ctypes.byref(family)):
                self.g.GdipGetGenericFontFamilySansSerif(ctypes.byref(family))
            self.g.GdipCreateFont(family, f(size), 0, 0, ctypes.byref(font))
            self.g.GdipCreateStringFormat(0x2000, 0, ctypes.byref(format_))  # whole lines only
            self.g.GdipSetStringFormatTrimming(format_, 4)  # … after the last word that fits
            self._fonts[size, bold] = font, family, format_
        return self._fonts[size, bold]

    def measure(self, words: str, size: float, wide: float = 2000, high: float = 2000, bold: bool = False) -> tuple[float, float]:
        font, _, format_ = self._font(size, bold)
        needs, letters, lines = (ctypes.c_float * 4)(), ctypes.c_int(), ctypes.c_int()
        self.g.GdipMeasureString(self._to, wide_(words), -1, font, (ctypes.c_float * 4)(0, 0, wide, high), format_, needs, ctypes.byref(letters), ctypes.byref(lines))
        return needs[2], needs[3]

    def write(self, words: str, size: float, left: float, top: float, wide: float, high: float, colour: Colour, strength: float = 1.0, bold: bool = False, middle: bool = False) -> None:
        font, _, format_ = self._font(size, bold)
        self.g.GdipSetStringFormatAlign(format_, middle)
        self.g.GdipSetStringFormatLineAlign(format_, middle)
        brush = ctypes.c_void_p()
        self.g.GdipCreateSolidFill(argb(colour, strength), ctypes.byref(brush))
        self.g.GdipDrawString(self._to, wide_(words), -1, font, (ctypes.c_float * 4)(left, top, wide, high), format_, brush)
        self.g.GdipDeleteBrush(brush)

    def star(self, x: float, y: float, r: float, colour: Colour, strength: float) -> None:
        self.corners([(x + sx * r, y + sy * r) for sx, sy in STAR]).fill(colour, strength)


def wide_(text: str):
    """As Windows wants text: two bytes for each letter, on every machine."""
    return ctypes.c_char_p(text.encode("utf-16-le", "replace") + b"\0\0")


f = ctypes.c_float
STAR = [(math.sin(i * math.pi / 4) * (0.36 if i % 2 else 1), -math.cos(i * math.pi / 4) * (0.36 if i % 2 else 1)) for i in range(8)]


def argb(colour: Colour, strength: float) -> int:
    return max(0, min(255, round(255 * strength))) << 24 | colour[0] << 16 | colour[1] << 8 | colour[2]


def draw(a: Creature, c: Canvas) -> None:
    t, asleep, sin = a.time, a.mood == "sleep", math.sin
    bright = 0.55 if asleep else 1
    c.glow(a.x, a.y, REACH * (0.92 + a.wave * 0.08), (104, 92, 255), (0.36 + 0.2 * a.wave + 0.12 * a.swirl) * bright)
    if a.mood == "listening" or a.wave > 0.05:
        for i in range(3):  # your voice arriving
            far = (t * 0.6 + i / 3) % 1
            c.oval(a.x, a.y, 54 + far * (30 + 32 * min(1, a.wave)), 54 + far * (30 + 32 * min(1, a.wave))).stroke((120, 170, 255), 1.8, (1 - far) * (0.14 + 0.55 * min(1, a.wave * 1.6)))
    _orbit(a, c, False)
    for x, y, _, _, life, whole, blue in a.sparks:
        c.star(x, y, 4.6 * life / whole + 0.6, (120, 200, 255) if blue else PALE_VIOLET, life / whole)
    for i, ribbon in enumerate(a.ribbons):
        c.corners(_tapering(ribbon, 2 if i % 2 else 3), round_=True).fade(ribbon[0], ribbon[-1], [
            (0, BLUE if i % 2 else VIOLET, 0.95 * bright), (1, (120, 220, 255) if i % 2 else (190, 160, 255), 0.35 * bright)])
    state = c.inside(a.x, a.y, a.tilt, 1 + a.squash, 1 - a.squash)
    solid, hem = 0.8 if asleep else 0.96, []
    for i in range(5):
        u = 46 - i * 18.4
        hem.append((u - 9.2, 25 + sin(t * (0 if asleep else 4) + i) * 3, u - 18.4, 14))
    c.curves((-46, 14), (-50, -62, 50, -62, 46, 14), *hem).fade((-42, -48), (42, 28), [(0, (195, 170, 255), solid), (0.48, (124, 92, 255), solid), (1, (47, 155, 255), solid)])
    c.curves((-44.5, 8), (-47, -59, 47, -59, 44.5, 8)).stroke((255, 255, 255), 1.4, 0.38)
    c.glow(0, -26, 24 + 5 * sin(t * 2.4), (255, 240, 255), (0.4 + 0.3 * a.swirl + 0.3 * a.wave) * bright)  # the star that it is named after
    c.star(0, -27, 6.5 + 2 * a.swirl + 2 * a.wave, (255, 255, 255), 0.92 * bright)
    shine = c.inside(-22, -27, -0.7, 1, 1)
    c.oval(0, 0, 10, 5).fill((255, 255, 255), 0.34)
    c.leave(shine)
    _face(a, c)
    c.leave(state)
    _orbit(a, c, True)
    if a.mood == "unsure":
        x, y, seen = a.x + 40, a.y - 62 + sin(t * 3) * 3, min(1, a.since * 3)
        for thick, colour, strength in ((9, (138, 107, 255), 0.25), (4, (217, 204, 255), 1)):
            c.arc(x, y - 6, 7, -2.9, 1.1).stroke(colour, thick, strength * seen)
            c.curves((x + 3.2, y + 0.2), (x, y + 3, x, y + 7)).stroke(colour, thick, strength * seen)
            c.oval(x, y + 14.5, thick / 2, thick / 2).fill(colour, strength * seen)


def _face(a: Creature, c: Canvas) -> None:
    white, dark, t, mood = (255, 255, 255), (29, 20, 70), a.time, a.mood
    far = math.hypot(*a.look) or 1
    close = min(1, far / 40)
    lx, ly = a.look[0] / far * 3 * close, a.look[1] / far * 3.4 * close - (2.6 if mood == "thinking" else 0)
    blink, big = 0.12 if t % 3.7 < 0.14 else 1, 1.12 if mood == "listening" else 1
    for e in (-15, 15):
        if mood == "done":
            c.arc(e, -1, 6, 3.5, 5.9).stroke(white, 3)
        elif mood == "sleep":
            c.arc(e, -6, 6, 0.4, 2.74).stroke(white, 3, 0.9)
        else:
            c.oval(e, -4, 7 * big, 9 * blink * big * (1.16 if mood == "unsure" and e > 0 else 1)).fill(white)
            if blink == 1:
                c.oval(e + lx, -4 + ly, 4, 4).fill(dark)
                c.oval(e + lx + 1.4, -5.6 + ly, 1.3, 1.3).fill(white)
    if mood == "unsure":
        c.oval(0, 10, 2.6, 2.6).stroke(white, 2.2)
    elif mood == "speaking" and a.wave > 0.08:
        c.oval(0, 9, 4.4, 1.4 + 5 * min(1, a.wave)).fill(dark)
        c.stroke(white, 2.2)
    elif mood == "sleep":
        c.curves((-2.5, 9), (2.5, 9)).stroke(white, 2.2, 0.9)
    else:
        c.arc(0, 5, 6 if mood == "done" else 5, 0.4, 2.74).stroke(white, 2.2)


def _orbit(a: Creature, c: Canvas, front: bool) -> None:
    """The sparks that circle it while it thinks."""
    for i in range(6) if a.swirl >= 0.03 else ():
        turn = a.time * 2.4 + i * math.pi / 3
        s = math.sin(turn)
        if (s > 0) == front:
            c.star(a.x + math.cos(turn) * 72, a.y - 4 + s * 22, (3.4 + 1.6 * s) * a.swirl, PALE_BLUE if i % 2 else PALE_VIOLET, 0.55 + 0.4 * s * (1 if front else -0.2))


def _tapering(points: list[list[float]], thick: float) -> list[tuple[float, float]]:
    left, right, last = [], [], len(points) - 1
    for j, (x, y) in enumerate(points):
        (ax, ay), (bx, by) = points[max(0, j - 1)], points[min(last, j + 1)]
        far, w = math.hypot(bx - ax, by - ay) or 1, thick * (1 - 0.72 * j / last)
        nx, ny = (by - ay) / far * w, (bx - ax) / far * w
        left.append((x + nx, y - ny))
        right.append((x - nx, y + ny))
    return left + right[::-1]


RING_SECONDS, RING_PAD = 1.1, 12


def ring(c: Canvas, wide: float, high: float, t: float) -> None:
    """The ring around what Jellivo is clicking, whose middle is 0, 0. t: seconds since it began."""
    seen, drawn = 1 - max(0.0, min(1.0, (t - 0.75) / 0.35)), min(1.0, t / 0.32)
    w, h = wide / 2 + 7, high / 2 + 7
    r = min(14, w, h)
    whole = 4 * (w + h) - 8 * r + 2 * math.pi * r
    c.slab(-w, -h, w, h, r)
    for thick, colour, strength in ((9, (110, 92, 255), 0.28), (3, (143, 123, 255), 1)):
        c.stroke(colour, thick, strength * seen, None if drawn == 1 else (whole * drawn, whole * 2))
