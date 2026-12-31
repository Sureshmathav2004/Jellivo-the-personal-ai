"""Tells you when Claude Code has finished, or waits for you, while you do something else: in VS Code, in a terminal or in the Claude app.

Claude Code writes down each step of a session in a file of its own on this laptop. Jellivo only reads what has been added to those files, without the AI, and changes nothing."""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .desktop import TERMINALS

if TYPE_CHECKING:
    from .desktop import Desktop

LOOK_SECONDS = 3
TAIL = 2_000_000  # such a file can grow to hundreds of megabytes, and only its end is needed
LATELY = 15 * 60  # a session in which nothing was written for so long has ended somehow
EARLIER = 12 * 3600
LONG_ENOUGH = 45  # a shorter one you have most likely waited for
SETTLED = 2.5  # after its last words, in case more comes
QUICK = {"Edit", "Write", "MultiEdit", "NotebookEdit", "Read", "Glob", "Grep"}  # these are over at once, so if one isn't, you have to allow it
STUCK_SECONDS = 8
LOOKS_AT = (8, 25, 70)  # a command may just take long. So after so many seconds, the windows are asked whether they show a question
ASKS = {"AskUserQuestion", "ExitPlanMode"}
ALLOW = re.compile(r"do you want to (?:proceed|make this edit|create|allow|run)|allow (?:this|claude to|bash|command)\b.*\?|yes, (?:and )?don.t ask again|(?:allow|run) this (?:bash )?command\??", re.I)
ASKED = (r"(?:(?:tell|let|notify|ping|alert|inform|remind|message) me(?: know)?|say (?:it|so)) (?:when|once|as soon as|after) (?:the )?(?:claude(?: code)?|vs ?code|visual studio(?: code)?)(?:'s)?"
         r"(?: (?:is|has|have|are))?(?: (?:finish(?:es|ed)?|done|completed?s?|ready|over|through))(?: (?:with )?(?:it|the (?:work|task|job|coding)|its (?:work|task|job)|working))?")
EDITORS = {"code.exe", "code - insiders.exe", "cursor.exe", "windsurf.exe", "vscodium.exe", "claude.exe"}
AWAY_SECONDS = 120  # without mouse and keyboard: then your iPhone is told too


@dataclass
class Session:
    at: int = 0  # how far its file has been read
    folder: str = ""
    began: float = 0  # when you asked for what it is doing now. 0: it does nothing
    said: str = ""
    ended: float = 0
    waits: dict[str, tuple[str, float, str]] = field(default_factory=dict)  # tools that haven't answered: which, since when, and what is asked
    told: set[str] = field(default_factory=set)
    looked: int = 0
    who: str = "claude"  # or codex
    last: float = 0  # when it was written to last

    @property
    def project(self) -> str:
        return re.split(r"[\\/]", self.folder.rstrip("\\/"))[-1]


@dataclass
class News:
    kind: str  # finished or asks
    project: str
    text: str
    took: float
    who: str = "claude"

    @property
    def title(self) -> str:
        return f"{self.who.title()} {'has finished' if self.kind == 'finished' else 'needs you'}" + (f" in {self.project}" if self.project else "")


def home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"


