"""Meetings: joins them in the browser at their time, with the account that you named, and takes the notes.

It opens a browser profile in which you have signed in yourself, so it never needs a password. It only presses "Join" once it has seen that the microphone and
the camera are off. The buttons are found by their names, the way a screen reader finds them, so this works for Meet, Zoom, Teams and Webex alike."""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

from . import reminders
from .desktop import BROWSERS, WINDOWS, browser_called, plain

EARLY_SECONDS = 60  # it asks you, or joins, so long before
LATE_MINUTES = 15  # after that you are only told that you missed it
ANSWER_SECONDS = 600
WINDOW_SECONDS, READY_SECONDS = 20, 75
UNSURE_SECONDS = 15  # so long it looks for the buttons of the microphone and the camera before it gives the last step to you
LOOK_SECONDS = 10
SAME_TWICE = 3
SERVICES = {"meet.google.com": "Google Meet", "zoom.us": "Zoom", "zoom.com": "Zoom", "teams.microsoft.com": "Teams", "teams.live.com": "Teams", "teams.cloud.microsoft": "Teams", "webex.com": "Webex"}
LINK = re.compile(r"(?<![\w.@-])(?:https?://)?(?:[\w-]+\.)*(?:meet\.google\.com|zoom\.us|zoom\.com|teams\.microsoft\.com|teams\.live\.com|teams\.cloud\.microsoft|webex\.com)/[^\s<>\"')\]]+", re.I)
CODE = re.compile(r"\b[a-z]{3}-[a-z]{4}-[a-z]{3}\b", re.I)
DATA = {"chrome.exe": r"Google\Chrome\User Data", "msedge.exe": r"Microsoft\Edge\User Data", "brave.exe": r"BraveSoftware\Brave-Browser\User Data", "vivaldi.exe": r"Vivaldi\User Data"}

_named = lambda words: re.compile(rf"(?:{words})(?: ?\((?:ctrl|alt|shift|⌘)[^)]*\))?[.,]?", re.I)
MIC, CAMERA = r"(?:your |my )?(?:microphone|mic|audio)", r"(?:your |my )?(?:camera|video|webcam)"
MIC_ON = _named(rf"turn off {MIC}|turn {MIC} off|mute(?: {MIC}| me)?")
MIC_OFF = _named(rf"turn on {MIC}|turn {MIC} on|unmute(?: {MIC}| me)?|{MIC} (?:is )?off")
CAMERA_ON = _named(rf"turn off {CAMERA}|turn {CAMERA} off|stop {CAMERA}")
CAMERA_OFF = _named(rf"turn on {CAMERA}|turn {CAMERA} on|start {CAMERA}|{CAMERA} (?:is )?off")
MIC_SWITCH, CAMERA_SWITCH = _named(MIC), _named(CAMERA)
WITHOUT = _named(r"continue without (?:microphone and camera|audio(?: or video)?|mic(?:rophone)?(?: and camera)?)")
ONWARDS = _named(r"continue on this browser|join (?:from|on|in) (?:your|this|the) (?:web )?browser|use (?:the )?web (?:app|client)(?: instead)?|got it|dismiss")
JOIN = _named(r"join now|ask to join|join(?: meeting| the meeting| as a guest)?|join anyway")
LEAVE = _named(r"leave call|leave|leave meeting|hang up|end call")
APP = re.compile(r"open (?:zoom|zoom meetings|zoom workplace|microsoft teams|teams|webex|cisco webex)\b.*", re.I)
NAME = re.compile(r"(?:type |enter |what’s |what's )?your name[?*]?|(?:type|enter) (?:your )?name", re.I)
WAITING = re.compile(r"asking to be let in|you(?:’|')ll join (?:the call|when)|please wait|waiting for the host|let (?:you|people) in (?:soon|shortly)|someone (?:in the meeting )?(?:will|should) let you in|in the waiting room|meeting (?:has not|hasn(?:’|')t) started", re.I)
NO = re.compile(r"you can(?:’|')t join this|denied your request|no one responded to your request|invalid meeting|check your meeting code|meeting id is not valid|isn(?:’|')t allowed to join|not allowed to join|link has expired|link (?:is )?(?:not valid|invalid)", re.I)
OVER = re.compile(r"you(?:’|')ve left the (?:meeting|call)|you left the (?:meeting|call)|(?:meeting|call) (?:has )?(?:been )?ended|you(?:’|')ve been removed|removed from the meeting|return to home screen|the host has ended|^rejoin$", re.I | re.M)
SIGN_IN = re.compile(r"sign in(?: to .*)?|log ?in|use another account|choose an account", re.I)


