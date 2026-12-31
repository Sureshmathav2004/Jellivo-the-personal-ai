"""What the assistant remembers: facts, preferences, learned how-tos, reminders, what it did, and what went wrong. It all stays in one file on
the laptop, and what you delete is overwritten there."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlsplit

# About you, people you mention, how you like things, what you mean by your words, and how you do things.
KINDS = ("fact", "person", "preference", "meaning", "how-to")  # and "routine": steps that can be repeated as they are
# Never kept, whoever asks for it: passwords, codes and bank details.
SECRET = re.compile(r"\b(?:password|passcode|passphrase|passwort|pin(?: code| number)?|cvv|cvc|security code|sort code|account number|card number|iban|api key|"
                    r"recovery (?:key|code|phrase)|seed phrase|token)\b[^.]{0,30}?(?:\bis\b|\bare\b|[:=“\"'])|\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,}|\b(?:\d[ -]?){13,19}\b|"
                    r"\b\d\d-\d\d-\d\d\b[^.]*\b\d{8}\b|\bsk-[\w-]{16,}|\b(?:password|passcode|pin|cvv|iban|sort code)\b[^.]*\d{3,}", re.I)
OPENED = re.compile(r"(?:opened|switched to) (.+?)(?:, but .*)?")
HABIT, OFTEN = 3, 3  # how often something is a habit, and a job worth a routine
KEEP_CONVERSATION_DAYS = 90
# Who, in the talk. The AI reads the first two again. The others are for you: plain commands, what was done, and reminders that rang.
SAID, QUICK, DID, RANG = ("user", "assistant"), "quick", "did", "rang"
STARTS = "SELECT rowid FROM talk WHERE who IN ('user', 'quick', 'rang')"
MODES = {  # to begin with. You can change them in Settings, or by asking
    "study mode": (30, ["https://www.youtube.com/@LofiGirl/live"]),
    "work mode": (20, ["https://calendar.google.com", "https://mail.google.com"]),
    "movie mode": (70, ["https://www.netflix.com"]),
}


def mode_steps(volume: int | None, opens: list[str]) -> list[dict]:
    """A mode is a routine that only sets the volume and opens apps or websites."""
    steps = [] if volume is None else [{"tool": "sound", "args": {"action": "set", "volume": min(max(int(volume), 0), 100)}}]
    for thing in filter(None, (o.strip() for o in opens)):
        site = "." in thing and " " not in thing
        steps.append({"tool": "open_url", "args": {"url": thing if "://" in thing else f"https://{thing}"}} if site else {"tool": "open_app", "args": {"name": thing}})
    return steps


def as_mode(steps: list[dict]) -> dict | None:
    """The other way round, if these steps are no more than that."""
    volume, opens = None, []
    for step in steps:
        tool, args = step["tool"], step["args"]
        if tool == "sound" and args.get("action") == "set" and volume is None:
            volume = args.get("volume")
        elif tool in ("open_app", "open_url"):
            opens.append(args.get("name") or args.get("url", "").removeprefix("https://"))
        else:
            return None
    return {"volume": volume, "opens": opens}


class Memory:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS notes(
                id INTEGER PRIMARY KEY, kind TEXT, text TEXT UNIQUE, updated REAL);
            CREATE TABLE IF NOT EXISTS talk(ts REAL, who TEXT, text TEXT);
            CREATE TABLE IF NOT EXISTS wrong(id INTEGER PRIMARY KEY, ts REAL, place TEXT, asked TEXT, did TEXT, answer TEXT, meant TEXT);
            CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY, at REAL, text TEXT, every TEXT);
            CREATE TABLE IF NOT EXISTS meetings(id INTEGER PRIMARY KEY, at REAL, title TEXT, link TEXT, account TEXT, browser TEXT, notes_in TEXT, every TEXT, name TEXT);
            CREATE TABLE IF NOT EXISTS watches(id INTEGER PRIMARY KEY, what TEXT, how TEXT, args TEXT, since REAL);
            CREATE TABLE IF NOT EXISTS put_aside(what TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS phones(endpoint TEXT PRIMARY KEY, p256dh TEXT, auth TEXT);
            PRAGMA secure_delete = ON;
            """
        )
        self.place = "laptop"  # where you are talking now
        self.rang = ""  # the last reminder that rang
        for table, column in (("notes", "steps"), ("talk", "place"), ("talk", "how"), ("wrong", "how")):
            if column not in [c[1] for c in self.db.execute(f"PRAGMA table_info({table})")]:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
        self.db.execute("DELETE FROM talk WHERE ts < ?", (time.time() - KEEP_CONVERSATION_DAYS * 86400,))
        self.db.commit()

    def first_modes(self) -> None:
        """The ready-made ones, once, so that one you delete stays away."""
        if self.db.execute("PRAGMA user_version").fetchone()[0] < 1:
            for name, how in MODES.items():
                if not self.named(name):
                    self.remember(name, steps=mode_steps(*how))
            self.db.execute("PRAGMA user_version = 1")
            self.db.commit()

    def remember(self, text: str, kind: str = "fact", replaces: int | None = None, steps: list[dict] | None = None) -> int:
        """Save a note. `replaces` updates an outdated one, so memory improves instead of piling up."""
        text = " ".join(text.split())
        if not text:
            raise ValueError("nothing to remember")
        if SECRET.search(text):
            raise ValueError("passwords, codes and bank details are never saved. Tell them so")
        kind = "routine" if steps else kind if kind in KINDS else "fact"
        if replaces is not None:
            self.db.execute("DELETE FROM notes WHERE id = ?", (replaces,))
        self.db.execute(
            "INSERT INTO notes(kind, text, updated, steps) VALUES(?,?,?,?) "
            "ON CONFLICT(text) DO UPDATE SET kind = excluded.kind, updated = excluded.updated, steps = excluded.steps",
            (kind, text, time.time(), json.dumps(steps) if steps else None),
        )
        self.db.commit()
        return self.db.execute("SELECT id FROM notes WHERE text = ?", (text,)).fetchone()[0]

    def note(self, note_id: int) -> dict | None:
        row = self.db.execute("SELECT id, kind, text, updated, steps FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(zip(("id", "kind", "text", "updated", "steps"), row)) if row else None

    def put_back(self, note: dict) -> None:
        """As it was, with the same number."""
        self.db.execute("INSERT OR REPLACE INTO notes(id, kind, text, updated, steps) VALUES(:id, :kind, :text, :updated, :steps)", note)
        self.db.commit()

    def change(self, note_id: int, text: str) -> None:
        """You corrected a note."""
        note = self.note(note_id)
        if note and not note["steps"]:
            self.forget(note_id)
            try:
                self.remember(text, note["kind"])
            except ValueError:
                self.put_back(note)
                raise

    def forget_me(self) -> None:
        """Everything about you. The modes and routines stay."""
        self.db.execute("DELETE FROM notes WHERE steps IS NULL")
        self.db.executemany("INSERT OR IGNORE INTO put_aside VALUES(?)", [(f"habit {h['what'].lower()}",) for h in self.habits(1000)])
        self.db.commit()

    def forget(self, note_id: int) -> bool:
        gone = self.db.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount
        self.db.commit()
        return bool(gone)

    def routine(self, note_id: int) -> list[dict]:
        row = self.db.execute("SELECT steps FROM notes WHERE id = ? AND steps IS NOT NULL", (note_id,)).fetchone()
        if not row:
            raise LookupError("there is no routine with that number")
        return json.loads(row[0])

    def notes(self, limit: int = 200) -> list[dict]:
        rows = self.db.execute("SELECT id, kind, text FROM notes ORDER BY updated DESC LIMIT ?", (limit,))
        return [dict(zip(("id", "kind", "text"), r)) for r in rows]

    def named(self, said: str) -> dict | None:
        """The routine with this name, if it needs nothing more to run."""
        for number, name, steps in self.db.execute("SELECT id, text, steps FROM notes WHERE steps IS NOT NULL AND steps NOT LIKE '%{blank}%'"):
            if _plain(name) == _plain(said):
                return {"id": number, "name": name}
        return None

    def ready(self) -> list[dict]:
        """All the routines that need nothing more to run."""
        return [{"id": i, "name": name} for i, name in self.db.execute("SELECT id, text FROM notes WHERE steps IS NOT NULL AND steps NOT LIKE '%{blank}%'")]

    def routines(self) -> list[dict]:
        """For Settings, oldest first."""
        rows = self.db.execute("SELECT id, text, steps FROM notes WHERE steps IS NOT NULL ORDER BY id").fetchall()
        return [{"id": i, "name": name, "steps": len(json.loads(steps)), "mode": as_mode(json.loads(steps))} for i, name, steps in rows]

    def set_mode(self, number: int, volume: int | None, opens: list[str]) -> None:
        self.db.execute("UPDATE notes SET steps = ? WHERE id = ? AND steps IS NOT NULL", (json.dumps(mode_steps(volume, opens)), number))
        self.db.commit()

    def log(self, who: str, text: str, how: str = "") -> int:
        """Write down what was said or done, and return its number. how: what a step aimed at and what it hit, to repeat it when it was wrong."""
        if not text.strip():
            return 0
        number = self.db.execute("INSERT INTO talk(ts, who, text, place, how) VALUES(?,?,?,?,?)", (time.time(), who, text.strip(), self.place, how or None)).lastrowid
        self.db.commit()
        return number

    # ---- how you work ------------------------------------------------------------
    def habits(self, limit: int = 8) -> list[dict]:
        """The apps and websites that were opened most often for you, as the history has it."""
        count, names, aside = {}, {}, self._put_aside("habit ")
        for (text,) in self.db.execute("SELECT text FROM talk WHERE who = ? AND (text LIKE 'opened %' OR text LIKE 'switched to %')", (DID,)):
            if found := OPENED.fullmatch(text):
                name = urlsplit(found[1]).netloc.removeprefix("www.") if "://" in found[1] else found[1].rpartition(" - ")[2].strip()
                key = name.lower()
                if name and len(name) < 60 and key not in aside:
                    names.setdefault(key, name)
                    count[key] = count.get(key, 0) + 1
        often = sorted((k for k in count if count[k] >= HABIT), key=count.get, reverse=True)
        return [{"what": names[k], "times": count[k]} for k in often[:limit]]

    def put_aside(self, what: str) -> None:
        """Don't bring this up again."""
        self.db.execute("INSERT OR IGNORE INTO put_aside VALUES(?)", (what.lower(),))
        self.db.commit()

    def _put_aside(self, kind: str) -> set[str]:
        return {w.removeprefix(kind) for (w,) in self.db.execute("SELECT what FROM put_aside WHERE what LIKE ?", (f"{kind}%",))}

    def corrections(self, limit: int = 10) -> list[tuple[str, str]]:
        """What you said, and what you really meant, newest first."""
        return self.db.execute("SELECT asked, meant FROM wrong WHERE meant != '' ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()

    def corrected(self, said: str) -> bool:
        return any(_plain(asked) == _plain(said) for asked, _ in self.corrections())

    def often(self, said: str) -> list[str] | None:
        """What was done the last time for a request that you make again and again, if it takes several steps and hasn't got a routine yet."""
        if len(said) > 200 or len(said.split()) < 2 or self.named(said) or _plain(said) in self._put_aside("offer "):
            return None
        same = [h for h in self.history(1000) if _plain(h["asked"]) == _plain(said) and len(h["did"]) > 1]
        return same[0]["did"] if len(same) + 1 >= OFTEN else None

    def offered(self, said: str) -> None:
        self.put_aside(f"offer {_plain(said)}")

    def relog(self, number: int, who: str | None) -> None:
        """It turned out to be something else, or (None) nothing at all."""
        if who:
            self.db.execute("UPDATE talk SET who = ? WHERE rowid = ?", (who, number))
        else:
            self.db.execute("DELETE FROM talk WHERE rowid = ?", (number,))
        self.db.commit()

    def recent(self, limit: int = 12) -> list[tuple[str, str]]:
        rows = self.db.execute("SELECT who, text FROM talk WHERE who IN (?, ?) ORDER BY rowid DESC LIMIT ?", (*SAID, limit)).fetchall()
        return rows[::-1]

    # ---- what it did, and what was wrong --------------------------------------
    def history(self, limit: int = 200, number: int | None = None) -> list[dict]:
        """Each request with what was done for it, newest first. Or only the one with this number."""
        if number is not None:
            first, end = number, (self.db.execute(f"{STARTS} AND rowid > ? ORDER BY rowid", (number,)).fetchone() or [None])[0]
        else:
            first, end = (self.db.execute(f"{STARTS} ORDER BY rowid DESC LIMIT 1 OFFSET ?", (limit - 1,)).fetchone() or [0])[0], None
        found: list[dict] = []
        for row, when, who, text, place in self.db.execute(
                "SELECT rowid, ts, who, text, place FROM talk WHERE rowid >= ? AND rowid < ? ORDER BY rowid", (first, end or 1 << 62)):
            if who in ("user", QUICK, RANG) or not found:
                found.append({"id": row, "ts": when, "place": place or "laptop", "asked": text if who in ("user", QUICK) else "", "did": [], "answer": ""})
            if who in (DID, RANG):
                found[-1]["did"].append(text)
            elif who == "assistant":
                if text not in found[-1]["did"]:  # some things say themselves what they did
                    found[-1]["answer"] = f"{found[-1]['answer']} {text}".strip()
        return found[::-1]

    def forget_history(self, number: int | None = None) -> None:
        """One request with everything about it, or all of it."""
        if number is None:
            self.db.execute("DELETE FROM talk")
        else:
            end = self.db.execute(f"{STARTS} AND rowid > ? ORDER BY rowid", (number,)).fetchone()
            self.db.execute("DELETE FROM talk WHERE rowid >= ? AND rowid < ?", (number, end[0] if end else 1 << 62))
        self.db.commit()

    def note_wrong(self, meant: str = "", noted: str = "", number: int | None = None) -> int | None:
        """Put a request on the fix list: this one, or the last one that did or answered something. `noted` marks those that only did this."""
        found = next((h for h in (self.history(number=number) if number is not None else self.history(12))
                      if h["asked"] and (number is not None or (h["did"] or h["answer"]) and noted not in h["did"])), None)
        if not found:
            return None
        known = self.db.execute("SELECT id FROM wrong WHERE ts = ?", (found["ts"],)).fetchone()
        if known:
            if meant:
                self.meant(known[0], meant)
            return known[0]
        end = (self.db.execute(f"{STARTS} AND rowid > ? ORDER BY rowid", (found["id"],)).fetchone() or [1 << 62])[0]
        how = [h for h, in self.db.execute("SELECT how FROM talk WHERE rowid >= ? AND rowid < ? AND how IS NOT NULL ORDER BY rowid", (found["id"], end))]
        number = self.db.execute("INSERT INTO wrong(ts, place, asked, did, answer, meant, how) VALUES(?,?,?,?,?,?,?)", (
            found["ts"], found["place"], found["asked"], json.dumps(found["did"]), found["answer"], meant, json.dumps(how))).lastrowid
        self.db.commit()
        return number

    def meant(self, number: int, text: str) -> None:
        self.db.execute("UPDATE wrong SET meant = ? WHERE id = ?", (text.strip(), number))
        self.db.commit()

    def wrongs(self) -> list[dict]:
        rows = self.db.execute("SELECT id, ts, place, asked, did, answer, meant, how FROM wrong ORDER BY ts DESC")
        return [dict(zip(("id", "ts", "place", "asked", "did", "answer", "meant", "how"), (*r[:4], json.loads(r[4]), *r[5:7], json.loads(r[7] or "[]")))) for r in rows]

    def forget_wrong(self, number: int | None = None) -> None:
        self.db.execute("DELETE FROM wrong" + (" WHERE id = ?" if number is not None else ""), (number,) if number is not None else ())
        self.db.commit()

    # ---- reminders ---------------------------------------------------------------
    def remind(self, at: float, text: str, every: str = "") -> int:
        text = " ".join(text.split())[:300]
        if not text:
            raise ValueError("say what the reminder is about")
        number = self.db.execute("INSERT INTO reminders(at, text, every) VALUES(?,?,?)", (at, text, every)).lastrowid
        self.db.commit()
        return number

    def reminders(self, until: float | None = None) -> list[dict]:
        rows = self.db.execute("SELECT id, at, text, every FROM reminders WHERE at <= ? ORDER BY at", (until or 1e12,))
        return [dict(zip(("id", "at", "text", "every"), r)) for r in rows]

    def cancel_reminder(self, number: int) -> bool:
        gone = self.db.execute("DELETE FROM reminders WHERE id = ?", (number,)).rowcount
        self.db.commit()
        return bool(gone)

    def move_reminder(self, number: int, at: float) -> None:
        self.db.execute("UPDATE reminders SET at = ? WHERE id = ?", (at, number))
        self.db.commit()

    # ---- meetings ------------------------------------------------------------------
    def plan_meeting(self, at: float, title: str, link: str, account: str = "", browser: str = "", notes_in: str = "notepad", every: str = "", name: str = "") -> int:
        number = self.db.execute("INSERT INTO meetings(at, title, link, account, browser, notes_in, every, name) VALUES(?,?,?,?,?,?,?,?)", (at, title, link, account, browser, notes_in, every, name)).lastrowid
        self.db.commit()
        return number

    def meetings(self, until: float | None = None) -> list[dict]:
        names = ("id", "at", "title", "link", "account", "browser", "notes_in", "every", "name")
        return [dict(zip(names, row)) for row in self.db.execute(f"SELECT {', '.join(names)} FROM meetings WHERE at <= ? ORDER BY at", (until or 1e12,))]

    def cancel_meeting(self, number: int) -> bool:
        gone = self.db.execute("DELETE FROM meetings WHERE id = ?", (number,)).rowcount
        self.db.commit()
        return bool(gone)

    def move_meeting(self, number: int, at: float) -> None:
        self.db.execute("UPDATE meetings SET at = ? WHERE id = ?", (at, number))
        self.db.commit()

    # ---- "tell me when it's done" --------------------------------------------------
    def watch(self, what: str, how: str, args: dict) -> int:
        number = self.db.execute("INSERT INTO watches(what, how, args, since) VALUES(?,?,?,?)", (what, how, json.dumps(args), time.time())).lastrowid
        self.db.commit()
        return number

    def watches(self) -> list[dict]:
        rows = self.db.execute("SELECT id, what, how, args, since FROM watches ORDER BY id")
        return [dict(zip(("id", "what", "how", "args", "since"), (*r[:3], json.loads(r[3]), r[4]))) for r in rows]

    def watched(self, number: int, args: dict) -> None:
        self.db.execute("UPDATE watches SET args = ? WHERE id = ?", (json.dumps(args), number))
        self.db.commit()

    def unwatch(self, number: int) -> bool:
        gone = self.db.execute("DELETE FROM watches WHERE id = ?", (number,)).rowcount
        self.db.commit()
        return bool(gone)

    def phones(self) -> list[tuple[str, str, str]]:
        """Where reminders go, and the keys that only that phone can open them with."""
        return self.db.execute("SELECT endpoint, p256dh, auth FROM phones").fetchall()

    def add_phone(self, endpoint: str, p256dh: str, auth: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO phones VALUES(?,?,?)", (endpoint, p256dh, auth))
        self.db.commit()

    def forget_phones(self, endpoint: str | None = None) -> None:
        self.db.execute("DELETE FROM phones" + (" WHERE endpoint = ?" if endpoint else ""), (endpoint,) if endpoint else ())
        self.db.commit()

    def recall(self, query: str, limit: int = 12) -> list[str]:
        """Notes and past talk that share the most words with the query."""
        words = {w for w in re.findall(r"\w+", query.lower()) if len(w) > 2}
        rows = [(f"[{k} #{i}] {t}", t, u + 1e9) for i, k, t, u in self.db.execute("SELECT id, kind, text, updated FROM notes")]
        rows += [
            (f"[{time.strftime('%d %b %Y', time.localtime(ts))}, {who}] {t}", t, ts)
            for ts, who, t in self.db.execute("SELECT ts, who, text FROM talk WHERE who IN (?, ?)", SAID)
        ]
        scored = [(sum(w in t.lower() for w in words), when, label) for label, t, when in rows]
        return [label for score, _, label in sorted(scored, reverse=True)[:limit] if score]

    def as_prompt(self) -> str:
        steps = dict(self.db.execute("SELECT id, steps FROM notes WHERE steps IS NOT NULL AND length(steps) < 700"))
        lines = [f"- #{n['id']} ({n['kind']}) {n['text']}" + (f": {steps[n['id']]}" if n["id"] in steps else "") for n in self.notes()]
        if habits := self.habits():
            lines.append("- They have you open these most: " + ", ".join(f"{h['what']} ({h['times']} times)" for h in habits))
        lines += [f"- When they said “{asked[:120]}”, they meant: {meant[:200]}" for asked, meant in self.corrections()]
        return "\n".join(lines) or "(nothing yet)"


def _plain(name: str) -> str:
    return re.sub(r"\W+", " ", name.lower()).strip()
