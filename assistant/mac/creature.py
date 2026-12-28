"""The jellyfish on a Mac's desktop, the numbers on the controls and the pointer. How it looks and moves is the same code as on Windows: here is only what puts it on the screen."""

from __future__ import annotations

import io
import math
import threading
import time

import objc
import Quartz
from AppKit import (NSAttributedString, NSBackingStoreBuffered, NSColor, NSEvent, NSFont, NSFontAttributeName, NSForegroundColorAttributeName, NSGraphicsContext, NSImage, NSImageView,
                    NSMutableParagraphStyle, NSPanel, NSParagraphStyleAttributeName, NSProcessInfo, NSScreen, NSView, NSWorkspace)
from Foundation import NSData
from PyObjCTools import AppHelper

from .. import creature, swim
from ..companion import Companion, Places
from ..overlay import STAYS_SECONDS, badges, pointer
from .desktop import corners, listed

BORDERLESS_SILENT = 1 << 7  # a panel that doesn't take the keyboard from the app you are in
EVERYWHERE = 1 << 0 | 1 << 4 | 1 << 8  # on all desktops, also over an app that fills the screen
LEVEL = 25  # above windows and the Dock, below menus
WHOLE_LINES = 1 << 0 | 1 << 5  # lines from the top, and … after the last word that fits
CENTRED = 1
_space = Quartz.CGColorSpaceCreateDeviceRGB()


def screen_height() -> float:
    return NSScreen.screens()[0].frame().size.height


