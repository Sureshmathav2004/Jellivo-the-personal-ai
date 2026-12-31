"""Working in an app's window while yours stays in front: in WhatsApp and the Claude app, and in any browser when you go on somewhere else."""

from __future__ import annotations

import asyncio
import re
import time

from .backstage import IN_FRONT_ONLY
from .desktop import BROWSERS, Window

QUIETLY = re.compile(r"\b(?:in|on) (?:the )?background\b|\bbehind my (?:window|work)|\bwithout (?:disturbing|interrupting|bothering) me\b|"
                     r"\bwhile i(?:['’]m| am)? (?:work|keep|carry|go on|write|writing|typing|working|busy)", re.I)
APART = {"write_message", "read_messages", "tell_coder", "send_off", "ask_claude_app", "join_meeting", "leave_meeting", "arrange_windows", "desktops", "pc"}  # these find their window themselves
TAKES_MOUSE = {"copy_picture", "draw", "drag"}  # these can't be done behind your window


SHOW = re.compile(r"\b(?:show|bring (?:it|that|them)|in front|take over|use my mouse)\b", re.I)  # you want to see it


class Behind:
    """The part of the tools that keeps out of your way."""

    async def _reach(self, window: int, name: str) -> tuple[bool, bool]:
        """Can this window be worked in behind yours? And was it minimised? Then it lies behind all others now."""
        d = self.desktop
        if await self.hands(d.frozen, window):
            raise RuntimeError(f"{name} has frozen: it doesn’t answer, so nothing was done there. Tell them. It may come back by itself")
        raised = await self.hands(d.raise_behind, window)  # first of all: a page that is minimised is hidden
        return await self.hands(d.works_behind, window), raised

    async def _back_to(self, yours: Window, window: int) -> None:
        """An app comes to the front when it is opened. You go on where you were."""
        d = self.desktop
        if yours.handle != window == (await self.hands(d.in_front)).handle and await self.hands(d.still_open, yours.handle):
            try:
                await self.hands(d._to_front, yours.handle, yours.title)
            except RuntimeError as error:
                print("back to your window:", error)

    async def _put_behind(self, window: int, target, text: str, *, all: bool = False, end: bool = False) -> None:
        """Write into this field of a window behind yours: over everything that is there, at its end, or where the click puts the cursor."""
        d = self.desktop
        await self.hands(d.click_behind, window, *target.center)
        await asyncio.sleep(0.12)
        if all or end:
            await self.hands(d.mark, target, all)
            await asyncio.sleep(0.05)
        if not text:
            await self.hands(d.key_behind, window, 0x08)  # Backspace
        await self.hands(d.type_behind, window, text, lambda: not self.halted)


class Onward(Behind):
    """A job goes on in its own window when you go to another one, or when you want it in the background from the start."""

    quietly = False  # you said: in the background
    left = ""  # the window in which the last job was done behind yours
    _began = _acted = 0.0  # the request, and its last step
    _place = 0  # the window of that step
    _only_front = 0  # the job's window, when it lies behind yours and can only be used in front
    _may_come = -1  # the request in which it wasn't said that it may take over your screen
    request = 0

    def _may_take_over(self) -> bool:
        """A job in the background never takes your mouse or puts itself in front of you. It asks, and your next words are the answer."""
        return self.request != self._may_come or not self._out_of_the_way()

    def begin_job(self, text: str) -> None:
        self.quietly, self._began, self._acted, self._place = bool(QUIETLY.search(text)), time.monotonic(), time.monotonic(), 0
        self._only_front, self._may_come = 0, -1 if SHOW.search(text) else self.request

    async def end_job(self) -> None:
        d = self.desktop
        if d.at_work:
            loop = asyncio.get_running_loop()
            self.left = (await loop.run_in_executor(d.hands, d.window)).title
            await loop.run_in_executor(d.hands, d.come_out)
        self.quietly, self._place = False, 0

    def _out_of_the_way(self) -> bool:
        """Do you want it in the background, or have you gone on to something else since you asked?"""
        d = self.desktop
        return d.own_pointer and not self._quick and bool(d.at_work or self.quietly or d.moved_on > self._began > 0 and (not d.moved_to or d.moved_to != self._place))

    async def _follow(self, acting: bool = True) -> None:
        """If you have gone to another window since the last step, the job stays in its own, behind yours."""
        d = self.desktop
        if d.at_work:
            if not await self.hands(d.still_open, d.at_work):
                await self.hands(d.come_out)
                raise LookupError("the window in which you were working behind theirs was closed. Look at the screen, or open it again")
            return await self.hands(d.stay_behind)
        if self._only_front and not self._quick:
            if (await self.hands(d.in_front)).handle == self._only_front or not await self.hands(d.still_open, self._only_front):
                self._only_front = 0
            elif acting:
                raise RuntimeError(IN_FRONT_ONLY)
        if not self._place or d.moved_on <= self._acted or self._quick or not d.own_pointer:
            return
        now, place = await self.hands(d.in_front), self._place
        if now.handle in (0, place) or now.title == d.own_title or not await self.hands(d.still_open, place) or await self.hands(d.belongs_to, now.handle, place):
            return
        if await self.hands(d.works_behind, place):
            await self._go_behind(place)
        elif not self._may_take_over():
            self._only_front = place
            if acting:
                raise RuntimeError(IN_FRONT_ONLY)

    async def _go_behind(self, window: int) -> None:
        d = self.desktop
        await self.hands(d.go_behind, window)
        self._front, self._place, self._only_front = await self.hands(d.window), window, 0
        self.notify({"t": "status", "state": "working", "detail": "Going on behind your window"})

    async def _resume(self, window: int) -> None:
        """The job has left its window for something that then didn't come. Without this, its next click would go to yours."""
        if window and not self.desktop.at_work and await self.hands(self.desktop.still_open, window):
            await self._go_behind(window)

    async def _stepped(self, began: float) -> None:
        """Remember where this step was done, unless you left in the meantime."""
        if self.desktop.moved_on <= began:
            self._place, self._acted = (await self.hands(self.desktop.window)).handle, time.monotonic()

    async def _bring_up(self, open_it, *args) -> bool:
        """Open something that comes to the front by itself. You go on where you were, if you are busy elsewhere, and the job goes on in there."""
        d = self.desktop
        if not self._out_of_the_way():
            return await self.act(open_it, *args, patience=6, here=False)
        yours, job, before = await self.hands(d.in_front), d.at_work, {h for h, _ in await self.hands(d.windows)}
        await self.hands(d.come_out)
        changed = await self.act(open_it, *args, patience=6, here=False)
        now, fresh = await self.hands(d.in_front), [h for h, t in await self.hands(d.windows) if h not in before and t != d.own_title]
        new = now.handle if now.handle != yours.handle else next(iter(fresh), 0)
        if new and await self.hands(d.works_behind, new):
            await self._back_to(yours, new)
            await self._go_behind(new)
        elif new and not self._may_take_over():
            await self._back_to(yours, new)
            self._only_front = new
        elif not new:
            await self._resume(job)
        return changed

    async def _open_page(self, url: str, browser: str = "") -> bool:
        """In a new tab of the job's window, or in a window of its own, so that the tabs in front of you stay as they are."""
        d = self.desktop
        if not self._out_of_the_way():
            return await self.act(d.open_url, url, *[False, browser] * bool(browser), patience=6, here=False)
        if d.at_work and not browser and (await self.hands(d.window)).process in BROWSERS and await self.act(d.new_tab_behind, d.at_work, url, patience=6, here=False):
            return True
        return await self._bring_up(d.open_url, url, True, *[browser] * bool(browser))