def service(link: str) -> str:
    host = urlsplit(link).hostname or ""
    return next((name for place, name in SERVICES.items() if host == place or host.endswith(f".{place}")), "")


def address(given: str) -> str:
    """The page to open for a link or a Meet code. Empty if it is neither. Zoom's own page for the browser spares you the question about its app."""
    given = given.strip()
    if found := LINK.search(given):
        link = found[0].rstrip(".,;")
        link = link if link.lower().startswith("http") else f"https://{link}"
    elif found := CODE.search(given):
        return f"https://meet.google.com/{found[0].lower()}"
    else:
        return ""
    link = re.sub(r"^http://", "https://", link, flags=re.I)
    if service(link) == "Zoom" and (number := re.search(r"/j/(\d+)", link)):
        link = link.replace(number[0], f"/wc/{number[1]}/join")
    return link


def profiles(program: str, home: Path | None = None) -> dict[str, tuple[str, str]]:
    """The profiles of this browser on the laptop: folder, name and the address that is signed in there. Read here, and told to nobody."""
    home = home or Path(os.environ.get("LOCALAPPDATA", ""))
    try:
        kept = json.loads((home / DATA[program].replace("\\", "/") / "Local State").read_text("utf-8"))["profile"]["info_cache"]
        return {folder: (one.get("name", ""), one.get("user_name", "")) for folder, one in kept.items()}
    except (KeyError, OSError, ValueError, AttributeError):
        return {}


def fitting(account: str, those: dict[str, tuple[str, str]]) -> list[str]:
    """The folders of the profiles that are meant by a name, such as "Person 1", "my work account" or an address."""
    want = plain(re.sub(r"\b(?:my|the|account|profile|google|gmail|chrome|brave|edge|one)\b", " ", account.lower())) if "@" not in account else account.strip().lower()
    if not want:
        return []
    if exact := [f for f, (name, mail) in those.items() if want in (plain(name), mail.lower())]:
        return exact
    return [f for f, (name, mail) in those.items() if f" {want} " in f" {plain(name)} " or plain(name) and f" {plain(name)} " in f" {want} " or want in plain(mail.partition("@")[0]) or want in plain(mail.partition("@")[2])]


def next_step(there: list[tuple[str, str, bool | None]], says: str = "", no_microphone: bool = False, named: bool = False) -> tuple[str, int]:
    """What to do with what is on the page: its controls, each with its kind, name and whether it is switched on. Gives a word and the number of the control.
    says: everything that is written in the window. named: your name is filled in."""
    find = lambda pattern: next((i for i, (_, name, _) in enumerate(there) if pattern.fullmatch(name.strip())), -1)
    switched = lambda pattern, on: next((i for i, (_, name, ticked) in enumerate(there) if ticked is on and pattern.fullmatch(name.strip())), -1)
    joining = find(JOIN)
    if NO.search(says):
        return "refused", -1
    if (i := find(LEAVE)) >= 0 and joining < 0:
        return "in", i
    if any(APP.fullmatch(name.strip()) for _, name, _ in there) and (i := find(_named("cancel"))) >= 0:
        return "press", i
    if (i := find(WITHOUT)) >= 0:
        return "without", i
    for on in (find(MIC_ON), switched(MIC_SWITCH, True), find(CAMERA_ON), switched(CAMERA_SWITCH, True)):
        if on >= 0:
            return "press", on
    if WAITING.search(says) and joining < 0:
        return "waiting", -1
    if (i := next((i for i, (kind, name, _) in enumerate(there) if kind == "Edit" and NAME.fullmatch(name.strip())), -1)) >= 0 and not named:
        return "name", i
    if joining >= 0:
        quiet = no_microphone or find(MIC_OFF) >= 0 or switched(MIC_SWITCH, False) >= 0
        dark = no_microphone or find(CAMERA_OFF) >= 0 or switched(CAMERA_SWITCH, False) >= 0
        return ("join", joining) if quiet and dark else ("unsure", joining)
    if (i := find(ONWARDS)) >= 0:
        return "press", i
    return ("sign in", i) if (i := find(SIGN_IN)) >= 0 else ("wait", -1)


