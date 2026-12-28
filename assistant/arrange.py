"""The part of the tools that puts windows side by side and on Windows' other desktops."""

from __future__ import annotations

import asyncio
import time

from . import desks, room
from .desktop import plain

OPENS_SECONDS = 12
LATELY_SECONDS = 180


class Arranging:
    _arranged: tuple = (0.0, [])  # when, and which window went where

    def arranged_lately(self) -> bool:
        return time.monotonic() - self._arranged[0] < LATELY_SECONDS and len(self._arranged[1]) > 1

    async def do_arrange_windows(self, windows: list[dict] | None = None, swap: bool = False) -> dict:
        d = self.desktop
        if swap:
            pairs = await self._both_sides()
        else:
            wanted = [(str(w.get("app", "")).strip(), str(w.get("place", "")).strip().lower()) for w in windows or []]
            if not wanted or any(not app or place not in desks.PLACES for app, place in wanted):
                raise ValueError(f"give each window its app and its place: {', '.join(desks.PLACES)}")
            pairs = await self._those(wanted)
            if len(pairs) == 1 and self.arranged_lately() and pairs[0][0] in (there := {h: (h, n, desks.OTHER_SIDE[p]) for h, n, p in self._arranged[1]}) and len(there) == 2:
                handle, _, place = pairs[0]  # "make Brave right": then what was there goes to the other side
                if there[handle][2] == place:
                    pairs = [w for h, w in there.items() if h != handle] + pairs
        frozen = [name for handle, name, _ in pairs if await self.hands(d.frozen, handle)]
        if frozen:
            raise RuntimeError(f"{' and '.join(frozen)} has frozen and doesn’t answer, so I moved nothing")
        area = await self.hands(desks.free_area, pairs[0][0])
        before = [(handle, await self.hands(desks.where_it_was, handle)) for handle, *_ in pairs]
        self.acted += 1
        odd = []
        for handle, name, place in pairs:
            if said := await self.hands(desks.put, d, handle, place, area):
                odd.append(f"{name} {said}")
        for handle, name, _ in pairs:  # the last one is what you go on with
            await self.hands(d._to_front, handle, name)
        self._arranged = time.monotonic(), pairs

        async def back() -> str:
            for handle, kept in before:
                await self.hands(desks.put_back, handle, kept)
            return "The windows are where they were"
        where = ", ".join(f"{name} {'fills the screen' if place == 'full' else f'is {_on(place)}'}" for _, name, place in pairs)
        self.did(f"arranged the windows: {where}", back)
        return {"result": f"{where}." + (f" But {' and '.join(odd)}." if odd else "")}

    async def _both_sides(self) -> list[tuple[int, str, str]]:
        d = self.desktop
        if self.arranged_lately() and all([await self.hands(d.still_open, handle) for handle, *_ in self._arranged[1]]):
            return [(handle, name, desks.OTHER_SIDE[place]) for handle, name, place in self._arranged[1]]
        there = [(h, t) for h, t in await self.hands(d.windows) if t != d.own_title and not d.minimised(h)][:2]
        if len(there) < 2:
            raise LookupError("two windows have to be showing before they can change places")
        one, other = sorted(there, key=lambda w: d._box(w[0])[0])
        return [(*one, "right"), (*other, "left")]

    async def _those(self, wanted: list[tuple[str, str]]) -> list[tuple[int, str, str]]:
        """The windows that are meant. All names are looked up first, so that nothing is moved or opened when one of them doesn't exist."""
        d, found, to_open = self.desktop, [], []
        from .instant import SHORT_NAMES

        apps, taken = await asyncio.to_thread(room.running, d), set()
        for name, place in wanted:
            name = SHORT_NAMES.get(name.lower(), name)
            if name.lower() in ("this", "it", "this window", "the window in front"):
                front = await self.hands(d.window)
                if not front.handle or front.title == d.own_title:
                    raise LookupError("no window is in front")
                found.append([front.handle, front.title.split(" - ")[-1], place])
            elif (app := room.called(name, apps, strictly=True)) and (free := [h for h, _ in app.windows if h not in taken]):
                found.append([free[0], app.name, place])
            else:
                listed, want = [a for a, _ in await asyncio.to_thread(d.apps)], plain(name)
                fits = [a for a in listed if plain(a) == want][:1] or [a for a in listed if plain(a).endswith(f" {want}")]
                if len(fits) != 1:
                    raise LookupError(f"no app called “{name}” is open or installed. Open are: {', '.join(a.name for a in apps if a.windows)}")
                found.append([0, fits[0], place])
                to_open.append(len(found) - 1)
            taken.add(found[-1][0])
        for i in to_open:
            name = found[i][1]
            before = {h for h, _ in await self.hands(d.windows)}
            await self._bring_up(d.open_app, name)
            until = time.monotonic() + OPENS_SECONDS
            while not found[i][0]:
                new = [(h, t) for h, t in await self.hands(d.windows) if h not in before and t != d.own_title]
                app = room.called(name, await asyncio.to_thread(room.running, d), strictly=True) if new else None
                mine = [h for h, _ in app.windows if h not in before] if app else []
                if mine or new and time.monotonic() > until - OPENS_SECONDS / 2:
                    found[i][0] = (mine or [new[0][0]])[0]
                elif time.monotonic() > until:
                    raise RuntimeError(f"{name} didn’t open in time, so I haven’t arranged the windows yet")
                else:
                    await asyncio.sleep(0.15)
        return [tuple(w) for w in found]

    # ---- Windows' own desktops -----------------------------------------------------
    async def do_desktops(self, action: str, number: int | None = None, to: str = "", window: str = "") -> dict:
        d = self.desktop
        each, now = await self.hands(desks.desktops)
        self.acted += 1
        if action == "show":
            await self.hands(d.press, "cmd+tab")
            return {"result": f"There {'is one desktop' if len(each) == 1 else f'are {len(each)} desktops. You are on desktop {now + 1}'}."}
        if action == "new" and not (number and number <= len(each)):
            made = await self.hands(desks.new_desktop, d)
            self.did(f"made desktop {made + 1}")
            return {"result": f"You’re on desktop {made + 1}, a new one."}
        if action == "close":
            target = now if number is None else int(number) - 1
            if len(each) < 2 or not 0 <= target < len(each):
                raise LookupError(f"there {'is only one desktop' if len(each) < 2 else f'are only {len(each)} desktops'}")
            await self.hands(desks.go_to, d, target)
            await self.hands(d.press, "ctrl+cmd+f4")
            await asyncio.sleep(0.4)
            self.did(f"closed desktop {target + 1}")
            return {"result": f"Desktop {target + 1} is closed. Its windows are on the one beside it."}
        if action not in ("go", "new", "move_window"):
            raise ValueError("action can be new, go, move_window, close or show")
        target = {"next": now + 1, "previous": now - 1, "last": len(each) - 1, "other": 1 - now if len(each) == 2 else now + 1 if now + 1 < len(each) else now - 1}.get(to, -2 if to == "new" or number is None else int(number) - 1)
        if action != "move_window":
            if to == "new" and target == -2:
                target = len(each) - 1
            if not 0 <= target < len(each):
                raise LookupError(f"there {'is only one desktop' if len(each) == 1 else f'are only {len(each)} desktops, and you are on desktop {now + 1}'}. Use new to make one more")
            await self.hands(desks.go_to, d, target)
            self.did(f"went to desktop {target + 1}", self._simply(f"you are back on desktop {now + 1}", self._back_to_desktop, now))
            return {"result": f"You’re on desktop {target + 1}."}
        if window:
            app = room.called(window, await asyncio.to_thread(room.running, d), strictly=True)
            if not app:
                raise LookupError(f"no window of “{window}” is open on this desktop")
            handle, name = app.windows[0][0], app.name
        else:
            front = await self.hands(d.window)
            if not front.handle or front.title == d.own_title:
                raise LookupError("no window is in front")
            handle, name = front.handle, front.title.split(" - ")[-1]
        if to == "new" or target == len(each):  # "move this to desktop 2", and there is only one
            target = await self.hands(desks.new_desktop, d)
        elif 0 <= target < len(each):
            await self.hands(desks.go_to, d, target)
        else:
            raise LookupError(f"there {'is only one desktop' if len(each) == 1 else f'are only {len(each)} desktops'}")
        try:
            await self.hands(desks.move_here, d, handle)
        except RuntimeError:
            await self.hands(desks.go_to, d, now)
            raise
        await asyncio.sleep(0.1)
        await self.hands(d._to_front, handle, name)
        self.did(f"moved {name} to desktop {target + 1}", self._simply(f"{name} is back on desktop {now + 1}", self._bring_back, handle, name, now))
        return {"result": f"{name} is on desktop {target + 1}, and so are you."}

    async def _back_to_desktop(self, number: int) -> None:
        await self.hands(desks.go_to, self.desktop, number)

    async def _bring_back(self, handle: int, name: str, number: int) -> None:
        await self.hands(desks.go_to, self.desktop, number)
        await self.hands(desks.move_here, self.desktop, handle)
        await self.hands(self.desktop._to_front, handle, name)


def _on(place: str) -> str:
    return f"at the {place}" if place.startswith(("top", "bottom")) else f"in the {place}" if "third" in place else f"on the {place}"
