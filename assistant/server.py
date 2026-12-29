"""The local server that the laptop window, the iPhone app and the phone browser connect to.

It listens on 127.0.0.1 only. Tailscale carries the phone's encrypted connection to it.
Binary messages: first byte 1 = microphone (16 kHz), 2 = speech (24 kHz), 3 = screen picture, 4 = what the laptop plays (24 kHz).
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import datetime
import json
import re
import secrets
import sys
import time
import webbrowser
from pathlib import Path
from difflib import SequenceMatcher
from typing import Callable
from urllib.parse import urlsplit

import aiohttp
from aiohttp import WSMsgType, web

from . import agent, autostart, connect_phone, heed, meetings, notice, push, reminders, voice, workload
from .aside import Aside
from .brain import STOP, Brain
from .claude import Toolbox
from .coders import AWAY_SECONDS, LOOK_SECONDS as CODERS_SECONDS, News, away
from .config import AI_KEY, PHONES, WEB, Config
from .desktop import WINDOWS, Desktop
from .ears import Ears
from .instant import understand
from .lecture import Lecture
from .loopback import Loopback
from .softer import Softer
from .sound import _worker as sound_worker
from .memory import KINDS, RANG, Memory
from .mind import ClaudeBrain
from .hey import Listener, spoke
from .ownvoice import LEAST_SECONDS, SENTENCES, Lesson, OwnVoice
from .watch import LOOK_SECONDS, Lost

WAS_ME = re.compile(r"\W*(?:(?:jellivo|nova|hey|yes|yeah|no|okay|ok|hello|but)\W+)*(?:that|it|this)(?:'s| was| is|’s) me(?: (?:talking|speaking|again|only))?(?:\W+(?:jellivo|nova))?(?:\W+(.*))?", re.I | re.S)
MIC, SPEECH, SCREEN, LAPTOP = b"\x01", b"\x02", b"\x03", b"\x04"
CALL_SECONDS = 25  # from the name until a page listens. Chrome may have to start first
SOFT_SECONDS, SOFT_CALL_SECONDS, SOFT_WORK_SECONDS = 3, 12, 8  # how long a video stays softer after your last word, after the name, and at most while it works
PHONE_LOOK_SECONDS = 3  # how often to look whether your phone has joined
LOCKED_SECONDS = 60  # nobody is there any more, so it stops listening
COOKIE = "paired"
AWAKE_SECONDS = 12 * 3600  # for a reminder this close, the laptop doesn't fall asleep by itself while it is plugged in
LATE_SECONDS = 120
JUST_RANG_SECONDS = 60  # so long "okay" is about the reminder
GAP_SECONDS = 20  # so long a phone that you were talking to may be gone, as in a tunnel, and then just goes on
LATE_TOUCH = 2.0  # seconds. A tap that was so long on its way meant a screen that may be another one now
SHARPNESS = ((1.0, 60), (0.75, 50), (0.55, 42), (0.4, 38))  # of the picture for the phone: size and quality. The slower the line, the further down
SLOW_PICTURE, FAST_PICTURE = 0.4, 0.2  # seconds that a picture took until the phone showed it
LOW_BATTERY = 20  # percent. Below that, the laptop may fall asleep although it is watching something for you


def place(client: Client) -> str:
    return "laptop" if client.role != "phone" else "Android phone" if client.app == "android" else "iPhone"


class Client:
    def __init__(self, ws: web.WebSocketResponse, role: str, hears: bool = False):
        self.ws, self.role, self.hears = ws, role, hears
        self.outbox: asyncio.Queue = asyncio.Queue(400)
        self.app = "iphone"  # which of the phone apps this is, for a phone
        self.aside = False  # the laptop's page, but its window is hidden: you see only the creature
        self.view: asyncio.Task | None = None
        self.laptop_sound: Loopback | None = None
        self.held = False  # it has the microphone, but isn't listened to for now
        self.voice = ""  # which of the laptop's voices this phone plays. Empty: it reads out itself
        self.width = 1280
        self.seen = asyncio.Event()
        self.seen_at = 0.0
        self.mics = 0  # how many pieces of sound came since you began to talk
        self.transport: asyncio.Transport | None = None
        self._ways: collections.deque[float] = collections.deque(maxlen=8)

    def push(self, item: dict | bytes) -> None:
        try:
            self.outbox.put_nowait(item)
        except asyncio.QueueFull:  # a stalled phone must not stall the laptop
            if self.role == "phone" and self.transport:  # and it would have missed something. So it comes back, and gets all of it
                self.transport.abort()

    def late(self, at: float) -> float:
        """How many seconds longer this was on its way than the quickest of the last messages. at: when it was sent, on the phone's own clock, in milliseconds."""
        self._ways.append(way := time.monotonic() - at / 1000)
        return way - min(self._ways)

    async def pump(self) -> None:
        while True:
            item = await self.outbox.get()
            await (self.ws.send_bytes(item) if isinstance(item, bytes) else self.ws.send_json(item))