class Attending:
    """The part of the tools that goes to meetings."""

    _meeting: dict | None = None  # the one that it is in now, with its window

    async def do_plan_meeting(self, title: str, link: str, at: str = "", in_minutes: float | None = None, account: str = "", browser: str = "", notes_in: str = "", every: str = "", my_name: str = "") -> dict:
        if not (page := address(link)):
            raise ValueError("that is no link or code of a meeting in Google Meet, Zoom, Teams or Webex. Ask them to copy the link, or look it up in their calendar if that is open")
        now = datetime.datetime.now()
        moment = now + datetime.timedelta(minutes=float(in_minutes)) if in_minutes is not None else datetime.datetime.fromisoformat(at) if at else None
        if not moment:
            raise ValueError("say when it begins: give at or in_minutes")
        if every and every not in reminders.EVERY:
            raise ValueError("every can be day, weekday or week")
        when = moment.timestamp()
        if every:
            when = reminders.following(when, every, now.timestamp())
        if when <= now.timestamp():
            raise ValueError(f"that is over already. It is {now:%A %Y-%m-%d %H:%M} now. If it is running now, use join_meeting")
        await self._whose(account, browser, page)  # says now, not then, that there is no such account
        title = " ".join(title.split())[:120] or f"{service(page)} meeting"
        number = self.memory.plan_meeting(when, title, page, account, browser, notes_in if notes_in == "word" else "notepad", every, my_name)
        self.did(f"planned the meeting “{title}”", self._simply("that meeting is no longer planned", self._unplan, number))
        self.show_reminders()
        how = "ask you a minute before" if self.config["ask_meetings"] else "join by myself a minute before"
        return {"result": f"Okay, {title}, {reminders.set_for(when, every, now.timestamp())}, in {service(page)}{f' with {account}' if account else ''}. I’ll {how}, and take notes in {'Word' if notes_in == 'word' else 'Notepad'}. "
                          "Your laptop has to be on and unlocked then. Please tell the others that notes are taken."}

    def _unplan(self, number: int) -> bool:
        gone = self.memory.cancel_meeting(number)
        self.show_reminders()
        return gone

    async def do_meetings(self, cancel: int | None = None) -> dict:
        if cancel is not None:
            return {"result": "cancelled" if self._unplan(int(cancel)) else "there is no meeting with that number"}
        listed = self.memory.meetings()
        said = "; ".join(f"{m['title']}, {reminders.spoken(m['at'], m['every'])}" for m in listed[:8])
        return {"result": f"{'One meeting' if len(listed) == 1 else f'{len(listed)} meetings'}: {said}." if listed else "No meetings are planned.", "numbers": {m["id"]: m["title"] for m in listed}}

    async def do_join_meeting(self, link: str = "", number: int | None = None, account: str = "", browser: str = "", notes_in: str = "", my_name: str = "") -> dict:
        planned = next((m for m in self.memory.meetings() if m["id"] == number), None) if number is not None else None
        page = address(link) if link else planned and planned["link"]
        if not page:
            raise ValueError("give the link or the code of the meeting, or the number of a planned one")
        if not re.search(r"\b(?:join|attend|enter|go|meeting|call|log ?in|get)\b", self.said, re.I):
            await self.approve(f"Join the meeting in {service(page)}?", "Others see that you are there. Microphone and camera stay off.")
        plan = planned or {"title": f"{service(page)} meeting", "account": "", "browser": "", "notes_in": "notepad", "name": ""}
        return await self.attend({**plan, "link": page} | {k: v for k, v in (("account", account), ("browser", browser), ("notes_in", notes_in), ("name", my_name)) if v})

    async def do_leave_meeting(self) -> dict:
        if not (now := self._meeting):
            raise LookupError("I didn’t join a meeting for you")
        d, self._meeting = self.desktop, None
        await self.act(d._to_front, now["window"], now["title"], here=False)
        there = await self.hands(d.read_controls)
        if not (button := next((e for e in there if e.kind != "Words" and LEAVE.fullmatch(e.name.strip())), None)):
            raise LookupError("its button to leave isn’t there. Look at the screen")
        await self.act(d.click, *await self.hands(d._clickable_point, button), "left", 1, True, button)
        done = await self.do_stop_notes() if self.lecture and (self.lecture.on or self.lecture.count()) else {"result": ""}
        return {**done, "result": f"I’ve pressed Leave. {done['result']}".strip()}

    # ---- getting in ----------------------------------------------------------------
    async def _whose(self, account: str, browser: str, link: str = "") -> tuple[str, str]:
        """The browser's program and the folder of the profile. Both can be empty: then it is the one that you use."""
        program = browser_called(browser) if browser else ""
        if browser and not program:
            raise ValueError(f"{browser} is no browser that you know")
        if not account:
            return program, ""
        here = program or (await self.hands(self.desktop.browser_here) if WINDOWS else "")
        ways = dict.fromkeys([program] if program else [p for p in (here, *DATA) if p in DATA])
        known: list[str] = []
        for one in ways:
            those = await asyncio.to_thread(profiles, one)
            found = fitting(account, those)
            if len(found) == 1:
                return one, found[0]
            if found:
                raise LookupError(f"several profiles fit “{account}” in {one.removesuffix('.exe').capitalize()}: {', '.join(those[f][0] for f in found)}. Ask which one")
            known += [f"{name} ({one.removesuffix('.exe').capitalize()})" for name, _ in those.values() if name]
        if "@" in account and service(link) == "Google Meet":  # one profile can hold several Google accounts, and only Google knows which
            return program, ""
        raise LookupError(f"no browser on this laptop has a profile called “{account}”. There are: {', '.join(known[:12]) or 'none'}. Ask which one, or for the address of the account. They sign in there themselves, never you")

    def _open_apart(self, program: str, folder: str, link: str) -> None:
        d = self.desktop
        if not program:
            return d.open_url(link, True)
        if not (path := d._path_of(program)):
            raise LookupError(f"{program.removesuffix('.exe')} isn’t installed")
        subprocess.Popen([path, *[f"--profile-directory={folder}"] * bool(folder), *(["-new-window"] if program == "firefox.exe" else ["--new-window"]), link])

    async def attend(self, plan: dict) -> dict:
        """Open it, go in with microphone and camera off, and take notes."""
        d, title = self.desktop, plan["title"]
        program, folder = await self._whose(plan["account"], plan["browser"], link := plan["link"])
        if "@" in plan["account"] and service(link) == "Google Meet" and "authuser=" not in link:
            link += f"{'&' if '?' in link else '?'}authuser={quote(plan['account'].strip())}"
        before = {h for h, _ in await self.hands(d.windows)}
        await self.hands(self._open_apart, program, folder, link)
        until, window = time.monotonic() + WINDOW_SECONDS, 0
        while not window and time.monotonic() < until:
            await asyncio.sleep(0.4)
            for handle, _ in await self.hands(d.windows):
                if handle not in before and await self.hands(d._program, handle) in BROWSERS:
                    window = handle
                    break
        if not window:  # some open it in a tab of the window that is there
            front = await self.hands(d.window)
            window = front.handle if front.process in BROWSERS and front.title != d.own_title else 0
        if not window:
            raise RuntimeError("the browser didn’t open the meeting")
        self._meeting = {**plan, "window": window}
        why = await self._go_in(window, title, plan.get("name", ""))
        self.did(f"joined the meeting “{title}”" if not why else f"opened the meeting “{title}”")
        notes = await self._notes_of_meeting(plan["notes_in"])
        self._stay = asyncio.create_task(self._while_it_lasts(window))
        if why:
            return {"result": f"The meeting is open, but {why} {notes}"}
        return {"result": f"You’re in “{title}”, with microphone and camera off. {notes}"}

    async def _notes_of_meeting(self, into: str) -> str:
        if not (talk := self.lecture):
            return ""
        if talk.on:
            return "I was taking notes already, so I go on with those."
        talk.pad.box, talk.every_word = 0, False
        try:
            talk.begin()
        except LookupError as error:
            return f"No notes: {error}."
        talk.meeting = into
        if into == "word":
            return "The notes will be in Word when it’s over."
        return "I write down in Notepad what the others say." if await self._live_notes() else "Notepad doesn’t open, so I keep every word and make the notes at the end."

    async def keep_appointment(self, plan: dict) -> dict:
        """At its time, and you have agreed."""
        self.halted = False
        if self.reserved:
            raise RuntimeError("a job is using the screen")
        async with self._one_at_a_time:
            behind, self.desktop.at_work, self._quick = self.desktop.at_work, 0, False
            try:
                await self.hands(self.desktop.step_aside)
                return await self.attend(plan)
            finally:
                self.desktop.at_work = behind

    async def _go_in(self, window: int, title: str, name: str) -> str:
        """Nothing if it is in or waits to be let in, else what you have to do yourself."""
        d, began, pressed, no_microphone, looked, asked, named = self.desktop, time.monotonic(), {}, False, 0.0, False, False
        lost = 0
        while time.monotonic() - began < READY_SECONDS:
            await asyncio.sleep(0.5)
            if not await self.hands(d.still_open, window):
                return "its window was closed."
            if (await self.hands(d.window)).handle != window:
                lost += 1
                if lost > 3:
                    return "you are working in another window. Please press Join there yourself, or tell me to join."
                await self.act(d._to_front, window, title, here=False)
                continue
            there = [e for e in await self.hands(d.read_controls) if e.kind != "Words"]
            seen = [(e.kind, e.name, await self.hands(d.ticked, e) if MIC_SWITCH.fullmatch(e.name.strip()) or CAMERA_SWITCH.fullmatch(e.name.strip()) else None) for e in there]
            step, which = next_step(seen, (await self.hands(d.look_into, window))[0], no_microphone, named)
            if step == "in" or step == "waiting":
                return ""
            if step == "refused":
                return "it doesn’t let you in. Look at what the page says."
            if step == "sign in" and time.monotonic() - began > 15:
                return "this profile isn’t signed in. Please sign in there yourself, and then say “join the meeting”."
            if step == "unsure":
                looked = looked or time.monotonic()
                if time.monotonic() - looked > UNSURE_SECONDS:
                    return "I can’t see whether your microphone and camera are off, so I didn’t join. Please look at them and press Join yourself."
                continue
            if step in ("press", "without", "join", "name"):
                button = there[which]
                pressed[button.name] = pressed.get(button.name, 0) + 1
                if pressed[button.name] > SAME_TWICE:
                    return f"the button “{button.name}” doesn’t react. Please go on there yourself."
                point = await self.hands(d._clickable_point, button)
                if step == "name":
                    named = True
                    if await self.hands(d.value_of, button):
                        continue
                    if not name:
                        return "it wants to know your name. Please type it there and press Join."
                    await self.do_type_text(name, button.name)
                    continue
                await self.hands(d.click, *point, "left", 1, True, button, pressed[button.name] > 1)
                no_microphone = no_microphone or step == "without"
                asked = asked or step == "join"
                await asyncio.sleep(1.5 if step == "join" else 0.6)
        return "I’m still waiting to get in." if asked else "I didn’t find the button to join. Please press it yourself, or say “join the meeting”, and I’ll look at the page."

    async def _while_it_lasts(self, window: int) -> None:
        """The notes end when the meeting does: when you leave it, it is ended, or its window is closed."""
        d, was_in, gone = self.desktop, False, 0
        look = lambda f, *a: asyncio.get_running_loop().run_in_executor(d.hands, f, *a)
        try:
            while self.lecture and self.lecture.on and self._meeting and self._meeting["window"] == window:
                await asyncio.sleep(LOOK_SECONDS)
                if await look(d.still_open, window):
                    try:
                        text = (await look(d.look_into, window))[0]
                    except Exception as error:
                        print("meeting:", type(error).__name__)
                        continue
                    here = any(LEAVE.fullmatch(line.strip()) for line in text.splitlines())
                    was_in, gone = was_in or here, 0 if here or not (was_in and OVER.search(text)) else gone + 1
                else:
                    gone = 2
                if gone >= 2 and self.lecture.on:
                    self._meeting = None
                    return self.lecture.over()
        finally:
            if self._meeting and self._meeting["window"] == window and not (self.lecture and self.lecture.on):
                self._meeting = None
