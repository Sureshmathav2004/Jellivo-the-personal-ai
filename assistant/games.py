"""Games and other work that is nothing but clicking, too quick or too long for Claude: it says once what is to be done, and this part does it by itself.

It ends at once when you say stop, press Esc twice, move the mouse while it clicks, or go to another window. NumPy is loaded with the first game."""

from __future__ import annotations

import asyncio
import re
import time
from typing import TYPE_CHECKING, Callable

from .desktop import BROWSERS, Desktop

if TYPE_CHECKING:
    import numpy as np

LOOK_SECONDS = 0.25  # how often it makes sure that its window is still in front
GRABBED = 6  # so many pixels away from where it was left, somebody else has moved the mouse
MOST_MINUTES = 15
DINO = "chrome://dino"
A_DINO = re.compile(r"\bdino(?:saur)?\b|\bt-?rex\b", re.I)
CLEARED_SECONDS = 0.4  # until the last game has gone from the screen. The first cactus of a new one takes much longer
AGAIN_SECONDS = 1.3  # after a crash the game doesn't take a key at first
ALIKE = 60  # how far a colour may be off, all three parts together
GRAIN = 4  # targets are looked for in squares of so many pixels
SAME_SECONDS = 0.35  # a target that was clicked gets so long to go away
MOST_CLICKS = 1000
IN_FRONT = "this game needs the mouse and the window in front, and they are working in another one now. Don't bring it up. Tell them that it goes on when they are back there and say so"
SETTLED_SECONDS = 0.2  # a card that has looked the same for so long has turned
LIT_SECONDS = 0.2  # and one that lights up under the pointer has done that after so long
SAME_CARD = 0.3  # two cards show the same if they differ by less than this part of what is on them


class Guard:
    """Asked all the time while a game is played. Raises when it has to end."""

    def __init__(self, desktop: Desktop, check: Callable[[], None]):
        self.desktop, self.check, self.window, self.looked, self.at = desktop, check, desktop.window().handle, 0.0, None

    def __call__(self) -> None:
        self.check()
        if (now := time.perf_counter()) - self.looked > LOOK_SECONDS:
            self.looked = now
            if self.desktop.window().handle != self.window:
                raise InterruptedError("another window came to the front, so it stopped there. Do nothing more until they ask")
        if self.at and max(abs(a - b) for a, b in zip(self.desktop.mouse.position, self.at)) > GRABBED:
            raise InterruptedError("the user took the mouse, so it stopped there. Do nothing more until they ask")

    def click(self, x: int, y: int) -> None:
        d = self.desktop
        self()
        if d.at_work:  # behind your window, where your mouse isn't needed
            return d.click(x, y)
        d._make_way()
        d.mouse.position = x, y
        time.sleep(0.012)
        self.at = d.mouse.position
        d.mouse.press(d._ms.Button.left)
        time.sleep(0.012)
        d.mouse.release(d._ms.Button.left)
        d.last_action = time.monotonic()

    def pause(self, seconds: float) -> None:
        end = time.perf_counter() + seconds
        while (left := end - time.perf_counter()) > 0:
            self()
            time.sleep(min(0.05, left))