class Canvas:
    """The same few things as the shared Canvas can do, drawn by macOS."""

    def __init__(self, wide: int, high: int, fine: float = 2.0):
        self.size, self.fine = (wide, high), fine
        self.to = Quartz.CGBitmapContextCreate(None, round(wide * fine), round(high * fine), 8, 0, _space, Quartz.kCGImageAlphaPremultipliedLast)
        Quartz.CGContextTranslateCTM(self.to, 0, round(high * fine))
        Quartz.CGContextScaleCTM(self.to, fine, -fine)  # from above, as on Windows
        Quartz.CGContextSaveGState(self.to)
        self.path = Quartz.CGPathCreateMutable()

    def close(self) -> None:
        self.to = None

    def flush(self) -> None:
        pass

    def picture(self):
        return Quartz.CGBitmapContextCreateImage(self.to)

    def begin(self, scale: float, x: float, y: float) -> None:
        Quartz.CGContextRestoreGState(self.to)
        Quartz.CGContextSaveGState(self.to)
        Quartz.CGContextClearRect(self.to, ((0, 0), self.size))
        Quartz.CGContextScaleCTM(self.to, scale, scale)
        Quartz.CGContextTranslateCTM(self.to, self.size[0] / 2 / scale - x, self.size[1] / 2 / scale - y)

    def inside(self, x: float, y: float, angle: float, wide: float, high: float):
        Quartz.CGContextSaveGState(self.to)
        Quartz.CGContextTranslateCTM(self.to, x, y)
        Quartz.CGContextRotateCTM(self.to, angle)
        Quartz.CGContextScaleCTM(self.to, wide, high)

    def leave(self, _state) -> None:
        Quartz.CGContextRestoreGState(self.to)

    # ---- shapes ----------------------------------------------------------------
    def curves(self, start, *curves) -> Canvas:
        self.path = path = Quartz.CGPathCreateMutable()
        Quartz.CGPathMoveToPoint(path, None, *start)
        for c in curves:
            {2: Quartz.CGPathAddLineToPoint, 4: Quartz.CGPathAddQuadCurveToPoint, 6: Quartz.CGPathAddCurveToPoint}[len(c)](path, None, *c)
        return self

    def oval(self, x: float, y: float, wide: float, high: float) -> Canvas:
        self.path = Quartz.CGPathCreateMutable()
        Quartz.CGPathAddEllipseInRect(self.path, None, ((x - wide, y - high), (2 * wide, 2 * high)))
        return self

    def arc(self, x: float, y: float, r: float, start: float, end: float) -> Canvas:
        self.path = Quartz.CGPathCreateMutable()
        Quartz.CGPathAddArc(self.path, None, x, y, r, start, end, False)
        return self

    def corners(self, points, round_: bool = False) -> Canvas:
        self.path = path = Quartz.CGPathCreateMutable()
        Quartz.CGPathMoveToPoint(path, None, *points[0])
        for i in range(len(points)):
            (ax, ay), (bx, by), (cx, cy), (dx, dy) = (points[(i + k) % len(points)] for k in (-1, 0, 1, 2))
            if round_:
                Quartz.CGPathAddCurveToPoint(path, None, bx + (cx - ax) / 6, by + (cy - ay) / 6, cx - (dx - bx) / 6, cy - (dy - by) / 6, cx, cy)
            else:
                Quartz.CGPathAddLineToPoint(path, None, cx, cy)
        Quartz.CGPathCloseSubpath(path)
        return self

    slab, star = creature.Canvas.slab, creature.Canvas.star

    def fill(self, colour, strength: float = 1.0) -> None:
        Quartz.CGContextSetRGBFillColor(self.to, *(v / 255 for v in colour), max(0.0, min(1.0, strength)))
        Quartz.CGContextAddPath(self.to, self.path)
        Quartz.CGContextFillPath(self.to)

    def _through(self, stops, paint) -> None:
        colours = [v for _, colour, strength in stops for v in (*(c / 255 for c in colour), max(0.0, min(1.0, strength)))]
        gradient = Quartz.CGGradientCreateWithColorComponents(_space, colours, [at for at, *_ in stops], len(stops))
        Quartz.CGContextSaveGState(self.to)
        Quartz.CGContextAddPath(self.to, self.path)
        Quartz.CGContextClip(self.to)
        paint(gradient)
        Quartz.CGContextRestoreGState(self.to)

    def fade(self, start, end, stops) -> None:
        self._through(stops, lambda gradient: Quartz.CGContextDrawLinearGradient(self.to, gradient, tuple(start), tuple(end), 3))

    def glow(self, x: float, y: float, r: float, colour, strength: float) -> None:
        self.oval(x, y, r, r)._through([(0, colour, strength), (0.6, colour, strength / 2), (1, colour, 0)], lambda gradient: Quartz.CGContextDrawRadialGradient(self.to, gradient, (x, y), 0, (x, y), r, 0))

    def stroke(self, colour, thick: float, strength: float = 1.0, dash=None) -> None:
        Quartz.CGContextSaveGState(self.to)
        Quartz.CGContextSetRGBStrokeColor(self.to, *(v / 255 for v in colour), max(0.0, min(1.0, strength)))
        Quartz.CGContextSetLineWidth(self.to, thick)
        Quartz.CGContextSetLineCap(self.to, 1)
        Quartz.CGContextSetLineJoin(self.to, 1)
        if dash:
            Quartz.CGContextSetLineDash(self.to, 0, [max(0.01, d) for d in dash], 2)
        Quartz.CGContextAddPath(self.to, self.path)
        Quartz.CGContextStrokePath(self.to)
        Quartz.CGContextRestoreGState(self.to)

    # ---- words --------------------------------------------------------------------
    @staticmethod
    def _text(words: str, size: float, bold: bool, colour=(0, 0, 0), strength: float = 1.0, middle: bool = False):
        lines = NSMutableParagraphStyle.alloc().init()
        lines.setAlignment_(CENTRED if middle else 0)
        return NSAttributedString.alloc().initWithString_attributes_(words, {
            NSFontAttributeName: NSFont.systemFontOfSize_weight_(size, 0.3 if bold else 0.0), NSParagraphStyleAttributeName: lines,
            NSForegroundColorAttributeName: NSColor.colorWithSRGBRed_green_blue_alpha_(*(v / 255 for v in colour), strength)})

    def measure(self, words: str, size: float, wide: float = 2000, high: float = 2000, bold: bool = False) -> tuple[float, float]:
        needs = self._text(words, size, bold).boundingRectWithSize_options_((wide, high), WHOLE_LINES).size
        return math.ceil(needs.width) + 1, math.ceil(needs.height)

    def write(self, words: str, size: float, left: float, top: float, wide: float, high: float, colour, strength: float = 1.0, bold: bool = False, middle: bool = False) -> None:
        text = self._text(words, size, bold, colour, strength, middle)
        if middle:
            needs = self.measure(words, size, wide, high, bold)[1]
            top, high = top + (high - needs) / 2, needs
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithCGContext_flipped_(self.to, True))
        text.drawWithRect_options_(((left, top), (wide, high)), WHOLE_LINES)
        NSGraphicsContext.restoreGraphicsState()


class Touch(NSView):
    """Hears your mouse, and passes it on."""

    listener = None

    def acceptsFirstMouse_(self, _event):
        return True

    def _tell(self, event, what):
        if self.listener:
            self.listener(what, event)

    _tell = objc.python_method(_tell)

    def mouseDown_(self, event):
        self._tell(event, swim.DOWN)

    def mouseDragged_(self, event):
        self._tell(event, swim.MOVED)

    def mouseUp_(self, event):
        self._tell(event, swim.UP)

    def rightMouseUp_(self, event):
        self._tell(event, swim.RIGHT_UP)


