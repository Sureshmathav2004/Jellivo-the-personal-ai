"""Jellivo draws in Paint: a picture that is on the screen, or one of its own. What takes much memory (strokes, NumPy) is loaded with the first drawing."""

from __future__ import annotations

import asyncio
import base64
import re
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Callable

from PIL import Image, ImageOps

from . import heed, workload
from .desktop import BROWSERS, PAINT, plain

if TYPE_CHECKING:
    import numpy as np

    from . import strokes

SECONDS, QUICK_SECONDS = 240, 70  # a drawing should take no longer than this
OWN = 960, 600  # the canvas for a drawing of its own
VIEWERS = {"photos.exe", "microsoft.photos.exe", "photosapp.exe", "acrobat.exe", "winword.exe", "powerpnt.exe", "claude.exe", "whatsapp.root.exe"}  # besides browsers: what can show a picture
LARGEST, MOST_SPOTS = (1152, 680), 620_000  # of the canvas: what fits into Paint's window, and how many spots it may have
ENOUGH_SECONDS = 300  # after that, small mistakes stay: nobody waits longer for a few dots
STROKE_SECONDS = 0.02  # for one stroke that puts something right, as long as Paint is as fast as when it was measured
SURE_SECONDS = 15  # after that it shows how fast this Paint is today
AFRESH = 2  # how often a drawing begins again
FAINT = 32  # of 255: what has less contrast than this is hardly a picture
STEADY_SECONDS = 0.6  # a picture that looks the same after this long has been drawn
PICTURE_SECONDS = 8  # how long to wait until a window says where its pictures are
FAILED_BELOW = 0.85  # what is less like the picture than this is no drawing of it
REPAIRS, NOT_WORTH_IT = (2500, 1000), 0.0005  # how many strokes to put right what went wrong, at first and once more, and the share of spots that nobody sees
NOT_YET = "nothing is in Paint yet"
SHAPE = re.compile(r"<(?:\w+:)?(?:rect|circle|ellipse|line|polyline|polygon|path|text)\b")
COPY_IT = "they speak of a picture that is there already. copy_picture takes it as it is, exactly, so use that. Only if they really want something new, call draw again"
SKETCH = ("the picture shows how your drawing would look, with {parts} shapes. Look at it as a strict illustrator does: can everything be recognised at once, is it in proportion, "
          "does it stand where it belongs, does it fill the space, and is there light, shadow and detail? Put right what isn't, add what is missing until it has about 40 to 90 shapes, and call draw again "
          "with the whole new SVG. Then it is drawn. Say nothing in between")


@dataclass
class Drawn:
    like: float  # how near it is to the picture, from 0 to 1
    seconds: float
    colours: int
    places: int


def carry_out(easel, plan: strokes.Plan, tell: Callable[[float], None] = lambda part: None) -> Drawn:
    """Draw it, then look at what is really there and put right what isn't as it should be."""
    import numpy as np

    from . import strokes

    began, whole, behind = time.monotonic(), plan.seconds, 0.0
    at, afresh, pace, last = 0, 0, 1.0, began
    cost = [strokes.Plan([layer], plan.colours, plan.wanted, plan.picture).seconds for layer in plan.layers]
    hurry = False
    while at < len(plan.layers):
        layer = plan.layers[at]
        if hurry and layer.pen == 1:  # what is left out is seen at the end, and what matters most of it is put right
            at += 1
            continue
        easel.draw(layer)
        if easel.lost:  # part of the drawing is gone
            if afresh == AFRESH:
                raise RuntimeError("the edge of Paint's canvas was pulled again and again, so the drawing failed. Tell them that honestly")
            easel.anew()
            at, behind, afresh, last = 0, 0.0, afresh + 1, time.monotonic()
            continue
        behind += cost[at]
        at += 1
        if (gone := time.monotonic() - last) > SURE_SECONDS:
            pace = gone / behind
            hurry = hurry or time.monotonic() - began + pace * sum(cost[at:]) > SECONDS
        tell(min(0.97, behind / whole))
    before = 1.0
    for most in REPAIRS:
        if (left := ENOUGH_SECONDS - (time.monotonic() - began)) <= 0:
            break
        most = min(most, int(left / pace / STROKE_SECONDS))
        seen = np.array(easel.look())
        seen[-1], seen[:, -1] = plan.goal[-1], plan.goal[:, -1]  # the outermost line can look blurred on the screen
        wrong = np.abs(seen.astype(np.int32) - plan.goal.astype(np.int32)).sum(2) > 60
        if wrong.mean() < NOT_WORTH_IT or wrong.mean() > before / 2 or not (layers := strokes.repair(plan, seen, most)):
            break
        before = wrong.mean()
        for layer in layers:
            easel.draw(layer)
    tell(1.0)
    print(f"paint: {time.monotonic() - began:.0f} s, {pace:.1f} times as long as thought{', left out small strokes' if hurry else ''}", getattr(easel, "spent", ""))
    return Drawn(strokes.likeness(easel.look(), plan.picture), time.monotonic() - began, len(plan.colours), plan.places)


