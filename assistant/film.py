"""Videos in a browser: filling the screen, and subtitles.

A player hides its buttons a moment after your mouse has stopped. They aren't on the screen then and often not in the list of controls either,
so this moves the mouse over the video first. And it looks whether it worked, because some players have a second button with a similar name.
"""

from __future__ import annotations

import asyncio
import re
import time

from .desktop import BROWSERS, Element

WIDER = re.compile(r"(?!.*\b(?:exit|leave|close|end)\b)(?:.*\b)?full ?-?screen\b.*", re.I)
SUBTITLES = re.compile(r".*\b(?:subtitles?|captions?|cc)\b.*", re.I)
CORNER = re.compile(r"picture[- ]in[- ]picture", re.I)
BIGGER_SECONDS = 1.5  # until the video fills the screen


class Films:
    async def do_full_screen(self, on: bool = True) -> dict:
        d, hands = self.desktop, self.hands
        window = await self._film_window()
        if await hands(d.fills_screen) == on:
            return {"result": "It fills the screen already." if on else "It doesn’t fill the screen."}
        ways = [lambda: self._press_player(window, WIDER), lambda: self._press_player(window, WIDER, True), lambda: self._player_key(window, "f")] if on else [
            lambda: self._player_key(window, "esc"), lambda: self._player_key(window, "f11")]
        for way in ways:
            if await hands(d.fills_screen) == on or await way() and await self._until_it_fills(on):  # it may have taken a while the first time
                self.did("made the video fill the screen" if on else "left the full screen", self._simply("the video is as it was before", self.do_full_screen, not on))
                return {"result": "Full screen." if on else "It’s back to its usual size."}
        raise LookupError("the video doesn't fill the screen: its button wasn't found, and the key F did nothing. Look at the screen" if on else "it still fills the screen. Look at it")

    async def do_subtitles(self, on: bool = True) -> dict:
        window, d = await self._film_window(), self.desktop
        if not (button := await self._player_button(window, SUBTITLES)):
            raise LookupError("this player shows no button for subtitles. It may be inside its settings. Look at the screen")
        if await self.hands(d.ticked, button[0]) == on:
            return {"result": f"Subtitles are {'on' if on else 'off'} already."}
        await self.act(d.click, *button[1], "left", 1, True, button[0])
        now = await self.hands(d.ticked, button[0])
        if now is not None and now != on:
            raise LookupError("the button for subtitles did nothing. This video may have none")
        self.did(f"switched the subtitles {'on' if on else 'off'}", self._simply("the subtitles are as they were before", self.do_subtitles, not on))
        return {"result": f"Subtitles are {'on' if on else 'off'}." if now is not None else "I pressed the button for subtitles."}

    # ---- the player ----------------------------------------------------------------
    async def _film_window(self) -> int:
        """The browser in front, or else the one that was in front last."""
        d = self.desktop
        await self.hands(d.step_aside)
        front = await self.hands(d.window)
        if front.process in BROWSERS and not CORNER.fullmatch(front.title):
            return front.handle
        for handle, title in await self.hands(d.windows):
            if title != d.own_title and not CORNER.fullmatch(title) and await self.hands(d._program, handle) in BROWSERS and not d.minimised(handle):
                await self.act(d._to_front, handle, title, here=False)
                return handle
        raise LookupError("no browser with a video is open")

    async def _player_button(self, window: int, called: re.Pattern, wake: bool = True) -> tuple[Element, tuple[int, int]] | None:
        d, before = self.desktop, None
        for again in (False, True) if wake else (False,):
            if again:
                before = d.mouse.position
                await self.hands(d.over, *await self.hands(d.film_at))
                await asyncio.sleep(0.25)
            found = [e for e in await self.hands(d.read_controls) if e.kind not in ("Words", "Heading", "Text", "Hyperlink") and len(e.name) < 60 and called.fullmatch(e.name)]
            if found:
                best = min(found, key=lambda e: len(e.name))
                return best, await self.hands(d._clickable_point, best)
        if before:
            await self.hands(d.move, *before, 0)
        return None

    async def _press_player(self, window: int, called: re.Pattern, mouse: bool = False) -> bool:
        """mouse: a real click. A page may take the other kind for something that you didn't do yourself."""
        d = self.desktop
        if not (button := await self._player_button(window, called)):
            return False
        try:
            await self.hands(d.click, *button[1], "left", 1, True, button[0], mouse)
        except (LookupError, RuntimeError):  # it was hidden again
            return False
        return True

    async def _player_key(self, window: int, key: str) -> bool:
        d = self.desktop
        field = await self.hands(d.focused)
        if len(key) == 1 and field.get("text_field") and not field.get("whole_page"):  # it would be written there
            return False
        await self.hands(d.press, key)
        return True

    async def _until_it_fills(self, on: bool) -> bool:
        end = time.monotonic() + BIGGER_SECONDS
        while await self.hands(self.desktop.fills_screen) != on:
            if time.monotonic() > end:
                return False
            await asyncio.sleep(0.05)
        self.acted += 1
        return True