def panel(view=None):
    """A see-through window without a frame that clicks go through, and that never takes the keyboard."""
    it = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(((0, 0), (1, 1)), BORDERLESS_SILENT, NSBackingStoreBuffered, False)
    it.setOpaque_(False)
    it.setBackgroundColor_(NSColor.clearColor())
    it.setHasShadow_(False)
    it.setLevel_(LEVEL)
    it.setIgnoresMouseEvents_(True)
    it.setHidesOnDeactivate_(False)
    it.setReleasedWhenClosed_(False)
    it.setCollectionBehavior_(EVERYWHERE)
    it.setSharingType_(0)  # not in pictures of the screen
    if view is not None:
        it.setContentView_(view)
    return it


def on_main(do, *given):
    """In the thread that may touch windows. Waits for it."""
    done, answer = threading.Event(), []

    def run():
        try:
            answer.append(do(*given))
        finally:
            done.set()
    if threading.current_thread() is threading.main_thread():
        return do(*given)
    AppHelper.callAfter(run)
    return answer[0] if done.wait(5) and answer else None


class Sheet:
    """A see-through window with a picture that can change all the time."""

    unseen = True

    def __init__(self, listener=None):
        self.canvas, self.wide, self.high, self.shown, self.through = None, 0, 0, False, True

        def make():
            self.view = Touch.alloc().initWithFrame_(((0, 0), (1, 1)))
            self.view.setWantsLayer_(True)
            self.view.listener = listener
            self.panel = panel(self.view)
        on_main(make)

    def size(self, wide: int, high: int) -> None:
        if (wide, high) != (self.wide, self.high):
            self.canvas, self.wide, self.high = Canvas(wide, high), wide, high

    def empty(self) -> None:
        self.canvas, self.wide, self.high = None, 0, 0

    def show(self, left: float, top: float, solid: int = 255) -> None:
        picture, wide, high, first, self.shown = self.canvas.picture(), self.wide, self.high, not self.shown, True

        def now():
            Quartz.CATransaction.begin()
            Quartz.CATransaction.setDisableActions_(True)
            self.panel.setFrame_display_(((round(left), screen_height() - round(top) - high), (wide, high)), False)
            self.view.layer().setContents_(picture)
            Quartz.CATransaction.commit()
            self.panel.setAlphaValue_(solid / 255)
            if first:
                self.panel.orderFrontRegardless()
        AppHelper.callAfter(now)

    def let_through(self, through: bool) -> None:
        if through != self.through:
            self.through = through
            AppHelper.callAfter(self.panel.setIgnoresMouseEvents_, through)

    def to_top(self) -> None:
        if self.shown:
            AppHelper.callAfter(self.panel.orderFrontRegardless)

    def hide(self) -> None:
        if self.shown:
            self.shown = False
            AppHelper.callAfter(self.panel.orderOut_, None)

    def close(self) -> None:
        self.empty()
        AppHelper.callAfter(self.panel.close)


class Mouse:
    """What the shared code asks Windows about your mouse."""

    def GetAsyncKeyState(self, key: int) -> int:
        return 0x8000 if key in (1, 2) and NSEvent.pressedMouseButtons() & key else 0

    def GetDoubleClickTime(self) -> float:
        return NSEvent.doubleClickInterval() * 1000

    def SetCapture(self, _window) -> None:
        pass  # a view that was pressed keeps the mouse until it is let go

    def ReleaseCapture(self) -> None:
        pass


