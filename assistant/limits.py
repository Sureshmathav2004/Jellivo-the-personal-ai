"""What is left of your Claude plan. Claude Code says so with each answer, and also when it is only asked, which uses nothing of the plan. From that comes
what you see and hear: how much is left and until when, a warning before a big job, a word when it gets low, and one when it is full again."""

from __future__ import annotations

import datetime as dt
import json
import re
import statistics
import time
from pathlib import Path
from typing import Callable

from . import reminders

NOW, WEEK = "five_hour", "seven_day"  # the two limits that every plan has, as Claude Code calls them
LOW = 0.85  # so much of a limit is used: it has to last, so the light Claude does everything
TIGHT, USUAL = 0.2, 0.1  # with less than this left, a big job may not fit. So much one uses, until there is experience
REMEMBERED = 5  # big jobs
SAME_SECONDS = 1800  # the end of a limit is said a little differently each time
OLD_SECONDS = 1800  # after that, what is left may have changed: your other Claude apps use the same limit

_MINE = r"(?:(?:my|the|your|our) )?"
_LIMIT = r"(?:limits?|usage|credits?|quota|tokens?|allowance)"
_HAVE = r"(?:(?:is|are|do i have|did i|have i|have i got|i have|i['’]?ve got|do we have|we have|have we got) )?(?:still )?"
_FROM_CLAUDE = r"(?: (?:from|of|for|on|in|with) claude)?"  # ASKED is matched against a request in small letters, without "please"
ASKED = (rf"(?:(?:check|see|look|tell me|show me|say|do you know) )?(?:how (?:much|many)|what(?: percent(?:age)?)?)(?: of)? {_MINE}(?:claude )?{_LIMIT}{_FROM_CLAUDE} {_HAVE}(?:left|remaining|used){_FROM_CLAUDE}"
         rf"|(?:(?:check|tell me|show me) )?how much claude {_HAVE}left|how much (?:do i have|have i got|is) left{_FROM_CLAUDE.replace(')?', ')')}"
         rf"|(?:what['’]?s|what is|how much is) (?:still )?left (?:of|from|on|in) {_MINE}(?:claude )?{_LIMIT}{_FROM_CLAUDE}"
         rf"|(?:(?:what['’]?s|what is|check|show(?: me)?|tell me|how['’]?s|how is) )?{_MINE}claude {_LIMIT}(?: (?:now|left|remaining))?"
         rf"|when (?:does|do|is|will|are) {_MINE}(?:claude )?{_LIMIT}{_FROM_CLAUDE} (?:be )?(?:reset|resets|renew|back|come back|full again|end)(?: again)?")


def _part(value) -> float | None:
    return max(0.0, min(1.0, float(value))) if isinstance(value, (int, float)) else None


def _moment(value) -> float:
    """Seconds, or a date such as 2026-12-26T14:20:00Z."""
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return dt.datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return 0.0


def ends(text: str, now: float) -> float:
    """When it is over, from what Claude Code says as it refuses: "resets 9:30pm (Europe/London)" or "reached|1766700000"."""
    if stamp := re.search(r"\|(\d{10})\b", text):
        return float(stamp[1])
    if not (clock := re.search(r"resets?(?: at)? (\d{1,2})(?::(\d\d))? ?(am|pm)\b", text, re.I)):
        return 0.0
    at = dt.datetime.fromtimestamp(now).replace(hour=int(clock[1]) % 12 + 12 * (clock[3].lower() == "pm"), minute=int(clock[2] or 0), second=0, microsecond=0)
    return (at if at.timestamp() > now else at + dt.timedelta(days=1)).timestamp()


def when(at: float, now: float | None = None) -> str:
    """"2:20 pm", or "Monday at 9 am"."""
    return re.sub(r"^(?:today at|on) ", "", reminders.spoken(round(at / 60) * 60, now=now))


