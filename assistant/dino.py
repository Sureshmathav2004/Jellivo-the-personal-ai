"""Plays Chrome's dinosaur game. Claude is far too slow for it, so this part watches the screen by itself, about sixty times a second, and presses the keys.

It knows nothing about the page. From one jump at the beginning it learns how long a key takes until it shows and how the jump goes, and from the
picture how fast the cacti come. All lengths are in the game's own dots: the dinosaur is 44 wide, a tall cactus 50 high."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Callable

import numpy as np

WIDTH, HIGH = 600, 88  # of the field, and how much of it above the ground is looked at
DARK = 0.5  # clouds and the moon have less than half of the contrast
BUMP = 9  # what is lower than this on the ground is no obstacle
STAND, DUCK = 48, 20  # what hangs higher than this can be ignored, what hangs higher than the second one has to be ducked under
MARGIN = 5  # so far above an obstacle the feet should be
LOWER = 19  # so much further it reaches when it ducks
EARLY_SECONDS = 0.035  # a look can be so old
HOLD_SECONDS = 0.16  # a shorter press makes a lower jump
GROWN_SECONDS = 0.6
REST_SECONDS = 0.002  # between two looks
NO_TRIAL = 420  # with something nearer than this there is no time for a jump on trial
STILL_SECONDS = 0.6  # nothing moves any more: it is over
FIGURES = ("28962663859505995059971593945307940", "14920279200092000920009202294299999", "79996753790469918984799409942299999", "49999125840486205785430598626849994", "04894188947949497495999990029400294",  # 0 to 9:
           "99994974429999622269430598626849994", "28994683219744298785950598626849994", "99999753780049402741077000770007700", "79962973649967467863407994226849994", "79996962699747947789001791248349940")  # seven rows of five places

ENLARGED = ("02760210908205892049920494614415640", "03920079200292002920029200292056965", "48781640471008901493389605930099655", "37798000920065003990012673004966574", "01890039903839064090977971119400090",  # the same on a screen that Windows enlarges: Chrome has other pictures for that
            "98770940009888000046000493004966574", "04770282008200097440932679204966574", "98789940491008100370029100390003900", "48740640409824049540528875015945574", "48781640479204947469122690006425560")


@dataclass
class Thing:
    """An obstacle: its edges, and how high it hangs and reaches."""
    left: float
    right: float
    low: float
    high: float


@dataclass
class Field:
    """Where the game is on the screen."""
    left: int
    ground: int  # the line under its feet
    dot: float  # how many pixels a dot of the game has
    wide: int

    @property
    def box(self) -> dict:
        return {"left": self.left, "top": round(self.ground - HIGH * self.dot), "width": self.wide, "height": round((HIGH - 2) * self.dot)}

    @property
    def floor(self) -> dict:
        """The small stones just under the line. They go by as long as the game runs."""
        return {"left": self.left, "top": round(self.ground + 2 * self.dot), "width": self.wide, "height": round(9 * self.dot)}

    @property
    def counter(self) -> dict:
        return {"left": self.left + round(525 * self.dot), "top": round(self.ground - 130 * self.dot), "width": round(74 * self.dot), "height": round(20 * self.dot)}


def grey(shot) -> np.ndarray:
    return np.frombuffer(shot.raw, np.uint8).reshape(shot.height, shot.width, 4)[:, :, 1]


def drawn(picture: np.ndarray) -> np.ndarray:
    """What is drawn in the dark colour. At night the colours are the other way round, and for a moment in between there is hardly any contrast."""
    ground = np.bincount(picture[::4, ::4].ravel(), minlength=256).argmax()
    off = np.abs(picture.astype(np.int16) - int(ground))
    most = int(off.max())
    return off > max(8, most * DARK)


def find(first: np.ndarray, then: np.ndarray, left: int = 0, top: int = 0) -> Field | None:
    """The running game in two pictures of the window, taken a moment apart: a long line, and right under it something that moves."""
    dark, moved = drawn(first), first != then
    best = None
    for row in np.flatnonzero(dark.sum(1) >= 280):
        across = np.flatnonzero(dark[row])
        start, wide = int(across[0]), int(across[-1] - across[0] + 1)
        part = slice(start, start + wide)
        if len(across) < 0.75 * wide or row + 12 >= len(dark) or moved[row + 2:row + 12, part].mean() < 0.002 or dark[max(0, row - 14):max(1, row - 7), part].mean() > 0.2:
            continue
        if best is None or wide > best[1]:
            best = int(row), wide, start
    if not best:
        return None
    row, wide, start = best
    while row and dark[row - 1, start:start + wide].mean() > 0.6:
        row -= 1
    return Field(left + start, top + row, max(1.0, wide / WIDTH), wide)


def settled(look: Callable[[], np.ndarray], left: int, top: int, ok: Callable[[], None], seconds: float = 6) -> Field | None:
    """When the game begins, the field first grows to its full size."""
    end, last, since, looks, found = time.perf_counter() + seconds, None, 0.0, 0, 0
    while time.perf_counter() < end:
        ok()
        first = look()
        time.sleep(0.05)
        now = find(first, look(), left, top)
        looks, found = looks + 1, found + bool(now)
        if not (now and last and abs(now.wide - last.wide) < 4 and abs(now.ground - last.ground) < 2):
            last, since = now, time.perf_counter()
        elif time.perf_counter() - since > GROWN_SECONDS:
            return now
    print(f"dino: no game in {looks} looks, something like it in {found}")
    return None


def things(dark: np.ndarray, dot: float) -> list[Thing]:
    """Everything that stands or flies in a strip of the picture, in dots. The bottom row is just above the ground."""
    rows = len(dark)
    tops = np.where(dark.any(0), rows - dark.argmax(0), 0)
    lows = np.where(tops > 0, dark[::-1].argmax(0), 0)
    solid = tops > BUMP * dot
    if not solid.any():
        return []
    edges = np.flatnonzero(np.diff(np.concatenate(([0], solid.view(np.int8), [0]))))
    out: list[Thing] = []
    for a, b in zip(edges[::2], edges[1::2]):
        now = Thing(a / dot, b / dot, float(lows[a:b].min()) / dot, float(tops[a:b].max()) / dot)
        if out and now.left - out[-1].right < 10:
            last = out[-1]
            out[-1] = Thing(last.left, now.right, min(last.low, now.low), max(last.high, now.high))
        else:
            out.append(now)
    return [t for t in out if t.right - t.left > 5]


def falls(height: float) -> float:
    """How long it takes back down with the lower key held."""
    return ((1 + 0.4 * max(0.0, height)) ** 0.5 - 1) / 0.6 / 60


class Arc:
    """A jump, as the game works it out sixty times a second: how high the feet are how long after it began. It jumps a little higher when it runs faster."""

    def __init__(self, speed: float):
        height, up, self.heights = 0.0, 10 + speed / 600, [0.0]
        while height > 0 or len(self.heights) == 1:
            height, up = height + up, up - 0.6
            if height > 63 and up > 5:
                up = 5
            self.heights.append(max(0.0, height))
        self.times = [n / 60 for n in range(len(self.heights))]
        self.lands, self.top = self.times[-1], self.heights.index(max(self.heights))

    def at(self, since: float) -> float:
        return float(np.interp(since, self.times, self.heights))

    def rising(self, height: float) -> float:
        """How long after its beginning it is so high."""
        return float(np.interp(height, self.heights[:self.top + 1], self.times[:self.top + 1]))

    def sinking(self, height: float) -> float:
        return float(np.interp(-height, [-h for h in self.heights[self.top:]], self.times[self.top:]))


class Player:
    """Decides from one look to the next. see() gets the dark places and the time, and answers which keys are to be down."""

    def __init__(self, dot: float, me: tuple[float, float], latency: float):
        self.dot, self.me = dot, me  # me: left and right edge of the dinosaur
        self.speed, self.looks = 0.0, deque()  # in dots a second, and what was ahead in the last moments
        self.latency, self.lates = latency, deque([latency], 40)  # how long a key takes until it shows
        self.jumped = self.over = self.lands = self.low_until = -9.0  # when the key went down, from when it may come down faster, when it is back, and until when it ducks
        self.arc, self.jumps, self.measured = Arc(380), 0, 0.0

    def _follow(self, ahead: list[Thing], now: float) -> None:
        """How fast they come. The game moves in small jerks, so two looks have to be some time apart."""
        self.looks.append((now, ahead))
        while len(self.looks) > 2 and now - self.looks[1][0] > 0.15:
            self.looks.popleft()
        when, before = self.looks[0]
        if (passed := now - when) < 0.1:
            return
        likely = self.speed or 380.0
        speeds = [(old.left - t.left) / passed for old in before for t in ahead if abs((t.right - t.left) - (old.right - old.left)) < 6 and old.right < WIDTH - 12]
        clear = len(before) == len(ahead) == 1  # then there is nothing to mix up
        fits = [v for v in speeds if abs(v - likely) < (0.15 if self.speed else 0.35) * likely or clear and not self.speed and 250 < v < 900]
        if fits:
            speed = min(fits, key=lambda v: abs(v - likely))
            self.speed, self.measured = self.speed + (speed - self.speed) * (min(0.5, max(0.03, now - self.measured)) if self.speed else 1), now
        elif now - self.measured > 3:  # it has followed the wrong one
            self.speed = 0.0

    def feet(self, dark: np.ndarray) -> tuple[float, float]:
        """How high the lowest and the highest dark place are where it stands."""
        left, right = self.me
        rows = np.flatnonzero(dark[:, round((left + 4) * self.dot): round((right - 2) * self.dot)].any(1))
        return ((len(dark) - 1 - rows[-1]) / self.dot, (len(dark) - rows[0]) / self.dot) if len(rows) else (HIGH, HIGH)

    def how_late(self, dark: np.ndarray, now: float, ahead: list[Thing]) -> None:
        """On its way up it can be seen how long the key has taken."""
        since = now - self.jumped
        if since > 0.25 or ahead and ahead[0].left < self.me[1] + 12:
            return
        feet, top = self.feet(dark)
        if 6 < feet < 60:
            self.lates.append(since - self.arc.rising(feet))
            self.latency = float(np.clip(np.median(self.lates), 0.005, 0.15))
        elif feet < 1.5 and top < 48 and 0.09 < since - self.latency < 0.16:  # it was still in the air when the key came
            self.lands = now

    def see(self, dark: np.ndarray, now: float) -> tuple[bool, bool]:
        """Is the jump key to be down, and the one to duck?"""
        left, right = self.me
        begin = right + (3 if now > self.low_until + self.latency + 0.05 else LOWER)  # when it ducks it is longer
        ahead = [Thing(t.left + begin, t.right + begin, t.low, t.high) for t in things(dark[:, round(begin * self.dot):], self.dot)]
        self._follow(ahead, now)
        speed = self.speed or 380.0
        if now < self.lands:
            self.how_late(dark, now, ahead)
        if now < self.lands:
            down = now > self.over
            if down:
                self.low_until = now
            return now - self.jumped < HOLD_SECONDS and not down, down
        for t in ahead:
            comes, gone = (t.left - right) / speed, (t.right - left) / speed
            if t.low > STAND:
                continue
            if t.low > DUCK:
                if comes < self.latency + 0.07:
                    self.low_until = now + gone + 0.03
                break
            arc = Arc(speed)
            clear = min(t.high + MARGIN, arc.heights[arc.top] - 4)
            # It must be up before the front reaches it, and still up when the back has gone. As early as that, so that it is back in time for the next one.
            latest, earliest = comes - self.latency - arc.rising(clear), gone - self.latency - arc.sinking(clear)
            if latest <= 0.015 or earliest + min(EARLY_SECONDS, max(0.0, (latest - earliest) / 2)) <= 0:
                self.jumped, self.jumps, self.arc = now, self.jumps + 1, arc
                self.over = now + max(0.08, gone - self.latency - falls(arc.at(gone - self.latency) - clear) * 0.8)
                self.lands = min(now + self.latency + arc.lands, self.over + self.latency + falls(arc.at(self.over - now))) + 0.02
                self.low_until = -9.0
                return True, False
            break
        return False, now < self.low_until


class Keys:
    """Holds the two keys down and lets go of them, and only says so when something changes."""

    def __init__(self, press: Callable[[str], None], release: Callable[[str], None]):
        self.press, self.release, self.held = press, release, set()

    def hold(self, up: bool, down: bool) -> None:
        for name, wanted in sorted((("up", up), ("down", down)), key=lambda k: k[1]):  # let go first: it can't jump while it ducks
            if wanted != (name in self.held):
                (self.press if wanted else self.release)(name)
                (self.held.add if wanted else self.held.discard)(name)


def learn(field: Field, dot: float, look: Callable[[dict], tuple[np.ndarray, float]], keys: Keys, ok: Callable[[], None]) -> Player | None:
    """One jump on the empty field. It shows where the dinosaur stands, and how long a key takes until it can be seen. dot: how many places of a look a dot of the game has."""
    box = field.box | {"width": round(110 * field.dot)}
    dark, _ = look(box)
    body = np.flatnonzero(dark[: -round(14 * dot)].any(0))
    if not len(body):
        return None
    player = Player(dot, (body[0] / dot, body[-1] / dot), 0.04)
    ahead, _ = look(field.box)
    if things(ahead[:, round((player.me[1] + 3) * dot):round(NO_TRIAL * dot)], dot):  # a jump now could end in the first cactus. The latency is learnt from the real ones
        player.latency = 0.06
        return player
    player.jumped = began = time.perf_counter()
    keys.hold(True, False)
    highest = since = 0.0
    while since < 0.8:
        ok()
        dark, now = look(box)
        since = now - began
        keys.hold(since < HOLD_SECONDS, False)
        player.how_late(dark, now, [])
        feet, _ = player.feet(dark)
        highest = max(highest, feet)
        if since > 0.3 and feet < 1.5:
            break
        time.sleep(REST_SECONDS)
    keys.hold(False, False)
    return player if highest > 40 else None


def play(field: Field, dot: float, look: Callable[[dict], tuple[np.ndarray, float]], keys: Keys, ok: Callable[[], None], end: float, enough: Callable[[], bool] = lambda: False, before: Player | None = None) -> tuple[bool, Player | None]:
    """Until it is over, the time is, or the score is enough. Comes back: whether it crashed, and the player, who knows more in the next game."""
    player, box = Player(dot, before.me, before.latency) if before else learn(field, dot, look, keys, ok), field.box
    if not player:
        keys.hold(False, False)
        first, _ = look(field.floor)
        time.sleep(0.3)
        if (look(field.floor)[0] == first).all():  # it has crashed already
            return True, None
        raise RuntimeError("the dinosaur didn't jump when I pressed the key. Look whether something lies over the game")
    began = moved = last = time.perf_counter()
    seen, floor, asked, looks, longest = None, None, 0.0, 0, 0.0
    try:
        while True:
            ok()
            dark, now = look(box)
            looks, longest, last = looks + 1, max(longest, now - last), now
            if seen is None or (dark[:, ::3] != seen).any():
                moved, seen = now, dark[:, ::3]
            if now - moved > STILL_SECONDS / 2:  # with nothing ahead the dinosaur hardly changes, so the ground has to say it
                stones, _ = look(field.floor)
                if floor is None or (stones != floor).any():
                    moved = now
                floor = stones
            if now - moved > STILL_SECONDS:
                return True, player
            keys.hold(*player.see(dark, now))
            if now - asked > 0.5:
                asked = now
                if now > end or enough():
                    return False, player
            time.sleep(REST_SECONDS)
    finally:
        keys.hold(False, False)
        print(f"dino: {looks / max(0.01, last - began):.0f} looks a second, the longest gap {longest:.3f} s, a key shows after {player.latency:.3f} s, {player.jumps} jumps")


# ---- the score -------------------------------------------------------------------------
def figures(dark: np.ndarray, dot: float) -> list[np.ndarray]:
    """The numbers at the right end, each as five by seven places that are more or less filled."""
    solid = dark.any(0)
    edges = np.flatnonzero(np.diff(np.concatenate(([0], solid.view(np.int8), [0]))))
    out = []
    for a, b in zip(edges[::2], edges[1::2]):
        rows = np.flatnonzero(dark[:, a:b].any(1))
        one = dark[rows[0]:rows[-1] + 1, a:b]
        if one.shape[0] < 8 * dot or one.shape[1] > 12 * dot:
            continue
        ys, xs = (np.linspace(0, n, k + 1) for n, k in zip(one.shape, (7, 5)))
        out.append(np.array([[one[int(ys[r]):max(int(ys[r]) + 1, int(ys[r + 1])), int(xs[c]):max(int(xs[c]) + 1, int(xs[c + 1]))].mean() for c in range(5)] for r in range(7)]))
    return out


def score(dark: np.ndarray, dot: float) -> int | None:
    """What the counter says, or None if it can't be read, as when it blinks."""
    known, read = [np.array([int(c) / 9 for c in f]).reshape(7, 5) for f in FIGURES + ENLARGED], ""
    for one in figures(dark, dot)[-5:]:
        far = [np.abs(one - k).mean() for k in known]
        if min(far) > 0.12:
            return None
        read += str(int(np.argmin(far)) % 10)
    return int(read) if len(read) == 5 else None
