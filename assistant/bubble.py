"""The small bubble beside Jellivo's creature: what Jellivo heard and says, what it asks you, your reminders, and the menu.

This is only what it shows, for how long, and how it looks. swim.py puts it on the screen and says where your mouse is.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from .creature import Canvas

INK, DIM, PALE = (244, 243, 251), (182, 179, 210), (168, 152, 255)
NOTE_SECONDS, HEARD_SECONDS, HINT_SECONDS, MENU_SECONDS = 5, 8, 0.6, 12
OTHERS_SECONDS = 20  # so that a television doesn't fill the corner with "not your voice"
LONG, LONG_COMMAND = 300, 260  # letters. What is longer is for Jellivo's window
MOST, LEAST, PAD, EDGE, TIP, HIGHEST = 290, 90, 14, 12, 9, 168  # EDGE: room around it for its glow


@dataclass(frozen=True)
class Button:
    says: str
    does: tuple  # what Jellivo is told, such as ("answer", 3, True)
    strong: bool = False


@dataclass(frozen=True)
class Card:
    head: str = ""
    text: str = ""
    small: str = ""  # above them
    dim: bool = False
    buttons: tuple[Button, ...] = ()
    menu: bool = False


CLOSE = Button("Cancel", ("close",))
OPEN = Button("Open Jellivo", ("open",), True)


def short(text: str, most: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


class Bubble:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.waiting: dict[tuple, Card] = {}  # until you answer: questions about what Jellivo may do, and reminders
        self.reports: dict[int | tuple, Card] = {}  # what was found out in the background, and offers, until you have seen it
        self.menu: Card | None = None
        self.talking = False  # with the laptop, and not with the iPhone. Only then does it show what is said
        self.heard, self.said, self.doing, self.aloud = "", "", "", False
        self._until = self._noted = self._left = 0.0
        self._note: Card | None = None
        self._others = -OTHERS_SECONDS
        self.film = False  # something fills the screen. Then it only shows what is for you, and not whom it didn't listen to
        self._hovered: float | None = None

    # ---- what happens ------------------------------------------------------------
    def heed(self, m: dict) -> None:
        """What Jellivo tells its windows."""
        what, now = m["t"], self.clock()
        if what == "ask":
            long = len(m["detail"]) > LONG_COMMAND
            allow = Button("Read it all", ("open",), True) if long else Button("Allow", ("answer", m["id"], True), True)
            self.waiting = {("ask", m["id"]): Card(m["title"], "\n".join(filter(None, (m.get("say") and m["say"] + ".", m["detail"]))), buttons=(Button("Don’t", ("answer", m["id"], False)), allow))} | self.waiting
        elif what == "ring":
            later = (Button("In 10 minutes", ("ring", m["id"], True)),) if m["id"] > 0 else ()
            self.waiting["ring", m["id"]] = Card(m["text"][:1].upper() + m["text"][1:], m["note"], dim=True, buttons=(*later, Button("Done", ("ring", m["id"], False), True)))
        elif what in ("ask_done", "ring_done"):
            self.waiting.pop((what.removesuffix("_done"), m["id"]), None)
        elif what == "report":
            self.reports[m["id"]] = Card(short(m["title"], 60), small="Your report is ready", buttons=(Button("Not now", ("report", m["id"], False)), Button("Open", ("report", m["id"], True), True)))
        elif what == "offer":
            self.reports["offer", m["id"]] = Card("Shall I always do this?", m["text"], small="Say “yes, always”, or choose", buttons=(Button("No", ("offer", m["id"], False)), Button("Yes, always", ("offer", m["id"], True), True)))
        elif what == "offer_done":
            self.reports.pop(("offer", m["id"]), None)
        elif what == "report_done":
            self.reports.pop(m["id"], None)
        elif what == "hush":
            self.said, self._until = "", 0.0
        elif what == "voice_off":
            self.note(m["why"])
        elif what == "note":
            self.note(m["text"])
        elif not self.talking:
            return
        elif what == "status":
            self.doing = m.get("detail") or "Thinking" if m["state"] == "working" else ""
            if not self.doing and not self.said:
                self._until = min(self._until, now + 1.5)
        elif what == "caption" and m["who"] == "ai":
            self.said, self._until = m["text"].strip(), now + 60
        elif what == "caption_end" and m["who"] == "ai":
            self._stay()
        elif what == "error":
            self.note(m["text"])
        elif what == "not_you" and not m["forget"] and (m.get("named") or not self.film and now - self._others > OTHERS_SECONDS):
            self._others = now
            self.note("Not your voice, so I left it.", small=f"“{short(m['text'])}”", buttons=(Button("That was me", ("was_me", m["id"])),))

    def hear(self, text: str) -> None:
        """What you are saying, as far as it is understood."""
        if self.talking:
            self.heard, self.said, self._note, self._until = short(text), "", None, self.clock() + HEARD_SECONDS

    def speak(self, aloud: bool) -> None:
        self.aloud = aloud
        if not aloud and self.said:
            self._stay()

    def listen(self, on: bool, note: str = "") -> None:
        """You talk to the laptop from now on, or no longer."""
        if on != self.talking:
            self.heard = self.said = self.doing = ""
            self._until, self.aloud = 0.0, False
        self.talking = on
        if note:
            self.note(note, 4)

    def note(self, text: str, seconds: float = NOTE_SECONDS, small: str = "", buttons: tuple[Button, ...] = ()) -> None:
        self._note, self._noted = Card(text=text, small=small, buttons=buttons), self.clock() + seconds

    def _stay(self) -> None:
        """Long enough to read it."""
        self._until = self.clock() + max(3, 1.5 + 0.06 * len(self.said))

    def hover(self, over: str) -> None:
        """over: "body", "card" or nothing."""
        now = self.clock()
        self._hovered = (now if self._hovered is None else self._hovered) if over == "body" else None
        if over:
            self._left = now

    # ---- the menu ------------------------------------------------------------------
    def open_menu(self, moved: bool) -> None:
        rows = [Button("Stop listening" if self.talking else "Talk to me", ("talk",)), Button("Open Jellivo’s window", ("open",))]
        if self.doing:
            rows.insert(0, Button("Stop what you’re doing", ("stop",)))
        if moved:
            rows.append(Button("Back to the corner", ("corner",)))
        rows += [Button("Hide the jellyfish", ("ask_hide",)), Button("Quit Jellivo", ("ask_quit",))]
        self.menu, self._left = Card(buttons=tuple(rows), menu=True), self.clock()

    def press(self, does: tuple) -> tuple | None:
        """You pressed a button. What is for Jellivo comes back."""
        self.menu, self._note = None, None
        self._left = self.clock()
        if does[0] == "ask_quit":
            self.menu = Card("Turn Jellivo off?", "Your iPhone can’t start me again. Double-click Start in my folder for that.", dim=True,
                             buttons=(CLOSE, Button("Quit Jellivo", ("quit",), True)))
        elif does[0] == "ask_hide":
            self.menu = Card("Hide the jellyfish?", "I keep listening for your shortcut keys. To see me here again: Settings, “Jellivo’s creature”.", dim=True,
                             buttons=(CLOSE, Button("Hide", ("hide",), True)))
        elif does[0] in ("answer", "ring"):
            self.waiting.pop(({"answer": "ask"}.get(does[0], does[0]), does[1]), None)
            return does
        elif does[0] in ("report", "offer"):
            self.reports.pop(does[1] if does[0] == "report" else does[:2], None)
            return does
        else:
            return None if does[0] == "close" else does

    # ---- what follows from it --------------------------------------------------------
    @property
    def card(self) -> Card | None:
        now = self.clock()
        if self.menu and now - self._left > MENU_SECONDS:
            self.menu = None
        if self.menu:
            return self.menu
        if self._note and now < self._noted:
            return self._note
        if self.waiting:
            return next(iter(self.waiting.values()))
        if self.talking and self.said and (self.aloud or now < self._until):
            long = len(self.said) > LONG
            return Card(text=short(self.said, LONG), small=self.heard, buttons=(Button("Read it all", ("open",)),) if long else ())
        if self.talking and (self.doing and self.heard or now < self._until) and self.heard:
            return Card(text=f"{self.doing.rstrip('.…')}…", small=self.heard, dim=True) if self.doing else Card(text=self.heard, small="You")
        if self._hovered is not None and now - self._hovered > HINT_SECONDS:
            return Card(text="I’m listening. Click me to stop." if self.talking else "Click me to talk. Right-click for more.", dim=True)
        if self.reports and not self.talking:  # last of all, and never over a film
            return next(reversed(self.reports.values()))
        return None

    @property
    def urgent(self) -> bool:
        """It waits for your answer, so it is shown wherever the creature is."""
        return bool(self.waiting or self.menu)


# ---- how it looks ---------------------------------------------------------------------
@dataclass
class Plan:
    wide: float
    high: float
    lines: list[tuple[str, float, tuple, bool, float, float]]  # words, size, colour, bold, from the top, how high
    boxes: list[tuple[Button, tuple[float, float, float, float]]]

    def at(self, x: float, y: float) -> Button | None:
        return next((b for b, (left, top, right, bottom) in self.boxes if left <= x < right and top <= y < bottom), None)


def arrange(card: Card, measure: Callable[..., tuple[float, float]]) -> Plan:
    """Where everything goes. measure(words, size, wide, high, bold) says how much room words take."""
    if card.menu and not card.head:
        boxes = [(b, (6, 6 + i * 36, 214, 42 + i * 36)) for i, b in enumerate(card.buttons)]
        return Plan(220, 12 + 36 * len(boxes), [], boxes)
    written = [(card.small, 13, PALE, False), (card.head, 16, INK, True), (card.text, 14 if card.head else 15, DIM if card.dim else INK, False)]
    written = [w for w in written if w[0]]
    pads = [measure(b.says, 14, bold=True)[0] + 30 for b in card.buttons]
    inner = min(MOST, max(LEAST, sum(pads) + 8 * (len(pads) - 1), *(measure(words, size, bold=bold)[0] + 3 for words, size, _, bold in written)))
    y, lines = PAD - 2, []
    for words, size, colour, bold in written:
        high = measure(words, size, inner, 40 if colour == PALE else HIGHEST, bold)[1]
        lines.append((words, size, colour, bold, y, high))
        y += high + 3
    boxes, wide = [], inner + 2 * PAD
    if card.buttons:
        y, x = y + 9, wide - PAD - sum(pads) - 8 * (len(pads) - 1)
        for b, pad in zip(card.buttons, pads):
            boxes.append((b, (x, y, x + pad, y + 34)))
            x += pad + 8
        y += 34 + 3
    return Plan(wide, y + PAD - 4, lines, boxes)


def beside(plan: Plan, x: float, y: float, above: float, below: float, work: tuple[float, float, float, float]) -> tuple[float, float, bool]:
    """Its upper left corner, over the creature at x, y if there is room, else under it. And whether it is under it."""
    left, top, right, bottom = work
    under = y - above - TIP - plan.high < top + 6
    return min(max(x - plan.wide / 2, left + 10), right - plan.wide - 10), min(y + below + TIP, bottom - plan.high - 6) if under else y - above - TIP - plan.high, under


def draw(card: Card, plan: Plan, c: Canvas, tip: float, under: bool, over: Button | None) -> None:
    """With its upper left corner at 0, 0. tip: where the creature is, from the left."""
    w, h, tip = plan.wide, plan.high, min(max(tip, 28), plan.wide - 28)
    shape = lambda: c.slab(0, 0, w, h, 17, (tip, -TIP if under else h + TIP))
    for thick, strength in ((14, 0.05), (9, 0.08), (5, 0.12)):
        shape().stroke((98, 80, 255), thick, strength)
    shape().fade((0, -TIP - 1), (0, h + TIP + 1), [(0, (41, 32, 84), 0.97), (1, (20, 18, 44), 0.97)])
    shape().stroke((160, 142, 255), 1, 0.55)
    for words, size, colour, bold, top, high in plan.lines:
        c.write(words, size, PAD, top, w - 2 * PAD + 2, high + 1, colour, bold=bold)
    for button, (left, top, right, bottom) in plan.boxes:
        if card.menu and not card.head:
            if button is over:
                c.slab(left, top, right, bottom, 11).fill((150, 125, 255), 0.3)
            c.write(button.says, 15, left + 12, top + 7, right - left - 20, bottom - top - 8, INK)
            continue
        shape = c.slab(left, top, right, bottom, (bottom - top) / 2)
        if button.strong:
            shape.fade((left, top), (right, bottom), [(0, (122, 77, 255), 1), (1, (53, 102, 245), 1)])
        else:
            shape.fill((255, 255, 255), 0.1)
        if button is over:
            shape.fill((255, 255, 255), 0.14)
        c.write(button.says, 14, left, top - 1, right - left, bottom - top, INK, bold=True, middle=True)
