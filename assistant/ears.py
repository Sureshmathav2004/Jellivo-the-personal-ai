"""The laptop listens for the iPhone.

Safari doesn't turn speech into text in an app from the Home Screen, and elsewhere it stops now and then without a word.
So the phone's page sends the sound of its microphone, and Chrome on the laptop listens to it, as it does for the laptop itself.
The assistant's window does that. If it is closed, a Chrome without a window does, and goes away again afterwards.
"""

from __future__ import annotations

import asyncio
import collections
import subprocess
from typing import Callable

STAY_SECONDS = 60  # how long the Chrome without a window waits for more
START_SECONDS = 25


class Ears:
    def __init__(self, windows: Callable[[], list]):
        self.windows = windows  # the pages on the laptop that can listen
        self.open_hidden: Callable[[], subprocess.Popen | None] = lambda: None
        self.phone = self.page = self.process = self._later = None
        self.language = ""
        self.straight = False  # the words go from the page straight to the assistant. The phone shows them, and sends them once more for nothing
        self.kept: collections.deque[bytes] = collections.deque(maxlen=250)  # ten seconds, while nobody listens yet

    def lend(self, phone, language: str) -> None:
        self.rest()
        self.straight = False
        self.phone, self.language = phone, language
        self.kept.clear()
        self.find()

    def find(self) -> None:
        """Called again when a page comes or goes."""
        if not self.phone or self.page in self.windows():
            return
        self._cancel()
        if self.page:  # it is gone, and its Chrome with it
            self.close()
        self.page = next(iter(self.windows()), None)
        if self.page:
            self.page.push({"t": "ears", "on": True, "language": self.language})
            while self.kept:
                self.page.push(self.kept.popleft())
        else:
            if not self.process or self.process.poll() is not None:
                self.process = self.open_hidden()
            self._after(START_SECONDS if self.process else 0, self.fail)

    def fail(self) -> None:
        if self.phone:
            self.phone.push({"t": "hearing", "kind": "failed", "text": "The laptop couldn’t start to listen. It needs Chrome for that."})

    def sound(self, packet: bytes) -> None:
        if self.page:
            self.page.push(packet)
        else:
            self.kept.append(packet)

    def rest(self) -> None:
        if self.page:
            self.page.push({"t": "ears", "on": False})
        self.phone = self.page = None
        if self.process:
            self._after(STAY_SECONDS, self.close)

    def close(self) -> None:
        self._cancel()
        if self.process:
            self.process.terminate()
        self.process = None

    def _after(self, seconds: float, do: Callable[[], None]) -> None:
        self._cancel()
        self._later = asyncio.get_running_loop().call_later(seconds, do)

    def _cancel(self) -> None:
        if self._later:
            self._later.cancel()
        self._later = None