def one_sentence(text: str, most: int = 170) -> str:
    """The first sentence that says something, without the signs that make text bold or a list."""
    text = re.sub(r"```.*?(?:```|$)", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    for line in text.splitlines():
        line = re.sub(r"[*`_]{1,3}(?=\S)|(?<=\S)[*`_]{1,3}", lambda m: "_" if m[0] == "_" else "", re.sub(r"^\s*(?:#+|[-*•>]|\d+[.)])\s+", "", line)).strip()
        if len(line.split()) < 3 or line.endswith(":") or line.startswith("|"):
            continue
        first = re.match(r".+?[.!?](?=\s|$)(?<!e\.g\.)(?<!i\.e\.)", line)
        line = first[0] if first and len(first[0].split()) > 2 else line
        return line if len(line) <= most else line[:most].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return ""


def _when(entry: dict) -> float:
    import datetime

    try:
        return datetime.datetime.fromisoformat(str(entry["timestamp"]).replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError):
        return time.time()


def follow(session: Session, entry: dict) -> None:
    """One line of its file."""
    kind, message = entry.get("type"), entry.get("message")
    if kind not in ("user", "assistant") or not isinstance(message, dict) or entry.get("isSidechain") or entry.get("isMeta"):
        return
    session.folder, when = str(entry.get("cwd") or session.folder), _when(entry)
    content = message.get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else [b for b in content or [] if isinstance(b, dict)]
    if kind == "user":
        answers = [b for b in blocks if b.get("type") == "tool_result"]
        for b in answers:
            session.waits.pop(str(b.get("tool_use_id")), None)
        words = " ".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text").strip()
        if words.startswith("[Request interrupted"):  # you stopped it, so you know
            session.began, session.waits, session.ended = 0, {}, 0
        elif words and not answers and not re.match(r"<(?:command|local-command|bash-|system-reminder)", words):
            session.began, session.said, session.ended, session.waits, session.looked = when, "", 0, {}, 0
        session.ended = 0
        return
    if any(b.get("type") == "text" and str(b.get("text", "")).strip() for b in blocks):
        session.said = " ".join(str(b["text"]) for b in blocks if b.get("type") == "text")
    for b in blocks:
        if b.get("type") == "tool_use":
            session.waits[str(b.get("id"))] = str(b.get("name")), when, _question(b)
            session.looked = 0
    if message.get("stop_reason") in ("end_turn", "stop_sequence") and not session.waits:
        session.ended = when
    elif message.get("stop_reason") == "tool_use":
        session.ended = 0


def follow_codex(session: Session, entry: dict) -> None:
    """One line of a file of Codex. It says plainly when a task begins and when it is complete."""
    about, when = entry.get("payload"), _when(entry)
    if not isinstance(about, dict):
        return
    kind = about.get("type")
    if entry.get("type") in ("session_meta", "turn_context"):
        session.folder = str(about.get("cwd") or session.folder)
    elif entry.get("type") != "event_msg":
        return
    elif kind in ("task_started", "turn_started"):
        session.began, session.said, session.ended, session.waits, session.looked = when, "", 0, {}, 0
    elif kind == "agent_message":
        session.said = str(about.get("message") or session.said)
    elif kind in ("task_complete", "turn_complete"):
        session.said, session.ended = str(about.get("last_agent_message") or session.said), when
    elif kind == "turn_aborted":  # you stopped it, so you know
        session.began, session.ended = 0, 0


def _question(use: dict) -> str:
    given = use.get("input") if isinstance(use.get("input"), dict) else {}
    if use.get("name") == "ExitPlanMode":
        return "The plan is ready. Is it all right?"
    asked = given.get("questions")
    return str(asked[0].get("question", "")) if isinstance(asked, list) and asked and isinstance(asked[0], dict) else ""


class Coders:
    def __init__(self, desktop: Desktop, on, folder: Path | None = None, codex: Path | None = None):
        self.desktop, self.on, self.folder = desktop, on, folder or home()
        self.codex = codex or (codex_home() if not folder else None)
        self.sessions: dict[str, Session] = {}
        self.wanted = False  # you have asked to be told about the next one, whatever you do meanwhile
        self._begun = time.time()

    def _files(self, within: float) -> list[tuple[str, int, float]]:
        found = []
        try:
            for project in os.scandir(self.folder):
                if project.is_dir():
                    for f in os.scandir(project.path):
                        if f.name.endswith(".jsonl") and time.time() - (about := f.stat()).st_mtime < within:
                            found.append((f.path, about.st_size, about.st_mtime))
        except OSError:  # there is none, or one was just moved
            pass
        try:
            days = sorted(self.codex.glob("*/*/*"), reverse=True)[:2] if self.codex else []  # year, month, day
            for f in (f for day in days for f in day.glob("rollout-*.jsonl")):
                if time.time() - (about := f.stat()).st_mtime < within:
                    found.append((str(f), about.st_size, about.st_mtime))
        except OSError:
            pass
        return found

    def read(self, long_ago: bool = False) -> None:
        """What has been added since the last time. long_ago: also what ended earlier today."""
        there = self._files(EARLIER if long_ago else LATELY)
        for path, size, changed in there:
            who = "codex" if self.codex and Path(path).is_relative_to(self.codex) else "claude"
            session = self.sessions.setdefault(path, Session(who=who))
            if size < session.at:  # it was written anew
                self.sessions[path] = session = Session(who=who)
            session.last = changed
            if size == session.at:
                continue
            with open(path, "rb") as file:
                file.seek(start := max(session.at, size - TAIL))
                new = file.read(size - start)
            skipped, whole = start > session.at, new.rfind(b"\n") + 1  # the last line may still be on its way
            session.at = start + whole
            for line in new[:whole].splitlines()[skipped:]:  # the first one was cut through
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict):
                    (follow_codex if who == "codex" else follow)(session, entry)
                    if skipped and not session.began and session.waits:  # it was at work already, only what you asked for isn't in this part
                        session.began = _when(entry)
        for path in self.sessions.keys() - {p for p, _, _ in there}:
            del self.sessions[path]

    @property
    def busy(self) -> list[Session]:
        return [s for s in self.sessions.values() if s.began and not s.ended]

    def look(self) -> list[News]:
        """What you should be told now."""
        self.read()
        news, now = [], time.time()
        for s in self.sessions.values():
            if not s.began:
                continue
            if s.ended:
                if now - s.ended < SETTLED:
                    continue
                took, s_ended, s.began = s.ended - s.began, s.ended, 0
                if s_ended > max(self._begun, now - LATELY) and (self.wanted or self.on() and took >= LONG_ENOUGH and not self._watching()):
                    news.append(News("finished", s.project, one_sentence(s.said), took, s.who))
                continue
            if not s.waits or not (self.wanted or self.on()) or self._watching():
                continue  # and if you go away while it still asks, you are told then
            for number, (tool, since, question) in list(s.waits.items()):
                if number in s.told or since < max(self._begun, now - LATELY) or not self._needs_you(s, tool, now - since):
                    continue
                s.told.add(number)
                news.append(News("asks", s.project, " ".join(question.split())[:250] or "It wants your OK before it goes on.", now - s.began, s.who))
                break
        if any(n.kind == "finished" for n in news):
            self.wanted = False
        return news

    def _needs_you(self, s: Session, tool: str, waited: float) -> bool:
        if tool in ASKS:
            return waited > 2
        if tool in QUICK:
            return waited > STUCK_SECONDS
        if s.looked < len(LOOKS_AT) and waited > LOOKS_AT[s.looked]:
            s.looked += 1
            return self._shows_a_question()
        return False

    def _shows_a_question(self) -> bool:
        for handle, _ in self.desktop.windows():
            if self.desktop._program(handle) in EDITORS | TERMINALS:
                try:
                    if any(ALLOW.search(line) for line in self.desktop.look_into(handle)[0].splitlines()[-400:] if len(line) < 200):
                        return True
                except Exception:  # a window that doesn't answer
                    continue
        return False

    def _watching(self) -> bool:
        """Do you have it in front of you? Then you see it yourself."""
        return away() < AWAY_SECONDS and self.desktop.in_front().process in EDITORS | TERMINALS


def away() -> float:
    """Seconds since the mouse or the keyboard was used."""
    if sys.platform != "win32":
        return 0

    class Last(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("when", ctypes.c_uint)]

    last = Last(ctypes.sizeof(Last))
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
    return ((ctypes.windll.kernel32.GetTickCount() - last.when) & 0xFFFFFFFF) / 1000