class Swimmer(swim.Swimmer):
    """The same creature, with the same thoughts. Only its windows, your mouse and the look around are a Mac's."""

    def _leave(self, job) -> None:
        self._jobs.append(job)
        self._woken.set()

    def start(self) -> None:
        self._woken, self._real = threading.Event(), False
        super().start()

    def stop(self) -> None:
        if self._thread:
            super().stop()

    def _mouse(self) -> tuple[int, int]:
        at = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
        return int(at.x), int(at.y)

    def _hears(self, what_to_do):
        """Clicks come in the main thread, and are dealt with in the creature's own."""
        def heard(what: int, event) -> None:
            pressed = event.CGEvent()
            self._real = bool(pressed) and not Quartz.CGEventGetIntegerValueField(pressed, Quartz.kCGEventSourceUnixProcessID)
            self._leave(lambda: what_to_do(what))
        return heard

    def _yours(self) -> bool:
        return self._real

    def _swim(self) -> None:
        self._user32 = Mouse()
        self._it, self._ring, self._card = sheets = Sheet(self._hears(self._on_body)), Sheet(), Sheet(self._hears(self._on_card))
        self._it.window = None
        self._ringed, self.body, self._scratch = None, Companion(scale=self.scale), Canvas(1, 1)
        try:
            self._look_around()
            self.body.settle()
            self._ready.set()
            self.on, last, looked, still = True, time.monotonic(), time.monotonic(), False
            while True:
                with objc.autorelease_pool():
                    while self._jobs:
                        if not (job := self._jobs.popleft()):
                            return
                        job()
                    now = time.monotonic()
                    if now - looked > swim.LOOK_SECONDS:
                        self._look_around()
                        looked = now
                    out = self.body.out
                    if not still or not self.body.still or self._ringed or self._it.shown != self.body.visible:
                        for _ in range(40 if self.calm and not self.grab else 1):  # you have turned moving things off, so it is there at once
                            self.body.step(swim.FRAME if still or self.calm else now - last)
                        still = self.body.still
                        self._draw(now)
                    self._mind_the_mouse()
                    fading = self._draw_card()
                    if out != self.body.out or out != getattr(self, "_told", False):
                        self._told = self.body.out
                        self.gone(self._told)
                    last = now
                rest = max(0.001, now + swim.FRAME - time.monotonic()) if not still or self._ringed else 0.25 if self._it.shown else 1.0
                if self.calm and not self._ringed:
                    rest = max(rest, 0.25)
                if fading or self._minds or self.grab or self.body.bubble.menu:
                    rest = min(rest, 0.033)
                self._woken.wait(rest)
                self._woken.clear()
        finally:
            self.on = False
            self._ready.clear()
            for sheet in sheets:
                sheet.close()

    def _look_around(self) -> None:
        screen = NSScreen.screens()[0]
        whole, free = screen.frame().size, screen.visibleFrame()
        work = free.origin.x, whole.height - free.origin.y - free.size.height, free.origin.x + free.size.width, whole.height - free.origin.y
        self.calm = NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion() or NSProcessInfo.processInfo().isLowPowerModeEnabled()
        home, inside, there = Companion.home(work, self.scale, self._spot), False, [w for w in listed() if not w.get("kCGWindowLayer")]
        if self._orb and (own := next((w for w in there if (w.get("kCGWindowName") or "").split(" - ")[0] == self.title), None)):
            left, _, _, bottom = corners(own)
            x, y = left + self._orb[0], bottom - self._orb[1]
            on_it = lambda w: corners(w)[0] <= x < corners(w)[2] and corners(w)[1] <= y < corners(w)[3]
            if next((w for w in there if on_it(w)), None) is own:  # and nothing covers it there
                home, inside = (x, y), True
        filled = bool(there) and corners(there[0])[:2] == (0, 0) and corners(there[0])[2:] >= (round(whole.width), round(whole.height))
        self.body.look_around(Places(home, inside, work, filled))


class Overlay:
    """The numbers on the controls, and a pointer that shows what is clicked without your mouse."""

    unseen = True

    def __init__(self):
        self._numbers = self._arrow = None
        self._until = 0.0

    def _show(self, name: str, image, left: int, top: int) -> None:
        out = io.BytesIO()
        image.save(out, "PNG")
        if not (it := getattr(self, name)):
            it = panel(NSImageView.alloc().initWithFrame_(((0, 0), (1, 1))))
            setattr(self, name, it)
        picture = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(out.getvalue(), len(out.getvalue())))
        picture.setSize_(image.size)
        it.setFrame_display_(((left, screen_height() - top - image.height), image.size), True)
        it.contentView().setImage_(picture)
        it.orderFrontRegardless()

    def point(self, x: int, y: int, label: str, scale: float) -> None:
        def go():
            self._until = time.monotonic() + STAYS_SECONDS - 0.1
            self._show("_arrow", pointer(label, scale), x, y)
            AppHelper.callLater(STAYS_SECONDS, lambda: self._arrow.orderOut_(None) if time.monotonic() > self._until else None)
        AppHelper.callAfter(go)

    def number(self, left: int, top: int, size: tuple[int, int], marks: list, scale: float) -> None:
        AppHelper.callAfter(self._show, "_numbers", badges(size, marks, scale), left, top)

    def clear(self) -> None:
        AppHelper.callAfter(lambda: self._numbers.orderOut_(None) if self._numbers else None)