def fitted(picture: Image.Image, size: tuple[int, int]) -> Image.Image:
    """The canvas can be a dot smaller than the picture. Then that goes, instead of blurring all of it."""
    near = all(0 <= was - now <= 2 for was, now in zip(picture.size, size))
    return picture.crop((0, 0, *size)) if near else picture.resize(size, Image.Resampling.LANCZOS)


def sized(picture: Image.Image) -> Image.Image:
    """As large as it is on the screen if that fits into Paint's window, and not too small."""
    wide, high = picture.size
    by = min(LARGEST[0] / wide, LARGEST[1] / high, (MOST_SPOTS / wide / high) ** 0.5)
    if by >= 1:  # it fits: only make it larger if it is tiny
        by = min(by, max(1.0, 480 / max(wide, high)))
    size = max(1, round(wide * by)), max(1, round(high * by))
    return picture if size == picture.size else picture.resize(size, Image.Resampling.LANCZOS)


class Drawing:
    """The part of the tools that draws."""

    drawing_now: tuple[str, float] | None = None  # what is being drawn, and how much of it is there
    _sketched = _doubted = -1  # the request in which Claude has seen its own drawing before it was drawn, and in which it was asked whether it shouldn't copy a picture instead

    def easel(self):
        """Paint. Another one in the tests."""
        from .easel import Easel

        return Easel(self.desktop, self.check)

    async def do_copy_picture(self, window: str = "", which: str = "", file: str = "", left: int | None = None, top: int | None = None, right: int | None = None, bottom: int | None = None,
                              quick: bool = False) -> dict:
        self._wants_one()
        d, job = self.desktop, self.desktop.at_work
        await self.hands(d.come_out)  # it takes your mouse, so it can't be done behind your window
        if file:
            name, picture = await self.hands(self._from_file, file)
        else:
            corners = (left, top, right, bottom)
            if window:
                await self.hands(d.switch_to, window)
            elif job and await self.hands(d.still_open, job):  # the picture that Claude has seen is in there
                await self.hands(d._to_front, job, "the window with the picture")
            elif None in corners:
                await self.hands(self._behind_paint)
            await asyncio.sleep(0.4)
            name, box = await self.hands(self._find_picture, which) if None in corners else ("the picture", self._snapped(corners))
            await self.hands(self._uncovered, box)
            picture, end = None, time.monotonic() + PICTURE_SECONDS
            while True:  # until it no longer changes: Chrome says that a picture is there before it has drawn it
                shot = await asyncio.get_running_loop().run_in_executor(d.eyes, d.picture)
                before, picture = picture, shot.crop(tuple(v - d.bounds[side] for v, side in zip(box, ("left", "top") * 2)))
                empty = all(high - low < FAINT for low, high in picture.convert("RGB").getextrema())  # on a page that isn't drawn yet, Windows' dark background shines through
                if before and before.tobytes() == picture.tobytes() and not empty:
                    break
                if time.monotonic() > end:
                    if empty:
                        raise LookupError("there is only one colour in that place, no picture. The page may not be drawn yet. Look at the screen, and try once more")
                    break
                await asyncio.sleep(STEADY_SECONDS)
        if len(picture.getcolors(4) or range(9)) < 2:
            raise LookupError("there is only one colour in that place, no picture. Look at the screen, and say which window or file it is in")
        return await self._draw(picture, name, quick)

    async def do_draw(self, what: str, svg: str, quick: bool = False) -> dict:
        from . import strokes

        self._wants_one()
        if workload.a_picture_is_there(self.said) and self._doubted != self.request:
            self._doubted = self.request
            return {"result": NOT_YET, "first": COPY_IT}
        try:
            picture = await asyncio.to_thread(strokes.drawn, svg, OWN)
        except Exception as error:
            raise ValueError(f"this SVG can't be read: {error}. Write it again, with plain shapes and paths") from None
        if len(picture.getcolors(4) or range(9)) < 2:
            raise ValueError("there is nothing to see in this SVG. Write it again, with shapes that have a fill")
        if self.take_picture and not quick and self._sketched != self.request:
            self._sketched = self.request
            self.picture = base64.b64encode(self.desktop.jpeg(picture, OWN[0], 85)).decode(), self.picture[1] if self.picture else picture
            return {"result": NOT_YET, "first": SKETCH.format(parts=len(SHAPE.findall(svg))), "picture": "{} x {} pixels".format(*OWN)}
        return await self._draw(picture, what, quick)

    def _wants_one(self) -> None:
        """A drawing takes minutes and the mouse, so half a word that was picked up mustn't start one."""
        lately = self.memory.recent(8)
        words = [self.said, *self.sayings, *[t for who, t in lately if who == "user"][-3:], *[t for who, t in lately if who != "user" and t.rstrip().endswith("?")][-1:]]
        if any(words) and not heed.DRAWN.search(" ".join(words)):
            raise PermissionError("they haven't spoken of a drawing. Ask them in a few words whether they want one, and do nothing until they answer")

    async def _draw(self, picture: Image.Image, what: str, quick: bool) -> dict:
        self.drawing_now = what, 0.0
        try:
            return await self._drawn(picture, what, quick)
        finally:
            self.drawing_now = None

    async def _drawn(self, picture: Image.Image, what: str, quick: bool) -> dict:
        from . import strokes

        await self.hands(self.desktop.come_out)
        loop, easel, picture = asyncio.get_running_loop(), await self.hands(self.easel), sized(picture.convert("RGB"))
        tell = lambda text: loop.call_soon_threadsafe(self.notify, {"t": "status", "state": "working", "detail": text})
        tell("Getting Paint ready")
        size = await self.hands(easel.open, *picture.size)
        plan = await asyncio.to_thread(strokes.within, fitted(picture, size), QUICK_SECONDS if quick else SECONDS)
        self.did(f"drew {what} in Paint", self._simply("the canvas is empty again", easel.wipe))
        self.acted += 1

        def going(part: float) -> None:
            self.drawing_now = what, part
            tell(f"Drawing with the mouse, {part:.0%} done")
        done = await self.hands(carry_out, easel, plan, going)
        near = 100 * done.like
        if done.like < FAILED_BELOW:
            raise RuntimeError(f"it didn't work: what is in Paint is only {near:.0f} percent like the picture. Tell them honestly that the drawing failed, and don't try it again by yourself")
        return {"result": f"drawn in Paint in {done.seconds:.0f} seconds with {done.colours} colours. The colours are on average {near:.1f} percent right" + (
                    ". Say in a few words that it is done. Don't call it rough" if near > 95 else ". Say in a few words that it is done, and that some of it is simpler than in the picture"),
                "saved": "no"}

    def _from_file(self, path: str) -> tuple[str, Image.Image]:
        where = self.desktop.known_file(path)
        try:
            with Image.open(where) as picture:
                picture.draft("RGB", (2 * LARGEST[0], 2 * LARGEST[1]))
                return where.name, on_white(ImageOps.exif_transpose(picture))
        except (OSError, ValueError, Image.DecompressionBombError):
            raise ValueError(f"{where.name} isn't a picture that can be opened") from None

    def _behind_paint(self) -> None:
        """If Paint is in front already, the picture is in the window behind it."""
        d, front = self.desktop, self.desktop.window()
        if front.process != PAINT and front.title != d.own_title:
            return
        for handle, title in d.windows():
            if title != d.own_title and d._program(handle) in BROWSERS | VIEWERS and not d.minimised(handle):
                return d._to_front(handle, title)
        raise LookupError("no other window with a picture is open. Ask them where the picture is, or open it first")

    def _uncovered(self, box: tuple[int, int, int, int]) -> None:
        """Another window can lie over the picture. It gets a moment to go away, else that would be drawn."""
        d, (left, top, right, bottom) = self.desktop, box
        front, spots = d.window().handle, [(left + (right - left) * i // 6, top + (bottom - top) * j // 6) for i in (1, 3, 5) for j in (1, 3, 5)]
        for wait in (0.3, 1, 1.5, 0):
            d._make_way()
            over = next((h for h in (d._window_at(*spot) for spot in spots) if h not in (front, 0)), 0)
            if not over:
                return
            time.sleep(wait)
        title = next((t for h, t in d.windows() if h == over), "") or d._program(over) or "another window"
        raise RuntimeError(f"“{title}” lies over the picture. Move or close it, or ask them to, then call this again")

    def _find_picture(self, which: str) -> tuple[str, tuple[int, int, int, int]]:
        """The picture that is meant, in the window in front: the one with such a name, else the largest."""
        d = self.desktop
        end = time.monotonic() + PICTURE_SECONDS
        while not (there := d.pictures(d.window().handle)) and time.monotonic() < end:  # Chrome tells late what is on a new page
            self.check()
            time.sleep(0.3)
        if not there:
            raise LookupError("this window doesn't say where its pictures are. Look at the screen, and call this again with the corners of the picture: left, top, right and bottom")
        named = [p for p in there if which and plain(which) in plain(p.name)]
        if not named and which:
            alike = lambda p: SequenceMatcher(None, plain(which), plain(p.name)).ratio()
            named = [p for p in [max(there, key=alike)] if alike(p) > 0.6]
        chosen = (named or there)[0]
        return chosen.name[:80] or "the picture", chosen.box

    def _snapped(self, corners: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        """The corners that Claude has read off the picture, moved to the edges of what is really there."""
        d, b, (wide, high) = self.desktop, self.desktop.bounds, self.scale
        (x0, y0), (x1, y1) = d.point(corners[0] / wide, corners[1] / high), d.point(corners[2] / wide, corners[3] / high)
        if x1 - x0 < 40 or y1 - y0 < 40:
            raise ValueError("these corners don't make a picture. Look at the screen, and give the left, top, right and bottom edge of it")
        return tuple(v + b[side] for v, side in zip(edges(d.grab(), (x0 - b["left"], y0 - b["top"], x1 - b["left"], y1 - b["top"])), ("left", "top") * 2))


def on_white(picture: Image.Image) -> Image.Image:
    """Paper is white, also where a picture is see-through."""
    if picture.mode in ("RGBA", "LA", "PA") or "transparency" in picture.info:
        picture = picture.convert("RGBA")
        return Image.alpha_composite(Image.new("RGBA", picture.size, "white"), picture).convert("RGB")
    return picture.convert("RGB")


def edges(screen: Image.Image, box: tuple[int, int, int, int], reach: int = 14) -> tuple[int, int, int, int]:
    """Where a picture really begins and ends: the strongest straight edge near each side."""
    import numpy as np

    seen, (x0, y0, x1, y1) = np.asarray(screen).astype(np.int32), box

    def best(steps: np.ndarray, at: int, end: int) -> int:
        """steps: how much each line differs from the one before."""
        low, high = max(1, at - reach), min(end - 1, at + reach)
        near = steps[low:high + 1]
        strongest = int(near.argmax()) + low if len(near) else at
        return strongest if len(near) and near.max() > 12 else min(max(at, 0), end)
    across = np.abs(np.diff(seen[max(0, y0):y1], axis=1, prepend=seen[max(0, y0):y1, :1])).sum(2).mean(0)
    down = np.abs(np.diff(seen[:, max(0, x0):x1], axis=0, prepend=seen[:1, max(0, x0):x1])).sum(2).mean(1)
    return best(across, x0, seen.shape[1]), best(down, y0, seen.shape[0]), best(across, x1, seen.shape[1]), best(down, y1, seen.shape[0])