class Server:
    def __init__(self, config: Config, desktop: Desktop, memory: Memory, http_options: dict | None = None):
        self.config, self.desktop, self.memory = config, desktop, memory
        self.clients: set[Client] = set()
        self.shortcut_free = True  # False when another app already has our shortcut
        self.ears = Ears(lambda: [c for c in self.clients if c.hears])
        self.aside = Aside(lambda *what: self.desktop.creature and self.desktop.creature.note(*what), config["name"])
        self.aside.lent = lambda page: self.ears.page is page
        self._going: set[int] = set()  # meetings that it is asking you about, or joining
        self.lecture = Lecture(config.data, lambda text: self.tell_everywhere_here(text), lambda: self.later(self.lecture_over()))
        self.open_window: Callable[[bool], None] = lambda talk=False: None  # Jellivo's own window, and begin to listen
        self._opened = -60.0
        self.own = OwnVoice(config.data / "voice.npz")
        self.learner: Client | None = None  # where you are teaching it your voice
        self.name = Listener(config["name"], lambda sound: self._loop.call_soon_threadsafe(self.later, self.called(sound)), lambda text: self._loop.call_soon_threadsafe(self.name_note, text),
                             config.data / f"called-{re.sub(r'[^a-z0-9]', '', config['name'].lower())}.npz", config.data / "called-nova.npz" if config["name"] == "Jellivo" else None)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._called = -60.0  # when it was called by its name
        self.softer, self._soft_until, self._soft_again = Softer(config.data / "softer.json"), 0.0, 0.0  # other apps, while you talk
        self._read_at = 0.0  # when it last ended to say something. Never, while it does
        self._name_note = ""  # why it can't hear that
        self._followed = 0.0
        self._proven = False  # the last words were surely yours
        self._left_out = "", 0.0  # the beginning of a sentence that wasn't yours, and when
        self._speaker: Client | None = None
        self._pairing: asyncio.Task | None = None
        self._code_until = 0.0  # so long a phone that connects is probably the one that has just scanned the code
        self._gap: asyncio.Task | None = None  # the phone that you were talking to is gone for a moment
        self._gone: Client | None = None  # that phone
        self._gap_said: list[str] = []  # what you had said just before
        self._told: collections.deque[tuple[int, str, str]] = collections.deque(maxlen=60)  # number, who and text: for a phone that comes back
        self._count, self._run = 0, secrets.token_hex(4)
        self._saying = ""
        self._status: dict = {}
        self._done: collections.deque[str] = collections.deque(maxlen=300)  # requests that came already. A phone sends one again when it doesn't know
        self.quit = asyncio.Event()
        self.http_options = http_options
        self.reports: dict[int, Path] = {}  # what was found out for you, and you haven't opened yet
        self.ringing: dict[int, dict] = {}  # reminders that nobody has answered yet
        self._rang_at = -1e9  # the last of them
        self._tasks: set[asyncio.Task] = set()
        self._to_read: asyncio.Queue[tuple[Client, str]] = asyncio.Queue()  # sentences that become sound for the phone, one after the other
        self._hushed = 0
        self._one_by_one = asyncio.Lock()
        self.brain = self.new_brain()
        self.app = web.Application()
        self.app.router.add_get("/ws", self.socket)
        self.app.router.add_get("/", self.page)
        self.app.router.add_post("/keep", self.keep)
        self.app.router.add_post("/open", self.come_forward)
        self.app.router.add_post("/choose", self.choose)
        self.app.router.add_get("/manifest.json", self.manifest)
        self.app.router.add_route("*", "/mcp", self.other_ai)
        self.app.router.add_static("/", WEB)
        self.app.on_startup.append(self.begin)
        self.app.on_shutdown.append(self.shutdown)
        self.app.on_response_prepare.append(self.fresh)

    def new_brain(self) -> Brain:
        kind = Brain if self.config["mind"] == "gemini" else ClaudeBrain
        brain = kind(self.config, self.desktop, self.memory, self.broadcast, self.speak, self.http_options)
        brain.job_over = self.job_over
        brain.tools.how_to_answer = lambda: "" if not self.speaker or self.config["mind"] == "gemini" else "Say “yes” or “no”" if self.guarded else "Say “Jellivo, yes” or “no”".replace("Jellivo", self.config["name"])
        brain.tools.lecture = self.lecture
        brain.tools.announce, brain.tools.opened_file = self.research_over, self.report_seen
        brain.stays = lambda: bool(self.speaker and self.speaker.role == "laptop")
        brain.tools.rung, brain.tools.answer_reminder = lambda: [c["text"] for c in self.ringing.values()], self.answer_reminder
        brain.tools.not_me = lambda: self.own.not_me() if self.guarded else ""
        return brain

    @property
    def speaker(self) -> Client | None:
        """The one device that has the microphone and the voice."""
        return self._speaker

    @speaker.setter
    def speaker(self, client: Client | None) -> None:
        if client is not self._speaker and self.desktop.creature:
            here = client is not None and client.role == "laptop"
            self.desktop.creature.listen(here, "I’m listening. Say “stop listening” or click me when you’re done." if here else "Okay, I’m not listening any more." if self._speaker and self._speaker.role == "laptop" else "")
        self._speaker = client
        if self.aside.page and self.aside.page is not client:
            self.aside.listens(False)
        if not client:
            self.own.rest()
        if self.ears.phone and self.ears.phone not in (client, self._gone):
            self.ears.rest()
        self.await_name()

    def is_own_page(self, request: web.Request) -> bool:
        """Another website open in your browser must not be able to talk to this server."""
        origin = request.headers.get("Origin")
        return not origin or urlsplit(origin).netloc == request.host

    async def keep(self, request: web.Request) -> web.Response:
        """A paired phone also gets a cookie. Safari sends it along when it asks for the manifest, see below. 201 when it is new."""
        token = (await request.content.read(200)).decode("ascii", "ignore") or request.cookies.get(COOKIE, "")
        if not self.is_own_page(request) or self.config.role(token) != "phone":
            raise web.HTTPForbidden()
        answer = web.Response(status=204 if request.cookies.get(COOKIE) == token else 201)
        answer.set_cookie(COOKIE, token, max_age=400 * 86400, httponly=True, samesite="Strict", secure=request.host.split(":")[0] not in ("127.0.0.1", "localhost"))
        return answer

    async def manifest(self, request: web.Request) -> web.Response:
        """What an icon on the Home Screen opens. The icon gets nothing else from Safari, so a paired phone's icon opens with the pairing."""
        manifest, token = json.loads((WEB / "manifest.json").read_text("utf-8")), request.cookies.get(COOKIE, "")
        if self.config.role(token) == "phone":
            manifest["start_url"] += f"#{token}"
        return web.json_response(manifest, content_type="application/manifest+json")

    async def page(self, _request: web.Request) -> web.StreamResponse:
        return web.FileResponse(WEB / "index.html")

    async def fresh(self, _request: web.Request, answer: web.StreamResponse) -> None:
        """After an update, no browser may go on with the old page."""
        answer.headers["Cache-Control"] = "no-cache"

    def later(self, work) -> asyncio.Task:
        """Do it in the background."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def begin(self, _app) -> None:
        self._loop = asyncio.get_running_loop()
        self.later(self.watch_reminders())
        self.later(self.watch_things())
        self.later(self.watch_coders())
        if WINDOWS:
            self.later(self.brain.tools.copies.watch())
        self.later(self.read_out())
        self.show_creature()
        self.await_name()
        if WINDOWS and self.softer.before:  # it was ended while something was softer
            self.later(self._loud_again())

    async def _loud_again(self) -> None:
        with contextlib.suppress(Exception):
            await asyncio.get_running_loop().run_in_executor(sound_worker, self.softer.up)

    def show_creature(self) -> None:
        """On the desktop too, if you want it there."""
        if self.desktop.creature:
            self.desktop.creature.stop()
            self.desktop.creature = None
        if self.config["creature"] == "desktop" and WINDOWS:
            from .swim import Swimmer

            loop = asyncio.get_running_loop()
            self.desktop.creature = Swimmer(self.config["name"], self.desktop.enlarged,
                                            lambda out: loop.call_soon_threadsafe(self.broadcast, {"t": "creature_out", "on": out}),
                                            lambda *wish: loop.call_soon_threadsafe(self.wish, *wish), self.config["creature_at"])
            self.desktop.creature.start()
            for number, file in self.reports.items():
                self.desktop.creature.heed({"t": "report", "id": number, "title": file.stem})

    # ---- without the window -----------------------------------------------------
    def talk(self) -> None:
        """You pressed the shortcut or clicked the creature: begin to listen, or stop."""
        pages = [c for c in self.clients if c.role == "laptop"]
        for page in pages:
            page.push({"t": "toggle_voice"})
        if pages or self.aside.starting or time.monotonic() - self._opened < 10:  # not a second one while the first is starting
            return
        ready = self.config["mind"] != "gemini" or self.config.api_key()
        if not (ready and self.desktop.creature and self.desktop.creature.on and self.aside.open()):
            self._opened = time.monotonic()
            self.open_window(True)

    # ---- its name ----------------------------------------------------------------
    def await_name(self) -> None:
        """Listen for the name whenever no page has the microphone."""
        if self.speaker and self.name.lesson:
            self.name.teach(None)
        wanted = bool(self._loop and not self.speaker and not self.learner and (self.name.lesson or self.config["hey"] and self.name.able))
        self.name.checked = self.guarded  # then it may be less strict, because called() finds out whose voice that was
        if wanted and not self.name.on:
            self.name.start()
        elif not wanted and self.name.on and not (self.speaker and self.calling):  # then its page still gets what was said meanwhile
            self.name.stop()

    @property
    def calling(self) -> bool:
        return time.monotonic() - self._called < CALL_SECONDS

    async def called(self, sound: bytes) -> None:
        """Somebody said the name."""
        if self.speaker or self.guarded and not await self.own.called(sound, "laptop") or self.speaker:
            print("hey: heard the name, but", "a page listens already" if self.speaker else "not in your voice")
            return self.name.go_on()
        self._called = time.monotonic()
        print("hey: called")
        if self.guarded:  # else it isn't known that it was you
            self.later(asyncio.to_thread(self.name.learn, sound))
        self.soften(SOFT_CALL_SECONDS)
        if self.desktop.creature:
            self.desktop.creature.note("Yes? One moment…", 4)
        self.talk()
        await asyncio.sleep(CALL_SECONDS)
        if not self.speaker:  # nothing could listen
            self.name.go_on()

    async def answer_call(self, page: Client) -> None:
        """Its page listens now. It also gets what you said right after the name, while it was starting."""
        self._called = -60.0
        sound, after = self.name.stop()
        print(f"hey: {len(after) / 32000:.1f} s until it listened")
        if spoke(after):
            if self.guarded:
                self.own.hear(sound)
            for at in range(0, len(sound), 64000):
                page.push(MIC + sound[at:at + 64000])
        elif play := getattr(self.brain, "play", None):
            play("Yes?")

    async def teach_name(self, client: Client, on: bool) -> None:
        """You say the name a few times, into the microphone that later listens for it."""
        if on and self.speaker:
            self.speaker.push({"t": "voice_off", "why": "First I learn how you say my name."})
            self.speaker = None
            await self.brain.set_voice(False)

        def step(m: dict) -> None:
            if "done" in m:
                self.config.values["hey"] = self.config["hey"] or m["done"]
                self.config.save()
                self.await_name()
                self.broadcast({"t": "hey"} | self.hey())
            client.push({"t": "name_lesson", "name": self.config["name"]} | m)

        self.name.teach((lambda m: self._loop.call_soon_threadsafe(step, m)) if on else None)
        self.await_name()
        if not on:
            self.broadcast({"t": "hey"} | self.hey())

    def name_note(self, text: str) -> None:
        self._name_note = text
        self.broadcast({"t": "hey"} | self.hey())

    def hey(self) -> dict:
        return {"on": bool(self.config["hey"]), "able": self.name.able, "teachable": self.name.teachable, "taught": self.name.taught, "note": self._name_note, "name": self.config["name"]}

    def open_jellivo(self) -> None:
        """Its window comes to the front, whether it was open, hidden or closed."""
        if self.aside.show():
            return
        if there := next((w for w in self.desktop.windows() if w[1] == self.config["name"]), None):
            self.later(asyncio.to_thread(self._forward, there))
        elif time.monotonic() - self._opened > 3:
            self._opened = time.monotonic()
            self.open_window(False)

    def _forward(self, window: tuple) -> None:
        with contextlib.suppress(RuntimeError):  # Windows may only let it flash on the taskbar
            self.desktop._to_front(*window)

    async def come_forward(self, request: web.Request) -> web.Response:
        """You started Jellivo again while it was running."""
        token = (await request.content.read(200)).decode("ascii", "ignore")
        if not self.is_own_page(request) or self.config.role(token) != "laptop":
            raise web.HTTPForbidden()
        self.open_jellivo()
        return web.Response(status=204)

    def wish(self, what: str, *about) -> None:
        """What you want when you click the creature, or a button beside it."""
        if what == "talk":
            self.talk()
        elif what == "open":
            self.open_jellivo()
        elif what == "stop":
            self.brain.stop()
        elif what == "answer":
            self.brain.tools.answer(*about)
        elif what == "ring":
            self.later(self.ring_done(*about))
        elif what == "report":
            self.later(self.open_report(*about))
        elif what == "offer":
            self.brain.tools.ways.chains.settle(*about)
            self.brain.tools.show_notes()
        elif what == "was_me":
            self.later(self.was_me(*about))
        elif what == "moved":
            self.config.values["creature_at"] = about[0] and [round(v, 4) for v in about[0]]
            self.config.save()
        elif what == "hide":
            self.place_creature("window")
        elif what == "quit":
            self.later(self.turn_off())

    def soften(self, seconds: float = SOFT_SECONDS) -> None:
        """You are talking to it: a video or music becomes softer for so long, else it hears both at once."""
        now = time.monotonic()
        self._soft_until = max(self._soft_until, now + seconds)
        if WINDOWS and now > self._soft_again:
            self._soft_again = float("inf")
            self.later(self._stay_soft())

    async def _stay_soft(self) -> None:
        run = asyncio.get_running_loop().run_in_executor
        try:
            if await run(sound_worker, self.softer.down):
                while (now := time.monotonic()) < self._soft_until or self._read_at == float("inf") or self.brain.working and now < self._soft_until + SOFT_WORK_SECONDS:
                    await asyncio.sleep(0.2)
        except Exception as error:
            print("softer:", type(error).__name__, error)
        finally:
            self._soft_again = time.monotonic() + 1
            await run(sound_worker, self.softer.up)

    async def leave_when_locked(self, page: Client) -> None:
        """It listens until you tell it to stop, or click. But not to a room that you have left."""
        since = time.monotonic()
        while page is self.speaker:
            await asyncio.sleep(LOCKED_SECONDS / 6)
            if not self.desktop.locked:
                since = time.monotonic()
            elif time.monotonic() - since > LOCKED_SECONDS and page is self.speaker:
                await self.stop_listening("The laptop is locked, so I stopped listening.")

    async def stop_listening(self, why: str) -> None:
        """What it is doing goes on."""
        phone = self.speaker is not None and self.speaker.role != "laptop"
        again = "Tap the microphone" if phone else f"Say “Hey {self.config['name']}”" if self.config["hey"] and self.name.able else "Click me"
        self.broadcast({"t": "voice_off", "why": f"{why} {again} when you need me."})
        await self.brain.set_voice(False)

    def place_creature(self, where: str) -> None:
        self.config.values["creature"] = where
        self.config.save()
        self.show_creature()
        self.broadcast({"t": "creature", "where": where})

    async def ring_done(self, number: int, later: bool, at: datetime.datetime | None = None) -> str:
        card = self.ringing.pop(number, None)
        self.broadcast({"t": "ring_done", "id": number})
        if card and later:
            return (await self.brain.tools.do_remind(card["text"], **({"at": at.isoformat(" ")} if at else {"in_minutes": 10})))["result"]
        return "OK." if card else ""

    def about_reminder(self, text: str, surely: bool) -> tuple[str, datetime.datetime | None] | None:
        """Is this your answer to a reminder that waits on the screen? Its buttons are Jellivo's own, so Claude can't see or press them.
        surely: it is your voice, or typed."""
        if not self.ringing or not (found := reminders.answered(text, self.config["name"])):
            return None
        what, at, loose = found
        brain, lately = self.brain, time.monotonic() - self._rang_at < JUST_RANG_SECONDS
        jobs, named = getattr(brain, "jobs", None), re.search(rf"\b{re.escape(self.config['name'])}\b", text, re.I)
        if getattr(brain, "dictation", False) and not named:  # that is to be written down
            return None
        if loose:
            if getattr(brain, "lesson", None) or jobs and jobs.telling is not None:  # "done" ends that
                return None
            if what != "done" and (not lately or jobs and jobs.asks or brain.tools.waiting or time.monotonic() - getattr(brain, "_asked_at", -1e9) < heed.QUESTION_SECONDS):
                return None  # "later" and "okay" are more likely for what it has asked you
            if not (surely or named or lately):  # it could be the television
                return None
        return what, at

    async def answer_reminder(self, what: str, at: datetime.datetime | None = None) -> str:
        """The one that rang last, or all of them."""
        said = ""
        for number in list(self.ringing) if what == "all" else list(self.ringing)[-1:]:
            said = await self.ring_done(number, what == "later", at)
        return said

    async def was_me(self, number: int) -> None:
        if text := await self.own.was_me(number):
            self.hush()
            self.later(self.brain.read(text))

    async def after_all(self, text: str) -> bool:
        """ "That was me", said instead of pressing the button. What was left out counts then, and so does what you say after it."""
        if not (found := WAS_ME.fullmatch(text)):
            return False
        rest, own, brain = (found[1] or "").strip(), self.own, self.brain
        lately = own.refused and time.monotonic() - own.refused_at < 60
        if not lately and rest:
            return False
        said = self.brain.put_right(await own.was_me(max(own.refused))) if lately else ""
        if not said:
            self.brain.play("Okay.")
        elif brain.tools.pending and own.refused_at > brain.tools.asked_at and brain.reply(said, True):
            said = ""
        if rest and SequenceMatcher(None, rest.lower(), said.lower()).ratio() < 0.6:
            said = f"{said}. {rest}" if said else rest
        elif rest:
            said = rest  # you said it once more
        if said:
            self.later(brain.read(said))
        return True

    async def turn_off(self) -> None:
        for client in list(self.clients):
            await client.ws.send_json({"t": "bye"})
        self.quit.set()

    async def shutdown(self, _app) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self.desktop.creature:
            self.desktop.creature.stop()
        self.name.stop()
        await self._loud_again() if WINDOWS else None
        self.ears.close()
        self.lecture.end()
        self.brain.tools.stop_research()
        self.aside.close()
        await self.brain.close()
        for client in list(self.clients):
            await client.ws.close()

    def keep_for_later(self, message: dict) -> dict:
        """A phone that was away gets it when it is back. So that it knows what it has, these have a number."""
        kind = message["t"]
        if kind == "caption" and message["who"] == "ai":
            self._saying = message["text"]
        text = self._saying if kind == "caption_end" and message["who"] == "ai" else message["text"] if kind in ("note", "error") else ""
        if not text:
            return message
        self._count += 1
        self._told.append((self._count, "ai" if kind == "caption_end" else "note", text))
        return message | {"n": f"{self._run}:{self._count}"}

    def missed(self, seen: str) -> list[dict]:
        run, _, number = seen.partition(":")
        if run != self._run or not number.isdecimal():
            return []
        return [{"who": who, "text": text} for n, who, text in self._told if n > int(number)][-8:]

    def broadcast(self, message: dict) -> None:
        message = self.keep_for_later(message)
        if message["t"] == "status":
            self._status = message
        if message["t"] == "voice_off":
            self.speaker = None
        if message["t"] == "hush":
            self.hush()
        if self.desktop.creature:
            self.desktop.creature.heed(message)
        for client in self.clients:
            if client.role not in ("ears", "lecture"):
                client.push(message)

    def tell_everywhere_here(self, text: str) -> None:
        self.broadcast({"t": "note", "text": text})
        self.later(self.on_windows(self.config["name"], text))

    async def lecture_over(self) -> None:
        """The video ended, and nobody said so."""
        try:
            done = await self.brain.tools.do_stop_notes(show=False)
        except Exception as error:
            print("lecture:", type(error).__name__, error)
            return self.tell_everywhere_here(f"No notes: {str(error)[:200]}")
        self.tell_everywhere_here(done["result"])

    def speak(self, what: bytes | str) -> None:
        """Sound, or a sentence. An iPhone gets that as sound too, the window on the laptop reads it out itself."""
        if isinstance(what, str) and self.speaker and self.speaker.role == "laptop":
            self.lecture.says(what)
        if self.speaker and self.speaker.voice and isinstance(what, str):
            self._to_read.put_nowait((self.speaker, what))
        elif self.speaker:
            self.speaker.push(SPEECH + what if isinstance(what, bytes) else {"t": "speak", "text": what})

    def hush(self) -> None:
        self._hushed += 1
        while not self._to_read.empty():
            self._to_read.get_nowait()

    async def warm_up(self, name: str) -> None:
        try:
            await asyncio.to_thread(voice.sound, "Hello.", name)
        except Exception as error:
            print("voice:", type(error).__name__, error)

    async def read_out(self) -> None:
        while True:
            client, text = await self._to_read.get()
            hushed = self._hushed
            try:
                rate, sound = await asyncio.to_thread(voice.sound, text, client.voice)
            except Exception as error:  # then the phone has to try it itself
                print("voice:", type(error).__name__, error)
                client.push({"t": "speak", "text": text})
                continue
            if hushed == self._hushed and sound:
                client.push({"t": "sound", "text": text, "rate": rate})
                client.push(SPEECH + sound)

    # ---- reminders ------------------------------------------------------------
    async def watch_reminders(self) -> None:
        while True:
            try:
                now = time.time()  # the clock on the wall, because the laptop may have been asleep
                for reminder in self.memory.reminders(now):
                    self.ring(reminder, now)
                for plan in self.memory.meetings(now + meetings.EARLY_SECONDS):
                    if plan["id"] not in self._going:
                        self._going.add(plan["id"])
                        self.later(self.go_to_meeting(plan))
                self.stay_awake()
                self.watch_the_limit()
            except Exception as error:
                print("reminders:", type(error).__name__, error)
            soon = self.memory.reminders(time.time() + 5)
            await asyncio.sleep(max(0.05, soon[0]["at"] - time.time()) if soon else 5)

    def ring(self, reminder: dict, now: float) -> None:
        number, text, every = reminder["id"], reminder["text"], reminder["every"]
        due = reminders.spoken(reminder["at"], now=now)
        note = f"This was due {due}, when the laptop was off or asleep." if now - reminder["at"] > LATE_SECONDS else f"Your reminder for {due.partition(' at ')[2]}."
        if every:
            self.memory.move_reminder(number, reminders.following(reminder["at"], every, now))
        else:
            self.memory.cancel_reminder(number)
        self.memory.rang = text
        self.memory.log(RANG, f"reminded you: {text}")
        self.tell_everywhere(number, text, note, f"Reminder: {text}.")

    async def go_to_meeting(self, plan: dict) -> None:
        """A minute before it begins: ask you, join it, and say how that went."""
        title, tools, begins = plan["title"], self.brain.tools, reminders.spoken(plan["at"]).partition(" at ")[2]
        try:
            if time.time() - plan["at"] > meetings.LATE_MINUTES * 60:
                return self.tell_everywhere_here(f"You had “{title}” at {begins}, but the laptop was off or asleep, so I didn’t join.")
            if self.config["ask_meetings"]:
                self.later(self.on_windows(title, f"It begins at {begins}. Shall I join and take notes?"))
                await tools.approve(f"Join “{title}” and take notes?", f"It begins at {begins}. Microphone and camera stay off. Please tell the others that notes are taken.", meetings.ANSWER_SECONDS)
            if self.desktop.locked:
                return self.tell_everywhere_here(f"I couldn’t join “{title}”, because the laptop is locked. Unlock it, and say “join the meeting”.")
            self.tell_everywhere_here((await tools.keep_appointment(plan))["result"])
        except PermissionError as error:
            if "in time" in str(error):
                self.tell_everywhere_here(f"I didn’t join “{title}”, because you didn’t answer.")
        except Exception as error:
            print("meeting:", type(error).__name__, error)
            self.tell_everywhere_here(f"I couldn’t join “{title}”: {str(error)[:200]}")
        finally:
            if plan["every"]:
                self.memory.move_meeting(plan["id"], reminders.following(plan["at"], plan["every"], time.time() + meetings.EARLY_SECONDS))
            elif time.time() - plan["at"] > meetings.LATE_MINUTES * 60 or not self.desktop.locked:
                self.memory.cancel_meeting(plan["id"])
            self._going.discard(plan["id"])
            tools.show_reminders()

    async def watch_things(self) -> None:
        """What you want to be told about when it is done."""
        troubled = set()
        while True:
            await asyncio.sleep(LOOK_SECONDS)
            for watch in self.memory.watches():
                before, watcher = json.dumps(watch["args"]), self.brain.tools.watcher
                try:
                    said = await asyncio.get_running_loop().run_in_executor(watcher.thread, watcher.check, watch)
                except Lost as why:
                    said = str(why)
                except Exception as error:
                    if watch["id"] not in troubled:
                        print("watch:", type(error).__name__, error)
                    troubled.add(watch["id"])
                    continue
                if json.dumps(watch["args"]) != before:
                    self.memory.watched(watch["id"], watch["args"])
                if said and self.memory.unwatch(watch["id"]):  # unless you stopped it meanwhile
                    said = said.rstrip(".") + "."
                    self.memory.log(RANG, f"told you: {said}")
                    self.tell_everywhere(-watch["id"], said, "You asked me to tell you.", said)

    def tell_everywhere(self, number: int, text: str, note: str, say: str) -> None:
        """On the laptop, aloud and on your iPhone."""
        while number in self.ringing and self.ringing[number]["text"] != text:  # the number of a reminder is free again once it has rung
            number += 1000 if number > 0 else -1000
        self.ringing.pop(number, None)  # so that the last one is the last to have rung
        self._rang_at = time.monotonic()
        self.ringing[number] = card = {"t": "ring", "id": number, "text": text, "note": note, "say": say}
        aloud = next((c for c in self.clients if c.role == "laptop"), None) if self.config["read_reminders"] else None
        if self.desktop.creature:
            self.desktop.creature.heed(card)
        for client in self.clients:
            if client.role != "ears":
                client.push(card | {"aloud": client is aloud or client is self.speaker and not client.voice})
        if self.speaker and self.speaker.voice:
            self.speak(say)
        self.brain.tools.show_reminders()
        title = text[:1].upper() + text[1:]
        beside = bool(self.desktop.creature and self.desktop.creature.seen)  # the creature shows it, right where Windows' own notification would cover it
        self.later(self.on_windows("" if beside else title, note, say if self.config["read_reminders"] and not aloud else ""))
        for phone in self.memory.phones():
            self.later(self.to_phone(phone, title, note))

    def watch_the_limit(self) -> None:
        if not (limits := getattr(self.brain, "limits", None)):
            return
        said, job = limits.turned()
        if said:  # not aloud: it may be in the middle of the night
            self.broadcast({"t": "note", "text": said})
        if job:
            self.job_over("Your Claude limit is full again", f"Say “go on with the job”, and I’ll finish it: {job}.")

    async def watch_coders(self) -> None:
        """Claude Code works by itself, and you see when it has finished or needs you."""
        coders, watcher, troubled = self.brain.tools.coders, self.brain.tools.watcher, False
        while True:
            await asyncio.sleep(CODERS_SECONDS)
            if not (self.config["coders"] or coders.wanted):
                continue
            try:
                for news in await asyncio.get_running_loop().run_in_executor(watcher.thread, coders.look):
                    self.about_claude(news)
            except Exception as error:
                if not troubled:
                    print("coders:", type(error).__name__, error)
                troubled = True

    def about_claude(self, news: News) -> None:
        """Only to read: it comes many times a day, while you do something else."""
        self.memory.log(RANG, f"told you: {news.title}")
        self.broadcast({"t": "note", "text": f"{news.title}. {news.text}"})
        self.later(self.on_windows(news.title, news.text, quiet=True))
        if away() >= AWAY_SECONDS:
            self.job_over(news.title, news.text)

    def research_over(self, title: str, note: str, file: Path | None = None) -> None:
        """You asked for this, but you are doing something else now: it is shown, and never read out."""
        self.memory.log(RANG, f"told you: {title}")
        self.broadcast({"t": "note", "text": f"{title}. {note}"})
        self.later(self.on_windows(title, note, quiet=True))
        if away() >= AWAY_SECONDS:
            self.job_over(title, note)
        if file:  # the notification goes away by itself. This stays beside the creature until you have seen it
            number = max(self.reports, default=0) + 1
            self.reports[number] = file
            self.broadcast({"t": "report", "id": number, "title": file.stem})

    def report_seen(self, file: Path) -> None:
        for number in [n for n, there in self.reports.items() if there == file]:
            del self.reports[number]
            self.broadcast({"t": "report_done", "id": number})

    async def open_report(self, number: int, show: bool) -> None:
        """You clicked Open or Not now."""
        if not (file := self.reports.get(number)):
            return
        self.report_seen(file)
        if show:
            try:
                await asyncio.get_running_loop().run_in_executor(self.desktop.hands, self.desktop.open_file, file)
            except Exception as error:
                print("report:", type(error).__name__, error)
                self.broadcast({"t": "note", "text": f"I can’t open it. It’s in {file.parent.name}, as {file.stem}."})

    def job_over(self, title: str, note: str) -> None:
        """A big job took a while, so you may have gone away meanwhile."""
        for phone in self.memory.phones():
            self.later(self.to_phone(phone, title, note))

    async def on_windows(self, title: str, note: str, say: str = "", quiet: bool = False) -> None:
        async with self._one_by_one:  # two voices at once can't be understood
            for do in [lambda: notice.show(self.config["name"], title, note, quiet) if title else notice.chime(), *[lambda: notice.say(say)] * bool(say)]:
                try:
                    await asyncio.to_thread(do)
                except Exception as error:
                    print("notice:", type(error).__name__, error)

    async def to_phone(self, phone: tuple[str, str, str], title: str, note: str) -> bool:
        for wait in (0, 3, 10, 30, 60, 300):  # when the laptop wakes up, it has no connection yet
            await asyncio.sleep(wait)
            status = await self._push(phone, title, note)
            if status in (404, 410):  # turned off on the iPhone, or the icon was deleted
                self.memory.forget_phones(phone[0])
            if status < 500 and status != 429:
                return status < 300
        return False

    async def _push(self, phone: tuple[str, str, str], title: str, note: str) -> int:
        try:
            return await push.send(phone, title, note, self.config["phone_url"].rstrip("/") + "/", self.config.push_key())
        except (OSError, asyncio.TimeoutError, aiohttp.ClientError) as error:
            print("push:", type(error).__name__, error)
            return 599

    async def turn_on_push(self, client: Client, wanted: dict) -> None:
        endpoint, keys = str(wanted["endpoint"]), wanted["keys"]
        phone = endpoint, str(keys["p256dh"]), str(keys["auth"])
        if not push.allowed(endpoint):
            return client.push({"t": "push_state", "on": False, "note": "This browser’s notification service isn’t one I know."})
        if wanted.get("known"):  # it was on already
            return self.memory.add_phone(*phone)
        fine = False
        for wait in (1.5, 3, 6):  # a service may not know yet about a phone that has just signed up. Google's refused some at first
            await asyncio.sleep(wait)
            try:
                if fine := await self._push(phone, "Reminders are on", "They come here, even while I’m closed.") < 300:
                    self.memory.add_phone(*phone)
                    break
            except ValueError as error:  # its keys are no keys
                print("push:", error)
                break
        client.push({"t": "push_state", "on": fine, "note": "" if fine else "Apple’s service didn’t take it. Try again in a minute."})

    def stay_awake(self) -> None:
        """No falling asleep while a phone is connected, while something is being watched, or while plugged in with a reminder ahead."""
        busy = any(c.role == "phone" for c in self.clients)
        waiting = not busy and (bool(self.memory.watches()) or self.lecture.on)
        if waiting or not busy and (self.memory.reminders(time.time() + AWAKE_SECONDS) or self.memory.meetings(time.time() + AWAKE_SECONDS)):
            import psutil

            battery = psutil.sensors_battery()
            busy = not battery or bool(battery.power_plugged) or waiting and battery.percent > LOW_BATTERY
        self.desktop.keep_awake(busy)

    async def find_town(self, client: Client, town: str) -> None:
        if not town:
            return self.brain.tools.set_town("")
        try:
            found = await self.brain.tools.do_weather(town, usual=True)
            client.push({"t": "town_note", "text": found["result"]})
        except LookupError:
            client.push({"t": "town_note", "text": "I can’t find that town. Check the spelling, or try a bigger one nearby."})
        except Exception as error:
            print("weather:", type(error).__name__, error)
            client.push({"t": "town_note", "text": "I can’t reach the weather service now. Try again later."})

    async def other_ai(self, request: web.Request) -> web.Response:
        """ChatGPT, Cursor or another AI on this laptop uses Jellivo's hands over MCP. Only with the key from connect_ai.py, and not from the phone's address."""
        file = self.config.data / AI_KEY
        key = file.read_text("ascii").strip() if file.exists() else ""
        given = request.headers.get("Authorization", "").encode()
        here = request.host.split(":")[0] in ("127.0.0.1", "localhost") and self.is_own_page(request)
        if not key or not here or not secrets.compare_digest(given, f"Bearer {key}".encode()):
            raise web.HTTPForbidden()
        if request.method != "POST":  # it offers no stream of its own
            raise web.HTTPMethodNotAllowed(request.method, ["POST"])
        if not isinstance(self.brain, ClaudeBrain):
            raise web.HTTPServiceUnavailable(text="Jellivo's Settings are on Gemini. Other AIs can only use its hands while they are on another agent, which needn't be installed for that")
        return await Toolbox(self.brain.lent, self.brain.lend).answer(request)

    async def socket(self, request: web.Request) -> web.WebSocketResponse:
        if not self.is_own_page(request):
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20)
        await ws.prepare(request)
        try:
            hello = await ws.receive_json(timeout=10)
            role = self.config.role(hello.get("token", ""))
            if not role and self.config.role(request.cookies.get(COOKIE, "")) == "phone":
                role = "phone"
            if role == "laptop" and hello.get("only") == "ears":
                role = "ears"
            if role == "laptop" and hello.get("only") == "lecture":
                role = "lecture"
            hears = role in ("laptop", "ears") and hello.get("hears") is True
            aside = role == "laptop" and hello.get("aside") is True
        except (TypeError, ValueError, AttributeError, asyncio.TimeoutError):
            role = None
        if not role:
            await ws.close(code=4401, message=b"not paired")
            return ws

        client = Client(ws, role, hears)
        client.app = "android" if "Android" in request.headers.get("User-Agent", "") else "iphone"
        client.aside, client.transport = aside, request.transport
        if type(hello.get("at")) in (int, float):
            client.late(hello["at"])
        self.clients.add(client)
        if role == "lecture":
            self.lecture.came(client)
        if role == "phone" and time.monotonic() < self._code_until:  # the code has done its work, so it needn't be seen any longer
            self._code_until = 0.0
            for other in self.clients:
                if other.role == "laptop":
                    other.push({"t": "pairing_note", "text": "Your phone is connected. On the phone, open Settings in my page to put me on its Home Screen and to turn on reminders."})
        self.stay_awake()
        pump = asyncio.create_task(client.pump())
        client.push({"t": "welcome", "role": role, "name": self.config["name"], "eyes": self.brain.eyes_on,
                     "has_key": bool(self.config.api_key()), "mind": self.config["mind"], "agent_command": self.config["agent_command"], "phone_app": self.config["phone_app"], "claude_model": self.config["claude_model"],
                     "own_pointer": bool(self.config["own_pointer"]), "creature": self.config["creature"], "notes": self.memory.notes(),
                     "missed": self.missed(str(hello.get("seen", ""))[:40]) if role == "phone" else [], "n": f"{self._run}:{self._count}",
                     "hotkey": self.config["hotkey"], "hotkey_free": self.shortcut_free, "autostart": autostart.is_on(),
                     "hey": self.hey(), "routines": self.memory.routines(), "reminders": self.memory.reminders(), "meetings": self.memory.meetings(), "ask_meetings": bool(self.config["ask_meetings"]), "town": self.config["town"],
                     "watches": [{"id": w["id"], "what": w["what"]} for w in self.memory.watches()],
                     "habits": self.memory.habits(), "ways": self.brain.tools.ways.listed(), "learn": bool(self.config["learn"]), "copies": bool(self.config["copies"]), "coders": bool(self.config["coders"]), "doing": getattr(self.brain, "doing", ""),
                     "read_reminders": bool(self.config["read_reminders"]), "my_voice": self.my_voice(),
                     "voices": voice.voices() if role == "phone" else [],
                     "push_key": push.b64(push.public(push.load(self.config.push_key()))) if role == "phone" else ""})
        for card in [card for _, card in self.brain.tools.pending.values()] + list(self.ringing.values()):
            client.push(card)
        if (jobs := getattr(self.brain, "jobs", None)) and jobs.unfinished:
            client.push(jobs.card())
        if limits := getattr(self.brain, "limits", None):
            client.push(limits.card())
        if role == "phone" and self._status.get("state") == "working":
            client.push(self._status)
        self.ears.find()
        if role == "laptop" and not client.aside:
            self._look_over = asyncio.create_task(self.look_over(client))
        if client.aside:
            self.aside.came(client)
            if self.aside.wanted:  # when its page is ready
                asyncio.get_running_loop().call_later(0.5, self.open_jellivo)
        elif role == "laptop" and (self.aside.page or self.aside.starting):  # you opened the real one
            self.aside.close()
        try:
            async for message in ws:
                if message.type == WSMsgType.BINARY:
                    if message.data[:1] == MIC and (client is self.learner or client is self.speaker and self.guarded):
                        self.own.hear(message.data[1:])
                    if message.data[:1] == MIC and client is self.speaker:
                        client.mics += 1
                        if self.ears.phone:
                            self.ears.sound(message.data)
                        else:
                            await self.brain.hear(message.data[1:])
                elif message.type == WSMsgType.TEXT:
                    try:
                        m = json.loads(message.data)
                        if number := str(m.get("n", ""))[:40]:
                            client.push({"t": "got", "n": number})
                            if number in self._done:
                                continue
                            self._done.append(number)
                        await self.handle(client, m)
                    except (KeyError, TypeError, ValueError) as error:
                        client.push({"t": "error", "text": f"That didn't work: {error}"})
        finally:
            self.clients.discard(client)
            for task in (pump, client.view):
                if task:
                    task.cancel()
            self.play_here(client, False)
            self.lecture.gone(client)
            if self.learner is client:
                self.teach(client, False)
            if self.aside.page is client:
                self.aside.gone()
            if self.speaker is client:
                if gap := role == "phone" and not self.quit.is_set():
                    self._gone, self._gap_said, self._gap = client, [], self.later(self.wait_for_phone())
                self.speaker = None
                if not gap:
                    await self.brain.set_voice(False)
            self.ears.find()
            self.stay_awake()
        return ws

    async def wait_for_phone(self) -> None:
        await asyncio.sleep(GAP_SECONDS)
        self._gap = self._gone = None
        self.speaker = None  # and nobody listens for it any more
        await self.brain.set_voice(False)

    async def go_on(self, client: Client) -> bool:
        """The phone is back, and you are still talking to it. False when it was away for too long."""
        before = self.speaker if self.speaker and self.speaker.role == "phone" else self._gone if self._gap else None
        if not before or before is client:
            return False
        if self._gap:
            self._gap.cancel()
        self._gap = self._gone = None
        client.mics, client.held, client.voice = before.mics, before.held, client.voice or before.voice
        listens = self.ears.phone is before
        if listens:
            self.ears.phone = client
        self.speaker = client
        if before.transport:
            before.transport.abort()  # it may still look as if it were there
        client.push({"t": "go_on", "got": client.mics, "ears": listens})
        client.push(self._status if self._status.get("state") == "working" else {"t": "status", "state": "listening"})
        said, self._gap_said = self._gap_said, []
        for text in said:
            client.push({"t": "hearing", "kind": "heard", "text": text})
            await self.handle(client, {"t": "say", "text": text}, straight=True)
        return True

    async def hands(self, function, *args) -> None:
        await asyncio.get_running_loop().run_in_executor(self.desktop.hands, function, *args)

    async def handle(self, client: Client, m: dict, straight: bool = False) -> None:
        """straight: the phone's words, from the page that listens for it. The way over the phone and back would take as long as the network does, twice."""
        d, kind, tools = self.desktop, m["t"], self.brain.tools
        late = client.late(float(m["at"])) if "at" in m else 0.0
        if kind == "ping":
            return client.push({"t": "pong"})
        if kind in ("tap", "drag", "scroll", "type", "keys") and late > LATE_TOUCH:
            return client.push({"t": "too_late", "what": kind})
        if kind in ("say", "partly", "paused") and not m.get("typed") and hasattr(self.brain, "put_right"):
            m = {**m, "text": self.brain.put_right(str(m["text"])[:4000])}
        if kind in ("say", "partly", "paused") and not m.get("typed") and not straight and client is self.ears.phone and self.ears.straight:
            return
        if kind in ("say", "partly", "paused") and not m.get("typed") and client.held and not (kind == "say" and getattr(self.brain, "_guess", None)):  # on hold. But what it has begun already, you said before
            return
        if kind in ("partly", "paused") and client is self.speaker:
            self.brain.glance(str(m["text"])[:4000])  # that takes a moment, so it doesn't wait until it is sure whose voice this is
        if kind in ("say", "partly", "paused") and not m.get("typed") and self.guarded and not await self.is_you(client, kind, str(m["text"])[:4000]):
            return
        if kind in ("say", "partly", "paused") and client is self.speaker and client.role == "laptop" and self.guarded and (self.own.mine or kind != "partly" and self._proven):
            self.soften()  # only when that is surely you, and not the video itself
        if kind in ("say", "partly", "paused") and not m.get("typed") and client is self.speaker and heed.enough(str(m["text"])[:200], self.config["name"], bool(getattr(self.brain, "dictation", None))):
            if kind != "say":  # nothing to think about
                return
            self.hush()
            return await self.stop_listening("Okay, I’m not listening any more.")
        if kind in ("say", "partly", "paused", "voice"):
            self.memory.place = place(client)
            if d.creature and kind != "voice":
                d.creature.hear(str(m["text"])[:4000] if client.role == "laptop" else "")
        if kind == "voice":
            if not (m["on"] and m.get("again") and await self.go_on(client)):
                await self.voice(client, bool(m["on"]))
                if m.get("again"):
                    client.push({"t": "go_on", "got": -1, "ears": False})
        elif kind in ("reader", "sample") and client.role == "phone":
            client.voice = next((v["id"] for v in voice.voices() if v["id"] == m["voice"]), "")
            if kind == "sample":
                number = m.get("number")  # the sound check: every way of playing says its own
                self._to_read.put_nowait((client, f"Number {int(number)}. Can you hear me?" if number else "This is how I sound."))
        elif kind == "echo" and client.role == "laptop":
            print("microphone: leaves out what the laptop plays:", str(m["gone"])[:12])
        elif kind == "sound_check" and client.role == "phone":
            print("iPhone's sound check: heard", json.dumps([m["heard"], m["facts"]])[:600])
        elif kind == "say":
            self.hush()
            if m.get("typed") is not True and self.guarded and self._proven and await self.after_all(str(m["text"])[:4000]):
                return
            if m.get("typed") is not True and hasattr(self.brain, "reply") and self.brain.reply(str(m["text"])[:4000], self.guarded and self._proven):
                return
            if about := self.about_reminder(str(m["text"])[:4000], m.get("typed") is True or self.guarded and self._proven):
                self.memory.log("user", str(m["text"])[:4000])
                said = await self.answer_reminder(*about)
                return self.brain._say(said) if hasattr(self.brain, "_say") else None
            asyncio.create_task(self.brain.read(str(m["text"])[:4000], m.get("typed") is True))
        elif kind in ("partly", "paused") and client is self.speaker:
            if kind == "paused" and self.about_reminder(str(m["text"])[:4000], True):  # nothing that Claude could begin with
                return
            getattr(self.brain, kind)(str(m["text"])[:4000])
        elif kind == "ears" and client is self.speaker and client.role == "phone":
            self.ears.lend(client, str(m["language"])[:20])
        elif kind == "saying" and client is self.ears.phone and self.ears.page:
            self.ears.page.push({"t": "saying", "text": str(m["text"])[:4000], "on": m["on"] is True})
        elif kind == "hearing" and client.role == "lecture":
            self.lecture.hears(str(m["kind"]), str(m["text"])[:4000])
        elif kind == "hearing" and client is self.ears.page:
            phone, how, text = self.ears.phone, str(m["kind"]), str(m["text"])[:4000]
            if how == "heard" and phone is self._gone:  # you had said it when the connection broke
                self._gap_said.append(text)
            phone.push({"t": "hearing", "kind": how, "text": text})
            self.ears.straight = how != "failed"  # then the iPhone may listen by itself
            if phone is self.speaker and (kind := {"partly": "partly", "paused": "paused", "heard": "say"}.get(how)):
                await self.handle(phone, {"t": kind, "text": text}, straight=True)
        elif kind == "hold":
            client.held = m["on"] is True
        elif kind == "stop":
            self.brain.stop()
        elif kind == "was_me":
            await self.was_me(int(m["id"]))
        elif kind == "teach":
            await self.teach_voice(client, m["on"] is True)
        elif kind in ("only_me", "forget_voice"):
            if kind == "forget_voice":
                self.own.forget()
            self.listen_only_to_me(kind == "only_me" and m["on"] is True)
        elif kind == "answer":
            self.brain.tools.answer(int(m["id"]), m["allow"] is True)
        elif kind == "limit" and hasattr(self.brain, "limits"):
            self.later(self.brain.claude.usage())
        elif kind == "job" and hasattr(self.brain, "jobs"):
            await self.brain.about_job(str(m["do"]))
        elif kind == "eyes":
            self.brain.eyes_on = bool(m["on"])
            self.broadcast({"t": "eyes", "on": self.brain.eyes_on})
        elif kind == "view":
            if client.view:
                client.view.cancel()
                client.view = None
            client.width = min(max(int(m.get("width", 1280)), 480), 2560)
            if m["on"]:
                client.view = asyncio.create_task(self.stream(client))
        elif kind == "seen":
            client.seen_at = time.monotonic()
            client.seen.set()
        elif kind == "laptop_sound" and client.role == "phone":
            self.play_here(client, m["on"] is True)
        # Your own fingers on the phone: no approval needed.
        elif kind == "tap":
            await self.hands(d.click, *d.point(float(m["x"]), float(m["y"])), m.get("button", "left"),
                             2 if m.get("double") else 1, False)
        elif kind == "drag":
            await self.hands(d.drag, d.point(float(m["x1"]), float(m["y1"])), d.point(float(m["x2"]), float(m["y2"])))
        elif kind == "scroll":
            if "x" in m:
                await self.hands(d.move, *d.point(float(m["x"]), float(m["y"])), 0)
            await self.hands(d.scroll, int(m.get("dx", 0)), int(m.get("dy", 0)))
        elif kind == "type":
            await self.hands(d.type, str(m["text"])[:4000])
        elif kind == "keys":
            await self.hands(d.press, str(m["keys"]))
        elif kind in ("forget", "forget_me", "note", "habit", "way"):
            try:
                self.know(kind, m)
            except ValueError:
                client.push({"t": "note_note", "text": "I don’t save passwords, codes or bank details."})
            tools.show_notes()
        elif kind == "learn":
            self.config.values["learn"] = m["on"] is True
            self.config.save()
            self.brain.anew()
            self.broadcast({"t": "learn", "on": self.config["learn"]})
        elif kind == "coders":
            self.config.values["coders"] = m["on"] is True
            self.config.save()
            self.broadcast({"t": "coders", "on": self.config["coders"]})
        elif kind == "copies":
            self.config.values["copies"] = m["on"] is True
            self.config.save()
            if not self.config["copies"]:
                tools.copies.all = []
            self.broadcast({"t": "copies", "on": self.config["copies"]})
        elif kind == "unwatch":
            tools.unwatch(int(m["id"]))
        elif kind == "mode":
            volume = None if m.get("volume") in (None, "") else int(m["volume"])
            self.memory.set_mode(int(m["id"]), volume, [str(o)[:300] for o in m["opens"]][:12])
            tools.show_notes()
        elif kind == "town":
            self.later(self.find_town(client, str(m["town"]).strip()[:80]))
        elif kind == "remind_cancel":
            self.memory.cancel_reminder(int(m["id"]))
            tools.show_reminders()
        elif kind == "meeting_cancel":
            tools._unplan(int(m["id"]))
        elif kind == "ask_meetings":
            self.config.values["ask_meetings"] = m["on"] is True
            self.config.save()
        elif kind == "ring_done":
            await self.ring_done(int(m["id"]), bool(m.get("later")))
        elif kind == "read_reminders":
            self.config.values["read_reminders"] = m["on"] is True
            self.config.save()
        elif kind == "push_on" and client.role == "phone":
            self.later(self.turn_on_push(client, m["subscription"] | {"known": m.get("again") is True}))
        elif kind == "push_off" and client.role == "phone":
            self.memory.forget_phones(str(m["endpoint"]))
        elif kind in ("history", "mark_wrong", "forget_history", "forget_wrong"):
            number = None if m.get("id") is None else int(m["id"])
            if kind == "mark_wrong":
                self.memory.note_wrong(number=number)
            elif kind != "history":
                if kind == "forget_history":
                    self.brain.tools.ways.forget_seen(next((h["asked"] for h in self.memory.history(number=number)), "") if number is not None else None)
                getattr(self.memory, kind)(number)
            client.push({"t": "history", "entries": self.memory.history(), "wrong": self.memory.wrongs()})
        # Setup is only possible sitting at the laptop.
        elif client.role == "laptop" and kind == "set_key":
            key = "".join(str(m["key"]).split()).strip("\"'")  # copying can add a space, a line break or quotes
            if problem := await self.brain.try_key(key):
                client.push({"t": "need_key", "error": problem})
            else:
                self.config.set_api_key(key)
                self.broadcast({"t": "key_saved"})
        elif client.role == "laptop" and kind == "mind":
            if m["mind"] in agent.WHO:
                self.later(self.use_mind(client, m["mind"], str(m.get("command", ""))))
        elif client.role == "laptop" and kind == "phone_app" and m["app"] in PHONES:
            await self.use_phone(m["app"])
        elif client.role == "laptop" and kind == "claude_model" and m["model"] in workload.CHOICES:
            self.config.values["claude_model"] = m["model"]  # from the next request on
            self.config.save()
        elif client.role == "laptop" and kind == "hey":
            self.config.values["hey"] = m["on"] is True
            self.config.save()
            self._name_note = ""
            self.await_name()
            self.broadcast({"t": "hey"} | self.hey())
        elif client.role == "laptop" and kind == "teach_name":
            await self.teach_name(client, m["on"] is True)
        elif client.role == "laptop" and kind == "own_pointer":
            self.config.values["own_pointer"] = self.desktop.own_pointer = m["on"] is True
            self.config.save()
        elif client.role == "laptop" and kind == "creature" and m["where"] in ("desktop", "window", "off"):
            self.place_creature(m["where"])
        elif kind == "aloud" and client is self.speaker:
            self._read_at = float("inf") if m["on"] is True else time.monotonic()
            if d.creature:
                d.creature.speak(m["on"] is True)
        elif client.role == "laptop" and kind == "place":
            if d.creature:
                d.creature.live_at(float(m["x"]), float(m["up"]))
        elif client.role == "laptop" and kind == "autostart":
            autostart.turn(m["on"] is True)
            client.push({"t": "autostart", "on": autostart.is_on()})
        elif client.role == "laptop" and kind == "quit":
            await self.turn_off()
        elif client.aside and kind == "trouble":
            if d.creature:
                d.creature.note(str(m["text"])[:200], 10, True)
            if not m.get("still"):  # it goes on listening by itself
                self.aside.listens(False)
        elif client.role == "laptop" and kind == "pair":
            if self._pairing and not self._pairing.done():
                self._pairing.cancel()
            self._pairing = asyncio.create_task(self.pair(client, str(m.get("step", ""))))
        elif client.role == "laptop" and kind == "unpair":
            self.config.unpair_phone()
            self.memory.forget_phones()
            for other in list(self.clients):
                if other.role == "phone":
                    await other.ws.close(code=4401, message=b"unpaired")
            client.push({"t": "pairing_note", "text": "Every phone is disconnected. “Connect a phone” gives you a new code."})

    # ---- only your voice --------------------------------------------------------
    @property
    def guarded(self) -> bool:
        """Does it listen to nobody but you? Gemini hears the sound itself, so not with Gemini."""
        return bool(self.config["only_me"] and self.own.places and self.config["mind"] != "gemini")

    def my_voice(self) -> dict:
        return {"on": self.guarded, "places": self.own.places, "sentences": len(SENTENCES)}

    async def is_you(self, client: Client, kind: str, text: str) -> bool:
        """Before anything is done with what the browser has understood."""
        own, more = self.own, kind == "partly"  # you, or somebody else, is still talking
        if more and not own.mine:
            if time.monotonic() - self._followed < (0.4 if own.passing else 0.6):
                return own.passing
            self._followed = time.monotonic()
        before, verdict = own.passing, await own.judge(place(client), more)
        self._proven = verdict.mine and (verdict.sure or verdict.seconds >= LEAST_SECONDS)  # else there was no sound to go by
        fine = verdict.mine or kind == "say" and bool(STOP.fullmatch(text))  # anybody may stop it
        if fine and (kind == "say" or not before):
            client.push({"t": "yours"})
        if not fine and (kind == "say" or more and verdict.sure):
            if kind == "say":
                print(f"own: left out, {verdict.more:+.2f} from the limit, {verdict.seconds:.1f} s of speech")
            began, when = self._left_out
            text = " ".join(f"{began if time.monotonic() - when < 4 else ''} {text}".split()[-25:])
            self._left_out = text if more else "", time.monotonic()
            client.push(left := {"t": "not_you", "id": own.refuse(text, place(client)), "text": text, "forget": more, "named": bool(re.match(rf"\W*(?:(?:hey|ok|okay)\s+)?{re.escape(self.config['name'])}\b", text, re.I))})
            if self.desktop.creature:
                self.desktop.creature.heed(left)
            if more and self.ears.phone is client and self.ears.page:
                self.ears.page.push({"t": "not_you"})  # the page that turns the sound into words forgets these
        if kind == "say" or more and verdict.sure and not fine:
            about = understand(text) if kind == "say" else None  # "undo that" is about the request before it, and so is "that wasn't me"
            own.next(place(client) if verdict.mine and not STOP.fullmatch(text) and not (about and about.tool in ("undo", "not_me", "note_mistake")) else "", verdict.mine)
        elif kind == "paused" and fine:
            self.brain.partly(text)  # it hasn't been told yet what you were saying
        return fine

    def listen_only_to_me(self, on: bool) -> None:
        self.config.values["only_me"] = on
        self.config.save()
        if self.guarded and self.speaker:
            self.own.begin()
        self.broadcast({"t": "my_voice"} | self.my_voice())

    async def teach_voice(self, client: Client, on: bool) -> None:
        if on and self.speaker:
            self.speaker.push({"t": "voice_off", "why": "First I learn your voice."})
            self.speaker = None
            await self.brain.set_voice(False)
        if on or client is self.learner:
            self.teach(client, on)

    def teach(self, client: Client, on: bool) -> None:
        def tell(step: dict) -> None:
            if step.get("done"):
                self.learner = None
                self.own.rest()
                self.listen_only_to_me(True)
                self.await_name()
            client.push({"t": "teach"} | step)

        self.own.lesson, self.learner = None, client if on else None
        if on:
            self.own.begin()
            self.own.lesson = Lesson(self.own, place(client), tell)
        else:
            self.own.rest()
        self.await_name()

    def know(self, kind: str, m: dict) -> None:
        """You put right what it knows about you."""
        if kind == "forget":
            self.memory.forget(int(m["id"]))
        elif kind == "forget_me":
            self.memory.forget_me()
            self.brain.tools.ways.forget()
        elif kind == "way":
            return self.brain.tools.ways.forget(int(m["id"]))
        elif kind == "habit":
            self.memory.put_aside(f"habit {m['what']}")
        elif m.get("id") is not None:
            self.memory.change(int(m["id"]), str(m["text"])[:1000])
        else:
            self.memory.remember(str(m["text"])[:1000], m.get("kind") if m.get("kind") in KINDS else "fact")
        self.brain.anew()

    def play_here(self, client: Client, on: bool) -> None:
        """Let this phone hear what the laptop plays."""
        if client.laptop_sound:
            client.laptop_sound.close()
            client.laptop_sound = None
        if on:
            loop = asyncio.get_running_loop()

            def pass_on(packet: bytes) -> None:
                # Not while the phone listens to you: its microphone would take a song for your words. And never late on a slow network.
                if client is not self.speaker and client.outbox.qsize() < 12:
                    client.push(LAPTOP + packet)

            client.laptop_sound = Loopback(lambda packet: loop.call_soon_threadsafe(pass_on, packet),
                                           lambda why: loop.call_soon_threadsafe(client.push, {"t": "laptop_sound_off", "why": why}))

    async def choose(self, request: web.Request) -> web.Response:
        """From choose.py: which phone app and which agent."""
        m = await request.json()
        if not self.is_own_page(request) or self.config.role(m.get("token", "")) != "laptop":
            raise web.HTTPForbidden()
        if m.get("phone") in PHONES:
            await self.use_phone(m["phone"])
        if m.get("agent") in agent.WHO:
            await self.use_mind(None, m["agent"], str(m.get("command", "")))
        return web.json_response({"phones": [c.app for c in self.clients if c.role == "phone"]})

    async def use_phone(self, app: str) -> None:
        """Only one phone app is talked through. The other one still shows the screen and takes what is typed."""
        self.config.values["phone_app"] = app
        self.config.save()
        self.broadcast({"t": "phone_app", "app": app})
        if (phone := self.speaker) and self.not_chosen(phone):
            phone.push({"t": "voice_off", "why": self.not_chosen(phone)})
            await self.voice(phone, False)

    def not_chosen(self, client: Client) -> str:
        """Why this phone may not be talked through, or nothing."""
        app = self.config["phone_app"]
        return f"You have chosen to talk through the {PHONES[app]} app. Jellivo’s Settings on the laptop change that." if client.role == "phone" and app in PHONES and client.app != app else ""

    async def look_over(self, client: Client) -> None:
        """Say at once what is missing, not only when the first request fails. The sign-in takes a moment to look up, so only somebody new gets that."""
        mind, command = self.config["mind"], self.config["agent_command"]
        if (not agent.here(mind, command) or not self.memory.history(1)) and (problem := await agent.problem(mind, command)):
            client.push({"t": "error", "text": problem})

    async def use_mind(self, client: Client | None, mind: str, command: str = "") -> None:
        """Change the one agent that thinks and acts."""
        command = command.strip()[:500] if mind == "other" else self.config["agent_command"]
        if (mind, command) != (self.config["mind"], self.config["agent_command"]):
            old, eyes = self.brain, self.brain.eyes_on
            self.broadcast({"t": "voice_off", "why": f"{agent.name(mind)} takes over."})
            self.config.values.update(mind=mind, agent_command=command)
            self.config.save()
            self.brain = self.new_brain()
            self.brain.eyes_on = eyes
            await old.close()
        self.broadcast({"t": "mind", "mind": mind, "agent_command": command, "has_key": bool(self.config.api_key())})
        if client and (problem := await agent.problem(mind, command)):
            client.push({"t": "mind_note", "text": problem})

    async def voice(self, client: Client, on: bool) -> None:
        client.held, client.mics = False, 0
        if on and self._gap:
            self._gap.cancel()
            self._gap = self._gone = None
        if on:
            if why := self.not_chosen(client):
                return client.push({"t": "voice_off", "why": why})
            if self.speaker and self.speaker is not client:
                self.speaker.push({"t": "voice_off", "why": "Voice moved to your other device."})
            called = client.role == "laptop" and self.calling
            if not called:
                self._called = -60.0
            self.speaker, self._read_at = client, 0.0
            if client.aside:
                self.aside.listens(True)
            if client.role == "laptop":
                self.later(self.leave_when_locked(client))
            if self.guarded:
                self.own.begin()
            if client.voice:  # the first sentence after a while takes Windows a second or two, so have that behind us
                self.later(self.warm_up(client.voice))
            await self.brain.set_voice(True)
            if called:
                await self.answer_call(client)
        elif self.speaker is client:
            self.speaker = None
            await self.brain.set_voice(False)

    async def pair(self, client: Client, step: str = "") -> None:
        """Take you through everything that is missing, one thing at a time, and show the code in the end. step: "install" or "code", which you have clicked."""
        loop = asyncio.get_running_loop()
        note = lambda text, **more: loop.call_soon_threadsafe(client.push, {"t": "pairing_note", "text": text, **more})

        def sign_in(link: str) -> None:
            note("Step 2 of 4. Sign in to Tailscale in the page that just opened in your browser, or make a free account there. I go on by myself after that.")
            webbrowser.open(link)

        def turn_on(link: str) -> None:
            note("Step 2 of 4. Turn on HTTPS in the Tailscale page that just opened in your browser. I go on by myself after that.")
            webbrowser.open(link)  # in your own browser, where you are signed in

        note("One moment…")
        try:
            if not (tailscale := connect_phone.program()):
                if step != "install":
                    return note("Step 1 of 4. Your phone reaches this laptop through Tailscale, a free program that connects only your own devices, encrypted. "
                                + ("Click Install, and install it from the page that opens." if sys.platform == "darwin" else "When you click Install, Windows asks whether it may change your device: choose Yes."), button="Install Tailscale", step="install")
                note("Step 1 of 4. Installing Tailscale. That takes a minute or two. If Windows asks, choose Yes.")
                tailscale = await asyncio.to_thread(connect_phone.install)
                await asyncio.to_thread(connect_phone.runs, tailscale, connect_phone.STARTS_SECONDS)
            if await asyncio.to_thread(connect_phone.runs, tailscale) != "Running":
                await asyncio.to_thread(connect_phone.sign_in, tailscale, sign_in)
            url = await asyncio.to_thread(connect_phone.connect, self.config["port"], turn_on)
        except connect_phone.NotYet as problem:
            return note(str(problem))
        except Exception as error:
            return note(f"Tailscale didn’t answer: {error}")
        self.config.values["phone_url"] = url
        self.config.save()
        end = time.monotonic() + connect_phone.WAIT_SECONDS
        if step != "code" and not await asyncio.to_thread(connect_phone.has_phone, tailscale):
            note("Step 3 of 4. Scan this with your phone’s camera, install Tailscale there, and sign in to the same account as on this laptop. I go on by myself after that.",
                 svg=self.code(connect_phone.DOWNLOAD), button="My phone has it already", step="code")
            while not await asyncio.to_thread(connect_phone.has_phone, tailscale):
                if time.monotonic() > end:
                    return note("I haven’t seen your phone in Tailscale yet. Click “Connect a phone” when you want to go on.")
                await asyncio.sleep(PHONE_LOOK_SECONDS)
        self._code_until = time.monotonic() + connect_phone.WAIT_SECONDS
        client.push(self.pairing())

    @staticmethod
    def code(link: str) -> str:
        import qrcode
        import qrcode.image.svg

        return qrcode.make(link, image_factory=qrcode.image.svg.SvgPathImage, border=2).to_string().decode()

    def pairing(self) -> dict:
        link = f"{self.config['phone_url'].rstrip('/')}/#{self.config['phone_token']}"
        return {"t": "pairing", "svg": self.code(link), "link": link}

    async def stream(self, client: Client) -> None:
        """Send the screen as fast as this phone can take it, and nothing while it is still."""
        loop, last, was_off = asyncio.get_running_loop(), None, False
        step, quick, sent, there, still, sharp = 0, 0, 0.0, None, 0.0, True  # step: in SHARPNESS. sharp: the last picture was as good as it gets
        client.seen.set()

        def capture():
            image = self.desktop.grab()
            print_ = image.reduce(4).tobytes()
            if print_ == last and (sharp or time.monotonic() - still < 0.4):
                return print_, None
            size, quality = SHARPNESS[step if print_ != last else 0]
            return print_, self.desktop.jpeg(image, round(client.width * size), quality)

        while True:
            began = time.monotonic()
            await client.seen.wait()
            if sent and client.seen_at > sent:
                took, sent = client.seen_at - sent, 0.0
                if not (sharp and step):  # the one good picture in between says nothing about the small ones
                    quick = quick + 1 if took < FAST_PICTURE else 0
                    if took > SLOW_PICTURE:
                        step = min(step + 1, len(SHARPNESS) - 1)
                    elif quick >= 12:
                        step, quick = max(step - 1, 0), 0
            try:
                fingerprint, jpeg = await loop.run_in_executor(self.desktop.eyes, capture)
            except Exception as error:
                if not was_off:
                    client.push({"t": "screen_off", "why": str(error)})
                was_off, last = True, None
                await asyncio.sleep(1)
                continue
            x, y = self.desktop.cursor()
            if there != (there := (round(x, 4), round(y, 4))):
                client.push({"t": "cursor", "x": there[0], "y": there[1]})
            if fingerprint != last:
                still = time.monotonic()
            if jpeg:
                sharp = step == 0 or fingerprint == last
                last, was_off, sent = fingerprint, False, time.monotonic()
                client.seen.clear()
                client.push(SCREEN + jpeg)
            await asyncio.sleep(max(0.005, 1 / 20 - (time.monotonic() - began)))
