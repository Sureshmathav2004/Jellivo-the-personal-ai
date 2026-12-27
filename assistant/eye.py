"""The live eye: while Jellivo listens, it keeps an eye on the screen, so that it knows what can be clicked before you have said a word.

It looks at a small copy of the screen about every second. When that has changed and has come to rest, the window in front is read once, on the
laptop. Nothing goes to Claude until you ask for something. A film never comes to rest, so nothing is read there. It sleeps while Jellivo works,
while nobody listens, and when mouse and keyboard haven't been used for a while.
"""

from __future__ import annotations

import asyncio
import time

from .coders import away

EVERY, REST = 0.7, 3  # seconds between two looks, and at least between two readings
QUIET = 1.5  # so long after your last word it doesn't begin to read: a plain command would have to wait for it
STILL = 0.005  # how much of the screen may look different before it has to be read again
GONE = 30  # seconds without mouse, keyboard or voice


class LiveEye:
    def __init__(self, brain):
        self.brain, self.task = brain, None
        self.heard, self.read_at = 0.0, 0.0
        self.last = self.ready = None  # how the screen looked a moment ago, and when it was read
        self.readings = self.skipped = 0  # for tests and the log

    def open(self) -> None:
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self._watch())

    def close(self) -> None:
        if self.task:
            self.task.cancel()
        self.task = self.last = self.ready = None

    def fresh(self) -> bool:
        """Is what was read last, or is being read, still what is on the screen? Then it needn't be read again when you begin to talk."""
        b = self.brain
        return bool(self.ready and self.last and b._glance and self._same(self.ready, self.last))

    def _same(self, one, other) -> bool:
        return self.brain.desktop.difference(one, other) <= STILL

    def _may(self) -> bool:
        b, now = self.brain, time.monotonic()
        return bool(b.eyes_on and not (b.working or b.doing or b.tools.halted or b.tools.numbered or b.tools.pending or b.dictation or b.lesson)
                    and (now - self.heard < GONE or away() < GONE))

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(EVERY)
            try:
                if self._may():
                    await self._look()
                else:
                    self.last = None
            except asyncio.CancelledError:
                raise
            except Exception:  # locked or asleep
                self.last = None

    async def _look(self) -> None:
        b, before = self.brain, self.last
        self.last = await asyncio.get_running_loop().run_in_executor(b.desktop.eyes, lambda: b.desktop.outline(b.desktop.grab()))
        if not before or not self._same(before, self.last):
            return  # it moves
        if b._glance and not b._glance.done() or self.fresh():
            return
        now = time.monotonic()
        if now - self.read_at < REST or now - self.heard < QUIET or not self._may():
            self.skipped += 1
            return
        self.read_at, self.ready = now, self.last
        self.readings += 1
        b._glance = asyncio.create_task(b._look_early())