def coloured(picture: np.ndarray, colour: tuple[int, int, int]) -> np.ndarray:
    """Where a picture (rows of blue, green, red) has this colour (red, green, blue), square by square."""
    import numpy as np

    off = np.abs(picture.astype(np.int16) - np.array(colour[::-1], np.int16)).sum(2) < ALIKE
    high, wide = (n // GRAIN * GRAIN for n in off.shape)
    return off[:high, :wide].reshape(high // GRAIN, GRAIN, wide // GRAIN, GRAIN).mean((1, 3)) > 0.5


def patches(squares: np.ndarray) -> list[tuple[int, float, float]]:
    """The connected parts: how many squares each has, and a place inside it."""
    import numpy as np

    left, out = set(map(tuple, np.argwhere(squares))), []
    while left:
        part, new = [], [left.pop()]
        while new:
            r, c = new.pop()
            part.append((r, c))
            for near in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if near in left:
                    left.discard(near)
                    new.append(near)
        middle = np.mean(part, 0)
        r, c = min(part, key=lambda p: (p[0] - middle[0]) ** 2 + (p[1] - middle[1]) ** 2)  # the middle of a ring is not in it
        out.append((len(part), (c + 0.5) * GRAIN, (r + 0.5) * GRAIN))
    return out


def rgb(colour: str) -> tuple[int, int, int]:
    if not (m := re.fullmatch(r"\s*#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})\s*", colour, re.I)):
        raise ValueError("give the colour as #rrggbb, or a place where a target is now")
    return tuple(int(part, 16) for part in m.groups())


class Playing:
    """The part of the tools that plays."""

    async def _at_the_game(self, seen: bool = True, behind: bool = False) -> None:
        """You may have gone to another window, and no click is meant for that. seen: Claude knows the game's window already. behind: it can be played there."""
        await self._awake()
        if not behind and (self.desktop.at_work or self.quietly):
            raise RuntimeError(IN_FRONT)
        if seen:
            await self._still_in_front()

    def _minutes(self, minutes: float) -> float:
        return 60 * min(MOST_MINUTES, max(0.2, float(minutes)))

    def _teller(self) -> Callable[[str], None]:
        loop = asyncio.get_running_loop()
        return lambda text: loop.call_soon_threadsafe(self.notify, {"t": "status", "state": "working", "detail": text})

    def _shot(self, box: dict) -> np.ndarray:
        import numpy as np

        shot = self.desktop._mss().grab(box)
        return np.frombuffer(shot.raw, np.uint8).reshape(shot.height, shot.width, 4)

    def _front_box(self) -> dict:
        """The part of the window in front that is on the screen."""
        d, b = self.desktop, self.desktop.bounds
        left, top, right, bottom = d._box(d.window().handle) if d.window().handle else (b["left"], b["top"], b["left"] + b["width"], b["top"] + b["height"])
        left, top = max(left, b["left"]), max(top, b["top"])
        return {"left": left, "top": top, "width": min(right, b["left"] + b["width"]) - left, "height": min(bottom, b["top"] + b["height"]) - top}

    # ---- the dinosaur ----------------------------------------------------------
    async def do_play_dino(self, until_score: int = 0, minutes: float = 3, tries: int = 3) -> dict:
        await self._at_the_game(seen=False)
        d, tell = self.desktop, self._teller()
        front = await self.hands(d.window)
        if not A_DINO.search(front.title):
            if front.process not in BROWSERS:
                await self.act(d.open_app, "Google Chrome", patience=6, here=False)
            await self.act(d.press, "ctrl+t", patience=2)
            await self.act(d.type, DINO)
            await self.act(d.press, "enter", patience=2)
        tell("Playing the dinosaur game")
        self.acted += 1
        scores, crashed = await self.hands(self._run_dino, int(until_score), time.perf_counter() + self._minutes(minutes), max(1, min(10, int(tries))), tell)
        best = max((s for s in scores if s is not None), default=None)
        self.did(f"played the dinosaur game, best score {best}")
        said = f"played {len(scores)} time{'s' * (len(scores) > 1)}. " + (f"Best score: {best}" if best is not None else "The score couldn't be read, so look at it in the picture")
        if until_score and best is not None:
            said += ", so it got what they wanted" if best >= until_score else f", less than the {until_score} they wanted"
        return await self.seen(f"{said}. " + ("It crashed in the end" if crashed else "It was still running when I stopped: it crashes now, because nobody plays on"))

    def _run_dino(self, wanted: int, end: float, tries: int, tell: Callable[[str], None]) -> tuple[list[int | None], bool]:
        from . import dino

        d, guard = self.desktop, Guard(self.desktop, self.check)
        names = {"up": d._kb.Key.space, "down": d._kb.Key.down}
        keys = dino.Keys(lambda name: d.keyboard.press(names[name]), lambda name: d.keyboard.release(names[name]))
        box, scores, crashed, field, player = self._front_box(), [], False, None, None
        while len(scores) < tries and time.perf_counter() < end - 5:
            keys.hold(True, False)
            time.sleep(0.05)
            keys.hold(False, False)
            if player:  # everything is where it was in the last game
                guard.pause(CLEARED_SECONDS)
            else:
                for again in (True, False):
                    if (field := dino.settled(lambda: self._shot(box)[:, :, 1], box["left"], box["top"], guard)) or not again:
                        break
                    keys.hold(True, False)  # the page wasn't there yet when the key came. In a running game this is only a jump
                    time.sleep(0.05)
                    keys.hold(False, False)
            if not field:
                raise LookupError("the dinosaur game didn't begin in this window. Look at the screen: it has to be there, without anything over it")
            skip = max(1, int(field.dot / 1.2))  # it needn't see each pixel
            dot, told, points = field.dot / skip, [0.0], [0]

            def look(where: dict) -> tuple[np.ndarray, float]:
                began = time.perf_counter()
                seen = dino.drawn(self._shot(where)[::skip, ::skip, 1])
                return seen, (began + time.perf_counter()) / 2

            def counter() -> int | None:
                return dino.score(dino.drawn(self._shot(field.counter)[:, :, 1]), field.dot)

            def ok() -> None:
                guard()
                if (now := time.perf_counter()) - told[0] > 5:
                    told[0], points[0] = now, counter() or points[0]  # it blinks at every hundred
                    tell(f"Playing the dinosaur game, {points[0]} points")
            enough = (lambda: (counter() or 0) >= wanted) if wanted else lambda: False
            crashed, player = dino.play(field, dot, look, keys, ok, end, enough, player)
            scores.append(next((s for _ in range(8) if (s := counter()) is not None or time.sleep(0.1)), None))
            if not crashed or wanted and (scores[-1] or 0) >= wanted:
                break
            guard.pause(AGAIN_SECONDS)
        return scores, crashed

    # ---- 2048 ------------------------------------------------------------------
    async def do_play_2048(self, board: str, left: int, top: int, right: int, bottom: int, until: int = 2048, minutes: float = 10) -> dict:
        from . import twenty48

        await self._at_the_game()
        tiles, tell = twenty48.board_from(board), self._teller()
        box = self._boxed(left, top, right, bottom)
        if not 0.75 < box["width"] / box["height"] < 1.33:
            raise ValueError("the board is square. Give the edges of the board itself, with all 16 places and nothing else")
        tell("Playing 2048")
        self.acted += 1
        tiles, moves, why = await self.hands(self._run_2048, tiles, box, int(until), time.perf_counter() + self._minutes(minutes), tell)
        self.did(f"played 2048 up to the {twenty48.largest(tiles)}")
        return await self.seen(f"made {moves} moves. The largest tile is {twenty48.largest(tiles)}. {why}")

    def _run_2048(self, board: tuple, box: dict, until: int, end: float, tell: Callable[[str], None]) -> tuple[tuple, int, str]:
        import numpy as np

        from . import twenty48

        d, guard, thinker, moves = self.desktop, Guard(self.desktop, self.check), twenty48.Thinker(), 0
        eyes, told = twenty48.Eyes(board, self._shot(box)[:, :, :3]), 0
        while time.perf_counter() < end:
            if twenty48.largest(board) >= until:
                return board, moves, "That is what they wanted. Ask whether to go on"
            if not (move := thinker.best(board)):
                return board, moves, "No move is possible any more: it is over"
            guard()
            slid, new, before = twenty48.moved(board, move), None, None
            d.press(move)
            pressed = time.perf_counter()
            while not new and (waited := time.perf_counter() - pressed) < 2.5:
                time.sleep(0.03)
                guard()
                seen = eyes.places(self._shot(box)[:, :, :3])
                if before is not None and np.abs(seen - before).max() < 2:  # nothing slides or grows any more
                    new = eyes.after(slid, seen)
                before = seen
            if not new:
                print("2048: expected", slid, "after", move, "and saw", seen.astype(int).tolist(), "known", {k: v.astype(int).tolist() for k, v in eyes.colours.items()})
                if not moves:
                    return board, 0, "The board didn't do what it should after the first key. Look whether the edges and the numbers you gave are right, click the game once, and try again"
                return board, moves, "I lost track of the board. If the game goes on, read the board anew from the picture and call play_2048 again"
            board, moves = new, moves + 1
            eyes.learn(board, seen)
            if (now := twenty48.largest(board)) > told:
                told = now
                tell(f"Playing 2048, up to {now} now")
        return board, moves, "The time is up. Ask whether to go on"

    # ---- boards ----------------------------------------------------------------
    async def do_best_move(self, game: str, board: str, me: str = "", mines: int = 0, left: int | None = None, top: int | None = None, right: int | None = None, bottom: int | None = None) -> dict:
        from . import boards

        moves, about, read = await asyncio.to_thread(boards.best, game, board, me, int(mines or 0))
        if not moves:
            return {"result": about}
        listed = "; ".join(f"{what} in row {r + 1}, column {c + 1}".strip() for r, c, what in moves[:90])
        if None in (left, top, right, bottom):
            return {"result": f"{about}. Do this: {listed}"}
        box, rows, columns = self._boxed(left, top, right, bottom), len(read), len(read[0])
        if not 0.6 < box["width"] / columns / (box["height"] / rows) < 1.7:
            raise ValueError(f"these edges don't fit a board of {rows} rows and {columns} columns. Give the edges of the squares alone, without a title, buttons or numbers beside them")
        await self._at_the_game(behind=True)
        self._teller()(f"Playing {game}")
        self.acted += 1
        await self.hands(self._put, box, rows, columns, moves, game == boards.SUDOKU, game in (boards.TIC, boards.FOUR))
        self.did(f"made a move in {game}")
        return await self.seen(f"{about}. Done: {listed}")

    def _put(self, box: dict, rows: int, columns: int, moves: list, digits: bool, answered: bool) -> None:
        guard, before = Guard(self.desktop, self.check), None
        for r, c, what in moves:
            guard.click(round(box["left"] + (c + 0.5) * box["width"] / columns), round(box["top"] + (r + 0.5) * box["height"] / rows))
            guard.pause(0.03)
            if digits:
                self.desktop.press(what)
                guard.pause(0.02)
        end = time.perf_counter() + 2.5
        guard.pause(0.6 if answered else 0.15)  # the other one moves too
        while time.perf_counter() < end:
            now = self._shot(box)[::4, ::4, :3].tobytes()
            if now == before:
                return
            before = now
            guard.pause(0.25)

    async def do_play_pairs(self, left: int, top: int, right: int, bottom: int, rows: int, columns: int, minutes: float = 5) -> dict:
        await self._at_the_game()
        box, rows, columns = self._boxed(left, top, right, bottom), int(rows), int(columns)
        if not 2 <= rows * columns <= 100:
            raise ValueError("this is for 2 to 100 cards")
        tell = self._teller()
        tell("Finding the pairs")
        self.acted += 1
        found, turns, gone = await self.hands(self._play_pairs, box, rows, columns, time.perf_counter() + self._minutes(minutes), tell)
        self.did(f"found {found} pairs")
        said = f"found {found} pairs in {turns} turns"
        return await self.seen(said + (". No card is left" if gone else ". Some cards are left: look whether the edges, the rows and the columns were right"))

    def _play_pairs(self, box: dict, rows: int, columns: int, end: float, tell: Callable[[str], None]) -> tuple[int, int, bool]:
        import numpy as np

        guard, wide, high = Guard(self.desktop, self.check), box["width"] / columns, box["height"] / rows

        def looks() -> list[np.ndarray]:
            """The middle of each card, as 32 x 32 patches."""
            shot, out = self._shot(box)[:, :, :3].astype(np.float32), []
            for n in range(rows * columns):
                r, c = divmod(n, columns)
                x, y = np.linspace((c + 0.18) * wide, (c + 0.82) * wide, 33).astype(int), np.linspace((r + 0.18) * high, (r + 0.82) * high, 33).astype(int)
                part = np.add.reduceat(np.add.reduceat(shot[y[0]:y[-1], x[0]:x[-1]], y[:-1] - y[0], 0), x[:-1] - x[0], 1)
                out.append(part / (np.diff(y)[:, None, None] * np.diff(x)[None, :, None]))
            return out

        def off(a: np.ndarray, b: np.ndarray) -> float:
            return float(np.abs(a - b).mean())

        def alike(a: int, b: int) -> bool:
            """Measured by how much there is on the cards, because a digit is only a few thin lines."""
            if (a, b) in apart:
                return False
            one, two = faces[a], faces[b]
            ink = min(off(f, np.median(f, (0, 1))) for f in (one, two))
            # The gaps between the cards aren't known, so what is on them may be a little further left or right.
            apart_by = min(off(one[max(0, dy):32 + min(0, dy), max(0, dx):32 + min(0, dx)], two[max(0, -dy):32 + min(0, -dy), max(0, -dx):32 + min(0, -dx)]) for dy in range(-4, 5) for dx in range(-4, 5))
            return apart_by < max(1.0, SAME_CARD * ink)

        def turn(n: int) -> bool:
            """Click a card and look what is on it."""
            r, c = divmod(n, columns)
            at = round(box["left"] + (c + 0.5) * wide), round(box["top"] + (r + 0.5) * high)
            guard()
            self.desktop.mouse.position = at
            guard.at = self.desktop.mouse.position
            guard.pause(LIT_SECONDS)
            for _ in range(2):  # with some games the first click only turns the last two back
                before, last, since = looks()[n], None, time.perf_counter()
                guard.click(*at)
                until = since + 1.5
                while time.perf_counter() < until:
                    guard.pause(0.04)
                    now = looks()[n]
                    if last is None or off(now, last) > 0.7:
                        last, since = now, time.perf_counter()
                    elif off(now, before) > 2 and time.perf_counter() - since > SETTLED_SECONDS:
                        faces[n] = now
                        return True
            return False

        def is_back(n: int, look: np.ndarray) -> bool:
            return off(look, closed[n]) < 0.3 * off(faces[n], closed[n])  # the pointer may still be on it

        closed, faces, apart, found, turns, stuck = looks(), {}, set(), 0, 0, False
        usual = min(closed, key=lambda a: sum(off(a, b) for b in closed))
        waiting = [n for n, look in enumerate(closed) if off(look, usual) < 40]  # the others are no cards. The one under the pointer may be lit up
        odd = len(waiting) % 2
        while len(waiting) > 1 and time.perf_counter() < end:
            known = [n for n in waiting if n in faces]
            pair = next(((a, b) for i, a in enumerate(known) for b in known[i + 1:] if alike(a, b)), None)
            first = pair[0] if pair else next((n for n in waiting if n not in faces), None)
            if first is None:  # each one was seen, and no two are alike: something was read wrong
                faces.clear()
                apart.clear()
                continue
            if not turn(first):
                waiting.remove(first)
                stuck = True
                continue
            second = pair[1] if pair else next((n for n in known if n != first and alike(*sorted((n, first)))), None) or next((n for n in waiting if n not in faces), None)
            if second is None:
                second = next(n for n in waiting if n != first)
            if not turn(second):
                waiting.remove(second)
                stuck = True
                continue
            a, b, turns = *sorted((first, second)), turns + 1
            same, before, since = alike(a, b), None, time.perf_counter()
            until = since + (1.2 if same else 3)
            while time.perf_counter() < until:  # do they stay, or turn back?
                guard.pause(0.05)
                now = looks()
                if is_back(a, now[a]) and is_back(b, now[b]):
                    same = False
                    break
                if before is None or off(now[first], before) > 0.7:
                    before, since = now[first], time.perf_counter()
                elif time.perf_counter() - since > SETTLED_SECONDS and off(before, faces[first]) > 0.12 * off(faces[first], closed[first]) and not is_back(first, before):
                    same = True  # it turned pale or went away
                    break
            guard.pause(0.15)
            if same:
                found, waiting = found + 1, [n for n in waiting if n not in (a, b)]
                tell(f"Finding the pairs, {found} so far")
            else:
                apart.add((a, b))
        return found, turns, len(waiting) == odd and not stuck

    # ---- clicking --------------------------------------------------------------
    def _boxed(self, left: int, top: int, right: int, bottom: int) -> dict:
        (x1, y1), (x2, y2) = (self.desktop.point(x / self.scale[0], y / self.scale[1]) for x, y in ((left, top), (right, bottom)))
        if x2 - x1 < 20 or y2 - y1 < 20:
            raise ValueError("this area is too small. right has to be more than left, and bottom more than top")
        return {"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}

    async def do_click_targets(self, left: int, top: int, right: int, bottom: int, colour: str = "", like_x: int | None = None, like_y: int | None = None,
                               first: str = "largest", most: int = 0, seconds: float = 30) -> dict:
        await self._at_the_game()
        box = self._boxed(left, top, right, bottom)
        if like_x is not None and like_y is not None:
            x, y = self.desktop.point(like_x / self.scale[0], like_y / self.scale[1])
            pixel = (await self.hands(self._shot, {"left": x, "top": y, "width": 1, "height": 1}))[0, 0]
            wanted = int(pixel[2]), int(pixel[1]), int(pixel[0])
        else:
            wanted = rgb(colour)
        self._teller()("Clicking the targets")
        self.acted += 1
        clicks = await self.hands(self._click_targets, box, wanted, first, min(MOST_CLICKS, int(most) or MOST_CLICKS), time.perf_counter() + min(300.0, max(1.0, float(seconds))))
        self.did(f"clicked {clicks} targets")
        return await self.seen(f"clicked {clicks} targets" + ("" if clicks else f". Nothing in that area had the colour #{'%02x%02x%02x' % wanted}"))

    def _click_targets(self, box: dict, wanted: tuple, first: str, most: int, end: float) -> int:
        guard, clicks, last = Guard(self.desktop, self.check), 0, (0.0, -99.0, -99.0)
        while clicks < most and (now := time.perf_counter()) < end:
            guard()
            found = [p for p in patches(coloured(self._shot(box)[:, :, :3], wanted)) if p[0] >= 4]
            # The one that was just clicked may still be there for a moment.
            found = [p for p in found if now - last[0] > SAME_SECONDS or max(abs(p[1] - last[1]), abs(p[2] - last[2])) > 12]
            if not found:
                time.sleep(0.004)
                continue
            _, x, y = max(found, key=lambda p: p[2] if first == "lowest" else -p[2] if first == "highest" else p[0])
            guard.click(round(box["left"] + x), round(box["top"] + y))
            clicks, last = clicks + 1, (time.perf_counter(), x, y)
        return clicks

    async def do_keep_clicking(self, what: str, times: int = 0, element: int | None = None, name: str = "", x: int | None = None, y: int | None = None,
                               every: float = 0.15, seconds: float = 60) -> dict:
        """The first click goes the usual way, with all that it asks and refuses. Only what that has allowed is done again."""
        from .tools import RISKY

        if RISKY.search(f"{what} {name}"):
            raise ValueError("sending, buying or deleting is done one at a time, with click")
        self._batch, batch = True, self._batch
        try:
            result = await self.do_click(what, element, name, x, y)
        finally:
            self._batch = batch
        if "clicked" not in str(result.get("result")) or "NOT clicked" in str(result.get("result")):
            return result
        (label, point, *_), most = self._clicked[0], min(MOST_CLICKS, int(times) or MOST_CLICKS)
        if RISKY.search(label):
            return await self.seen(f"clicked “{label}” only once, because that one is done one at a time")
        self._teller()(f"Clicking {what}"[:80])
        clicks, why = await self.hands(self._keep_clicking, point, most - 1, max(0.03, float(every)), time.perf_counter() + min(600.0, max(1.0, float(seconds))))
        self.did(f"clicked “{what}” {clicks + 1} times")
        return await self.seen(f"clicked {clicks + 1} times{why}")

    def _keep_clicking(self, point: tuple[int, int], most: int, every: float, end: float) -> tuple[int, str]:
        d, guard, clicks = self.desktop, Guard(self.desktop, self.check), 0
        label, looked = d.thing_at(*point).get("name", ""), time.perf_counter()
        while clicks < most:
            if time.perf_counter() > end:
                return clicks, ". The time was up"
            guard.click(*point)
            clicks += 1
            guard.pause(every)
            if time.perf_counter() - looked > LOOK_SECONDS:
                looked = time.perf_counter()
                if (now := d.thing_at(*point).get("name", "")) != label:  # another page, or it is gone
                    return clicks, f". Then there was “{now}” in its place" if now else f". Then “{label}” was gone"
        return clicks, ""