class Limits:
    def __init__(self, folder: Path, show: Callable[[dict], None] = lambda card: None, clock: Callable[[], float] = time.time):
        self.file, self.show, self.clock = Path(folder) / "limits.json", show, clock
        self.known: dict[str, list[float]] = {}  # for each limit, how much of it is used and when it ends. 0: not known
        self.told = 0.0  # when Claude Code last said so
        self.warned: dict[str, float] = {}  # which end you have been told about already
        self.jobs: list[float] = []  # how much the last big jobs used
        self.waits: list = []  # when it is full again, and the job that waits for it
        self._before: list[float] | None = None
        self._shown: dict | None = None
        try:
            for name, value in json.loads(self.file.read_text("utf-8")).items():
                if name in ("known", "told", "warned", "jobs", "waits") and type(value) is type(getattr(self, name)):
                    setattr(self, name, value)
        except (OSError, ValueError, AttributeError):
            pass

    # ---- what Claude Code says -------------------------------------------------
    def heard(self, info: dict) -> None:
        """What comes with an answer."""
        windows = {n: w for n, w in (info.get("unifiedWindows") or {}).items() if isinstance(w, dict)}
        for name, w in windows.items():
            self._know(name, _part(w.get("utilization")), w.get("resetsAt"))
        name = info.get("rateLimitType") or NOW
        if info.get("status") == "rejected":
            self._know(name, 1.0, info.get("resetsAt"))
        elif not windows:  # an older Claude Code. When there is little left, it says only that
            self._know(name, _part(info.get("utilization")) or (LOW if info.get("status") == "allowed_warning" else None), info.get("resetsAt"))
        self._keep()

    def answered(self, usage: dict) -> None:
        """What comes when it is only asked."""
        for name, w in (usage.get("rate_limits") or {}).items():
            if isinstance(w, dict) and isinstance(w.get("utilization"), (int, float)):
                self._know(name, _part(w["utilization"] / 100), w.get("resets_at"))
        self._keep()

    def _know(self, name: str, used: float | None, until) -> None:
        if used is not None and name.startswith((NOW, WEEK)):
            self.known[name], self.told = [used, _moment(until)], self.clock()

    def refused(self, text: str, job: str = "") -> None:
        """Claude Code did nothing, because a limit is full."""
        now = self.clock()
        full = max((until for used, until in self.known.values() if used >= 0.99 and until > now), default=0.0)
        until = full or ends(text, now)
        if not full:
            self._know(WEEK if "week" in text.lower() else NOW, 1.0, until)
        if until:
            self.waits = [until, job]
        self._keep()

    def _keep(self) -> None:
        try:
            self.file.write_text(json.dumps({n: getattr(self, n) for n in ("known", "told", "warned", "jobs", "waits")}), "utf-8")
        except OSError as error:
            print("limits:", error)
        self.tell()

    # ---- what is left ----------------------------------------------------------
    def used(self, name: str) -> float | None:
        used, until = self.known.get(name) or (None, 0.0)
        return 0.0 if until and until <= self.clock() else used  # it has ended, so a new one begins with the next request

    def left(self) -> float | None:
        """Of the one that ends first by the look of it."""
        shares = [1 - u for name in (NOW, WEEK) if (u := self.used(name)) is not None]
        return min(shares, default=None)

    def nearly_used(self) -> bool:
        """Whether so much is gone that the rest has to last."""
        return any((self.used(name) or 0) >= LOW for name in self.known)

    def _until(self, name: str) -> str:
        until = (self.known.get(name) or [0, 0.0])[1]
        return when(until, self.clock()) if until > self.clock() else ""

    def _back(self, name: str) -> str:
        """"at 2:20 pm", or "on Monday at 9 am"."""
        until = (self.known.get(name) or [0, 0.0])[1]
        return reminders.spoken(round(until / 60) * 60, now=self.clock()).removeprefix("today ") if until > self.clock() else ""

    def _tightest(self) -> str:
        return max((n for n in (NOW, WEEK) if self.used(n) is not None), key=self.used, default="")

    def card(self) -> dict:
        """For the page."""
        rows = [{"name": label, "left": self._percent(name), "until": self._back(name)} for name, label in ((NOW, "Now"), (WEEK, "This week")) if self.used(name) is not None]
        return {"t": "limit", "left": min((r["left"] for r in rows), default=None), "low": self.nearly_used(), "rows": rows}

    def tell(self) -> None:
        if (card := self.card()) != self._shown:
            self._shown = card
            self.show(card)

    def _percent(self, name: str) -> int:
        share = 1 - (self.used(name) or 0)
        return round(100 * share) if share > 0.01 else int(share > 0.001)  # "0%" only when it is really over

    def said(self) -> str:
        """When you ask."""
        if self.left() is None:
            return "I don’t know that yet. Claude tells me with its next answer."
        parts = [f"{self._percent(n)}% of your Claude limit {'for this week ' if n == WEEK else ''}is left{f' until {u}' if (u := self._until(n)) else ''}." for n in (NOW, WEEK) if self.used(n) is not None]
        old = f"When Claude last told me, {reminders.spoken(self.told, now=self.clock())}, it was like this: " if self.clock() - self.told > OLD_SECONDS and any(self._until(n) for n in self.known) else ""
        return old + " ".join(parts)

    # ---- when it matters -------------------------------------------------------
    def warning(self) -> str:
        """Before a big job, if what is left may not be enough for it."""
        left, usual = self.left(), statistics.median(self.jobs) if self.jobs else USUAL
        if left is None or left > max(TIGHT, 1.5 * usual):
            return ""
        name = self._tightest()
        until = f" until {u}" if (u := self._until(name)) else ""
        return f"Only {self._percent(name)}% of your Claude limit is left{until}, so it may run out before I’m done. Then I stop, and go on when you tell me to."

    def hint(self) -> str:
        """For Claude, with each request."""
        if self.left() is None or self.left() > TIGHT:
            return ""
        name = self._tightest()
        return (f" [Only {self._percent(name)}% of my Claude limit is left{f' until {u}' if (u := self._until(name)) else ''}, so take as few steps as you can. Before something that takes many steps, "
                "such as a long game, tell me that and ask whether to begin]")

    def alarm(self, light: bool) -> str:
        """Once for each limit, when it gets low."""
        for name in (WEEK, NOW):
            used, until = self.used(name), (self.known.get(name) or [0, 0.0])[1]
            if used is None or used < LOW or abs(until - self.warned.get(name, -SAME_SECONDS)) < SAME_SECONDS:
                continue
            self.warned[name] = until
            self._keep()
            u = self._until(name)
            return (f"By the way, {self._percent(name)}% of your Claude limit {'for this week ' if name == WEEK else ''}is left{f' until {u}' if u else ''}."
                    + (f" {'Until then' if u else 'For now'} I use the light Claude for everything." if light else ""))
        return ""

    def turned(self) -> tuple[str, str]:
        """Whether a full limit has just ended. If so, what to tell you, and the job that waits for it."""
        self.tell()  # the page shows a new one as soon as it begins
        if not self.waits or self.clock() < self.waits[0]:
            return "", ""
        job, self.waits = self.waits[1], []
        self._keep()
        return "Your Claude limit is full again." + (f" Say “go on with the job”, and I’ll finish it: {job}." if job else ""), job

    # ---- how much a big job uses -----------------------------------------------
    def begin(self) -> None:
        self._before = list(self.known[NOW]) if self.used(NOW) else None

    def finish(self, whole: bool) -> str:
        """After a big job. Other things that used the plan meanwhile are in it too."""
        before, self._before = self._before, None
        after = self.known.get(NOW)
        if not before or not after or abs(after[1] - before[1]) > SAME_SECONDS or (spent := after[0] - before[0]) < 0.005:
            return ""
        if whole:
            self.jobs = [*self.jobs, round(spent, 3)][-REMEMBERED:]
            self._keep()
        return f"about {max(1, round(100 * spent))}% of your Claude limit"
