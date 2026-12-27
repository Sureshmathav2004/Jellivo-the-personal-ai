"""“Undo that”: what the last request did, and how to take each part of it back.

A step is only reversed if that can be done exactly. For all others the AI gets the list, looks at the screen and does it itself.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Awaitable, Callable
from urllib.parse import urlsplit

from .desktop import Window

KEPT_SECONDS = 1800
MOST = 60
# Keys that take each other back.
PAIRS = {"ctrl+tab": "ctrl+shift+tab", "ctrl+t": "ctrl+w", "ctrl+w": "ctrl+shift+t", "ctrl+z": "ctrl+y", "alt+left": "alt+right", "ctrl+=": "ctrl+-",
         "cmd+m": "cmd+shift+m", "f11": "f11", "page_up": "page_down"}
PAIRS |= {back: there for there, back in PAIRS.items() if there != "ctrl+t"}
EDITS = {"ctrl+v", "ctrl+x", "delete", "backspace", "ctrl+b", "ctrl+i", "ctrl+u"}  # Ctrl+Z takes these back
SOUNDS = {"play": "pause", "pause": "play", "next": "previous", "previous": "next"}
SCROLLS = {"up": "down", "down": "up", "left": "right", "right": "left"}


@dataclass
class Done:
    what: str  # in words, such as: typed “hello”
    back: Callable[[], Awaitable[str]] | None  # takes it back, and says what is so again. None: that takes a look at the screen
    request: int  # of yours, for which it was done
    when: float
    minor: bool = False  # it only matters if nothing else was done


class CantUndo(RuntimeError):
    pass


class Undoing:
    """The part of the tools that remembers how to take things back."""

    def __init__(self):
        self.done: list[Done] = []
        self.request = 0  # counts what you say
        self._wrote, self._wrote_in, self._wrote_at = "", 0, 0.0  # what is before the cursor, for apps that don't tell. In which window, and since when

    def did(self, what: str, back: Callable[[], Awaitable[str]] | None = None, minor: bool = False) -> None:
        self.done = [*self.done[-MOST:], Done(what, back, self.request, time.monotonic(), minor)]

    def _writes(self, before: str, window: int) -> None:
        self._wrote, self._wrote_in, self._wrote_at = before[-20000:], window, time.monotonic()

    def _still_there(self, window: int) -> bool:
        """Is the cursor still where the last dictated words ended? Nobody has clicked or pressed a key since."""
        return window == self._wrote_in and self._wrote_at >= max(self.desktop.touched, self.desktop.last_action)

    def last_done(self) -> list[Done]:
        """What the last request did that did anything."""
        recent = [d for d in self.done if time.monotonic() - d.when < KEPT_SECONDS]
        last = [d for d in recent if d.request == recent[-1].request] if recent else []
        return [d for d in last if not d.minor] or last

    async def do_undo(self) -> dict:
        steps, self._quick = self.last_done(), False  # it may need a tap on Allow
        self.ways.doubt()
        if not steps:
            raise CantUndo("I have no step of yours on record that could be undone. Look at the screen. If they mean something that was just "
                           "typed or changed there, Ctrl+Z may take it back")
        listed = "; ".join(d.what for d in steps)
        self.done = [d for d in self.done if d.request != steps[0].request]
        if any(d.back is None for d in steps):
            raise CantUndo(f"for their last request you did this, in this order: {listed}. Take it back yourself, the last step first, as far as "
                           "it can be: look at the screen, do the opposite, and check. What can’t be taken back, such as something sent, say so")
        said: list[str] = []
        for step in reversed(steps):
            try:
                said.append(await step.back())
            except InterruptedError:
                raise
            except Exception as error:
                before = f" Taken back already: {'; '.join(said)}." if said else ""
                raise CantUndo(f"for their last request you did this, in this order: {listed}.{before} Now {step.what!r} couldn’t be taken back by "
                               f"itself: {error}. Look at the screen and do the rest yourself, as far as it can be")
        said = [s for s in dict.fromkeys(said) if s]
        said = [s[:1].upper() + s[1:] for s in said]
        return {"result": ". ".join(said) + "." if len(said) <= 3 else "Okay, that’s all undone."}

    # ---- how to take each kind of step back ------------------------------------
    async def _front_again(self, window: int) -> None:
        d = self.desktop
        if (await self.hands(d.window)).handle == window:
            return
        if not await self.hands(d.still_open, window):
            raise CantUndo("its window is closed")
        await self.hands(d._to_front, window, "the window")

    def _untype(self, window: int, text: str, before: str | None):
        async def back() -> str:
            """before: what was in the field, if that was replaced."""
            d = self.desktop
            await self._front_again(window)
            if (await self.hands(d.focused)).get("password"):
                raise CantUndo("the cursor is in a password field now")
            flat = lambda value: re.sub(r"\s", "", value)

            async def reads(right) -> str | None:
                """What is before the cursor. A busy app tells it a moment late."""
                for _ in range(15):
                    if (now := await self.hands(d.before_cursor, len(text) + 20)) is None or right(flat(now)):
                        break
                    await asyncio.sleep(0.08)
                return now

            there = await reads(lambda now: now.endswith(flat(text)))
            if there is None and self._still_there(window) and self._wrote.endswith(text) and not before:
                await self.hands(d.type, rub_out(text), lambda: not self.halted)
                self._writes(self._wrote.removesuffix(text), window)
                return "I took out what I typed"
            if there is None or not flat(there).endswith(flat(text)):
                raise CantUndo("the cursor isn’t right behind that text any more")
            rest = flat(there)[:len(flat(there)) - len(flat(text))]
            await self.hands(d.type, rub_out(text), lambda: not self.halted)
            left = await reads(lambda now: now.endswith(rest) and not now.endswith(rest + flat(text)))
            if left is not None and not flat(left).endswith(rest):
                raise CantUndo("some of the text is left, or too much is gone. Compare")
            if before:
                await self.hands(d.type, before, lambda: not self.halted)
            self._writes(self._wrote.removesuffix(text), window)
            return "I took out what I typed" + " and put back what was there" * bool(before)
        return back

    def _unopen(self, name: str, others: set[int], earlier: int, came: int):
        """others: the windows that were open before. earlier: the one that was in front. came: the one that was, after opening."""
        async def back() -> str:
            d = self.desktop
            if came in others and came != earlier:  # it was open already, and only came to the front
                await self._front_again(earlier)
                return f"I went back from {name}"
            new = [(h, t) for h, t in await self.hands(d.windows) if h not in others and t != d.own_title]
            hits = [h for h, _ in new if h == came] or [h for h, t in new if name.lower() in t.lower()]
            if len(hits) != 1:
                raise CantUndo("it isn’t clear which window that was")
            if not await self.hands(d.close_window, hits[0]):
                return f"{name} wants to know whether to save. That one is up to you"
            return f"I closed {name}"
        return back

    def _unvisit(self, url: str, earlier: Window, address: str, came: Window):
        """earlier, address: the window and the page that were in front before. came: the window with the new tab."""
        async def back() -> str:
            d = self.desktop
            await self._front_again(came.handle)
            now = await self.hands(d.address)
            wanted, here = (urlsplit(u if "://" in u else f"https://{u}").netloc.lower().removeprefix("www.") for u in (url, now))
            if not here or here != wanted:
                raise CantUndo(f"the tab in front isn’t {wanted}")
            if came.handle == earlier.handle and now == address:  # the new tab may be somewhere else, and this one is theirs
                raise CantUndo("the tab in front was open before")
            await self.act(d.press, "ctrl+w")
            return f"I closed the tab with {wanted}"
        return back

    def _unswitch(self, earlier: int, name: str):
        async def back() -> str:
            await self._front_again(earlier)
            return "you’re back in the window from before" if not name else f"you’re back in {name}"
        return back

    def _unpress(self, window: int, keys: str, words: str):
        async def back() -> str:
            await self._front_again(window)
            if keys == "ctrl+z" and await self.hands(self.desktop.in_terminal):
                raise CantUndo("that is a terminal, where Ctrl+Z means something else")
            await self.act(self.desktop.press, keys)
            return words
        return back

    def _unclick(self, window: int, name: str):
        async def back() -> str:
            await self._front_again(window)
            await self.do_click(what=f"set {name} back", name=name)
            return f"I set {name} back"
        return back

    def _simply(self, words: str, function, *args):
        async def back() -> str:
            result = function(*args)
            if hasattr(result, "__await__"):
                result = await result
            if result is False:
                raise CantUndo("it is gone already")
            return words or str(result)
        return back


def rub_out(text: str) -> str:
    """The keys that take this text out. An emoji is one press, though Windows counts it as two letters."""
    return "\b" * len(re.sub(r"[\u200d\ufe0f\u0300-\u036f\U0001f3fb-\U0001f3ff]", "", text))


def how_to_unpress(keys: str) -> tuple[str, str] | None:
    """The keys that take this back, and what to say then. "" if there is nothing to take back."""
    named = {"control": "ctrl", "win": "cmd", "windows": "cmd", "return": "enter", "del": "delete", "pageup": "page_up", "pagedown": "page_down"}
    parts = [named.get(k, k) for k in keys.lower().replace(" ", "").split("+") if k] or ["+"]
    combination = "+".join([*sorted(p for p in parts[:-1]), parts[-1]])
    if back := PAIRS.get(combination):
        return back, {"ctrl+w": "I closed the new tab", "ctrl+shift+t": "the tab is back", "cmd+shift+m": "the windows are back"}.get(back, "I went back")
    if combination in EDITS:
        return "ctrl+z", "I undid that"
    harmless = {"up", "down", "left", "right", "home", "end", "tab", "shift+tab", "esc", "ctrl+a", "ctrl+c", "ctrl+home", "ctrl+end", "ctrl+f", "ctrl+l", "f5"}
    return ("", "") if combination in harmless else None
