"""What you always do right after opening something, such as choosing your profile in Chrome. When that has happened a few times, Jellivo offers to do both.

It only offers: nothing is done by itself before you have said yes, and what you turn down is never offered again. If the second part isn't there, because
Chrome was open already for example, it is simply left out.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time

from .memory import SECRET

SOON_SECONDS = 90  # later than that, it was a new idea
TIMES = 3  # so often before it offers anything
PART = 3  # and at least every third time that you opened it
MOST_STEPS = 3
OPENS = {"open_app", "open_url"}
GOES_ON = {"click", "open_app", "open_url", "open_file"}
KEPT_DAYS = 60
ANSWER_SECONDS = 600
SEEN, OFFERED, ON, NEVER = "seen", "offered", "on", "never"


def opened(step: dict) -> str:
    """What was opened, however it was called: "Google Chrome" and "Chrome" are the same."""
    if step["tool"] == "open_app":
        return " ".join(w for w in re.findall(r"\w+", str(step["args"].get("name", "")).lower()) if w not in ("google", "microsoft", "the", "app"))
    if step["tool"] == "open_url":
        return re.sub(r"^\w+://(?:www\.)?|/+$", "", str(step["args"].get("url", "")).lower())
    return ""


def shape(steps: list[dict]) -> str:
    return json.dumps([[s["tool"], {k: v for k, v in s["args"].items() if k != "what"}] for s in steps], sort_keys=True).casefold()


class Chains:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS chains(id INTEGER PRIMARY KEY, first TEXT, name TEXT, steps TEXT, shape TEXT, times INTEGER, state TEXT, ts REAL, UNIQUE(first, shape))")
        db.execute("CREATE TABLE IF NOT EXISTS openings(what TEXT PRIMARY KEY, times INTEGER)")
        db.execute("DELETE FROM chains WHERE state = ? AND ts < ?", (SEEN, time.time() - KEPT_DAYS * 86400))
        db.commit()
        self._before: tuple[str, str, float] = ("", "", 0.0)  # what the last request opened, what you call it, and when
        self._ran: tuple[int, float] = (0, 0.0)
        self._offer: tuple[int, float] = (0, 0.0)

    def _rows(self, where: str, *given) -> list[dict]:
        names = ("id", "first", "name", "steps", "times", "state")
        return [dict(zip(names, r)) | {"steps": json.loads(r[3])} for r in self.db.execute(f"SELECT {', '.join(names)} FROM chains WHERE {where}", given)]

    def seen(self, steps: list[dict], clean: bool) -> dict | None:
        """A request is done. What comes back is worth offering: {"id", "text"}."""
        (first, name, when), now = self._before, time.monotonic()
        self._before = "", "", 0.0
        steps = [s for s in steps if s["tool"] != "wait"]
        offer = None
        if clean and first and steps and now - when < SOON_SECONDS and len(steps) <= MOST_STEPS and all(s["tool"] in GOES_ON for s in steps) and not SECRET.search(json.dumps(steps)):
            offer = self._again(first, name, steps)
        if clean and len(steps) == 1 and (what := opened(steps[0])):
            self.db.execute("INSERT INTO openings VALUES(?, 1) ON CONFLICT(what) DO UPDATE SET times = times + 1", (what,))
            self.db.commit()
            self._before = what, str(steps[0]["args"].get("name") or what), now
        return offer

    def _again(self, first: str, name: str, steps: list[dict]) -> dict | None:
        if opened(steps[0]) == first:
            return None
        self.db.execute("INSERT INTO chains(first, name, steps, shape, times, state, ts) VALUES(?,?,?,?,1,?,?) ON CONFLICT(first, shape) DO UPDATE SET times = times + 1, ts = excluded.ts",
                        (first, name, json.dumps(steps), shape(steps), SEEN, time.time()))
        self.db.commit()
        [chain] = self._rows("first = ? AND shape = ?", first, shape(steps))
        often = self.db.execute("SELECT times FROM openings WHERE what = ?", (first,)).fetchone()[0]
        if chain["state"] != SEEN or chain["times"] < TIMES or chain["times"] * PART < often or self._rows("first = ? AND state = ?", first, ON):
            return None
        self._state(chain["id"], OFFERED)
        self._offer = chain["id"], time.monotonic()
        return {"id": chain["id"], "text": self.said(chain)}

    @staticmethod
    def said(chain: dict) -> str:
        """For you to read."""
        does = [f"click “{s['args']['name'][:40]}”" if s["tool"] == "click" else f"open {str(s['args'].get('name') or s['args'].get('url') or s['args'].get('path'))[:40]}" for s in chain["steps"]]
        return f"After opening {chain['name'][:40]}: {', then '.join(does)}"

    def _state(self, number: int, state: str) -> None:
        self.db.execute("UPDATE chains SET state = ? WHERE id = ?", (state, number))
        self.db.commit()

    def settle(self, number: int, on: bool) -> None:
        """Your answer to the offer."""
        self._state(number, ON if on else NEVER)
        self._offer = 0, 0.0

    @property
    def offered(self) -> int:
        """What you may be answering when you say "yes, always"."""
        number, when = self._offer
        return number if time.monotonic() - when < ANSWER_SECONDS else 0

    def follows(self) -> dict | None:
        """What to do now, right after something was opened."""
        first = self._before[0]
        return next(iter(self._rows("first = ? AND state = ?", first, ON)), None) if first else None

    def ran(self, number: int) -> None:
        self._before = "", "", 0.0
        self._ran = number, time.monotonic()

    def doubt(self, within: float) -> bool:
        """You say that this was wrong."""
        number, when = self._ran
        if not number or time.monotonic() - when > within:
            return False
        self._ran = 0, 0.0
        self._state(number, NEVER)
        return True

    def listed(self) -> list[dict]:
        return [{"id": -c["id"], "said": self.said(c), "used": 0} for c in self._rows("state = ?", ON)]

    def forget(self, number: int | None = None) -> None:
        if number is not None:
            return self._state(number, NEVER)
        self.db.execute("DELETE FROM chains")
        self.db.execute("DELETE FROM openings")
        self.db.commit()
