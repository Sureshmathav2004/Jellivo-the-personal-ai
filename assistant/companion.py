"""Where Jellivo's creature is on the desktop and what it is doing. It only follows what happens: Jellivo never waits for it.

It rests in Jellivo's own window while you can see that, otherwise in the corner above the clock, or where you have dragged it.
There it is of use as well: you can talk to Jellivo through it, see swim.py. While Jellivo works, it swims to what is clicked or
written in, and home again afterwards.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from .bubble import Bubble
from .creature import Creature

Box = tuple[float, float, float, float]
AWAKE_SECONDS, DONE_SECONDS, CLICK_SECONDS, WRITE_SECONDS, ASK_SECONDS = 12, 1.4, 1.1, 1.6, 4
WIDE, ABOVE, BELOW = 52, 52, 84  # how far its body reaches around its middle
CORNER = 62, 88  # how far it waits from the edges, unless you dragged it elsewhere


@dataclass
class Places:
    home: tuple[float, float] = (0, 0)
    in_window: bool = False  # home is Jellivo's window, which draws it there itself
    work: Box = (0, 0, 1920, 1040)  # the screen without the taskbar
    full_screen: bool = False  # a film, a game or a presentation


@dataclass
class Companion:
    scale: float = 0.7
    always: bool = True  # or only while something is going on
    places: Places = field(default_factory=Places)
    state: str = "rest"
    out: bool = False  # away from home

    def __post_init__(self):
        self.body, self.clock = Creature(), time.monotonic
        self._did: tuple[str, Box, float] | None = None  # the last click or text: which, where and when
        self._brief, self._until, self._quiet_since = "", 0.0, self.clock()
        self._spot: tuple[float, float] | None = None
        self.aloud, self.said = False, ""  # is Jellivo speaking, and what
        self.bubble = Bubble(lambda: self.clock())
        self.mouse: tuple[float, float] | None = None  # yours, while it is over the creature
        self.held: tuple[float, float] | None = None  # you are dragging it, and where to
        self.settle()

    # ---- what happens ----------------------------------------------------------
    def go(self, state: str) -> None:
        """rest, listening or thinking: what Jellivo as a whole is doing."""
        if state != "rest" or self.state != "rest":
            self._quiet_since = self.clock()
        if self.state == "thinking" and state != "thinking" and self.out and self.clock() >= self._until:
            self.briefly("done", DONE_SECONDS)
        self.state = state

    def briefly(self, mood: str, seconds: float) -> None:
        self._brief, self._until, self._quiet_since = mood, self.clock() + seconds, self.clock() + seconds

    def hear(self, text: str = "") -> None:
        self.body.loud, self._quiet_since = 0.9, self.clock()
        if text:
            self.bubble.hear(text)

    def speak(self, aloud: bool) -> None:
        self.aloud, self._quiet_since = aloud, self.clock()
        self.bubble.speak(aloud)
        if self._brief == "unsure":
            self._until = self.clock() + ASK_SECONDS  # its head stays tilted while it waits for your answer

    def heed(self, message: dict) -> None:
        """What Jellivo tells its windows, such as that it is thinking now."""
        what = message["t"]
        self.bubble.heed(message)
        if what == "status":
            if message["state"] == "working":
                self.said = ""
            self.go({"working": "thinking", "listening": "listening"}.get(message["state"], "rest"))
        elif what == "caption" and message["who"] == "ai":
            self.said = message["text"]
        elif what == "ask" or what == "caption_end" and message["who"] == "ai" and self.said.rstrip().endswith("?"):
            self.briefly("unsure", 30 if what == "ask" else ASK_SECONDS)
        elif what in ("ask_done", "hush"):
            self._until, self.aloud = 0.0, False

    def act(self, what: str, box: Box | None = None) -> None:
        """working: it is being clicked. typing: it is being written in, or without a box: wherever the cursor is."""
        if not box:
            if self.out and self._did:
                self._did = what, self._did[1], self.clock()
            elif not self.out:
                self.briefly(what, WRITE_SECONDS)
            return
        if not self.out:
            self.settle()
            self.out = True
        self._did, self._brief = (what, box, self.clock()), ""
        self._spot = self._beside(box)

    def point(self, mouse: tuple[float, float] | None) -> None:
        """Your mouse is over it. It opens its eyes and looks at it."""
        if mouse:
            self._quiet_since = self.clock()
        self.mouse = mouse

    def carry(self, x: float, y: float) -> None:
        """You are dragging it. Its ribbons follow in their own time."""
        x, y, body = x / self.scale, y / self.scale, self.body
        self.held, self._quiet_since = (x, y), self.clock()
        body.vx, body.vy = (x - body.x) * 12, (y - body.y) * 12
        body.x, body.y = x, y

    def drop(self, x: float, y: float) -> tuple[float, float]:
        """You let it go: it lives here now, as near as the edges of the screen allow. Says where that is, as parts of the screen."""
        self.held = None
        l, t, r, b = self.places.work
        x = min(max(x, l + WIDE * self.scale), r - WIDE * self.scale)
        y = min(max(y, t + ABOVE * self.scale), b - BELOW * self.scale)
        self.places.home = x, y
        return (x - l) / (r - l), (y - t) / (b - t)

    @staticmethod
    def home(work: Box, scale: float, spot: tuple[float, float] | None = None) -> tuple[float, float]:
        """Where it waits. spot: where you dropped it, as parts of the screen, so that it is still there on another screen."""
        l, t, r, b = work
        if not spot:
            return r - CORNER[0] * scale, b - CORNER[1] * scale
        return (min(max(l + spot[0] * (r - l), l + WIDE * scale), r - WIDE * scale), min(max(t + spot[1] * (b - t), t + ABOVE * scale), b - BELOW * scale))

    def look_around(self, places: Places) -> None:
        if self.held:
            return
        moved = places.home != self.places.home
        self.places, self.bubble.film = places, places.full_screen
        if moved and not self.out:
            self.settle()

    # ---- what follows from it ----------------------------------------------------
    def settle(self) -> None:
        self.body.put(*(v / self.scale for v in self.places.home))

    @property
    def mood(self) -> str:
        now, did, brief = self.clock(), self._did, self._brief  # another thread can clear them at any moment
        if did and now - did[2] < (CLICK_SECONDS if did[0] == "working" else WRITE_SECONDS):
            return did[0]
        if brief and now < self._until and not (self.aloud and brief == "unsure"):
            return brief
        if self.aloud:
            return "speaking"
        quiet = now - self._quiet_since > AWAKE_SECONDS and not self.out
        if quiet and (self.state == "listening" or self.bubble.urgent):
            return "waiting"  # its eyes stay open
        return self.state if self.state != "rest" else "sleep" if quiet else "rest"

    @property
    def visible(self) -> bool:
        if self.out:
            return True
        asleep = self.mood in ("rest", "sleep", "waiting")
        going_on = self.state == "thinking" or self.aloud or bool(self.bubble.card)
        return not self.places.in_window and (not self.places.full_screen or going_on) and (self.always or not asleep)

    @property
    def touchable(self) -> bool:
        """Only at home: everywhere else it is in the way, so your clicks go through it."""
        return self.visible and not self.out

    @property
    def still(self) -> bool:
        return not self.out and not self.held and (not self.visible or self.body.still and self.body.mood == self.mood)

    def step(self, seconds: float) -> None:
        body, mood, home = self.body, self.mood, tuple(v / self.scale for v in self.places.home)
        if self.out and self.state != "thinking" and mood not in ("working", "typing", "done"):
            self._did = self._spot = None  # everything is done, so home again
        body.goal = self.held or ( self._spot if self.out and self._spot else home)
        if did := self._did:
            left, top, right, bottom = did[1]
            body.look = (left + right) / 2 / self.scale - body.x, (top + bottom) / 2 / self.scale - body.y
        else:
            body.look = (home[0] - body.x, home[1] - body.y) if self.out else (self.mouse[0] / self.scale - body.x, self.mouse[1] / self.scale - body.y) if self.mouse else (0.0, 0.0)
        body.be(mood)
        body.loud = max(0.0, body.loud - seconds * 1.6) if mood == "listening" else 0.42 + 0.3 * math.sin(body.time * 7.7) * math.sin(body.time * 3.2) if mood == "speaking" else 0
        body.step(seconds)
        if self.out and not self._spot and math.hypot(home[0] - body.x, home[1] - body.y) < 9:
            self.out, self._quiet_since = False, self.clock()

    def _beside(self, box: Box) -> tuple[float, float]:
        """The nearest place where it covers neither what it points at nor the edge of the screen."""
        left, top, right, bottom = (v / self.scale for v in box)
        l, t, r, b = (v / self.scale for v in self.places.work)
        x, y = (left + right) / 2, (top + bottom) / 2
        places = [(right + WIDE + 14, y - 12), (left - WIDE - 14, y - 12), (min(max(x, left + WIDE), right - WIDE) if right - left > 2 * WIDE else x, top - BELOW - 6), (x, bottom + ABOVE + 10)]
        fits = [p for p in places if l + WIDE <= p[0] <= r - WIDE and t + ABOVE <= p[1] <= b - BELOW]
        if not fits:  # in a corner, or as big as the screen: as near as the edges allow, and clear of it if that can be
            near = [(min(max(px, l + WIDE), r - WIDE), min(max(py, t + ABOVE), b - BELOW)) for px, py in places]
            clear = [p for p in near if not (left - 40 < p[0] < right + 40 and top - 40 < p[1] < bottom + 40)]
            fits = clear or [(min(max(right - WIDE, l + WIDE), r - WIDE), min(max(bottom - BELOW, t + ABOVE), b - BELOW))]
        return min(fits, key=lambda p: math.hypot(p[0] - self.body.x, p[1] - self.body.y))
