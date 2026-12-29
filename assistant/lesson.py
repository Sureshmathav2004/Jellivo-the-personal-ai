"""“Watch me”: you do a job yourself, and the assistant learns the steps. It only looks between that and “done”.

It never writes down which letters you press. What you typed is read from the field when you leave it, and never from a password field.
"""

from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable
from urllib.parse import urlsplit

from .desktop import BROWSERS, Desktop
from .memory import SECRET

WATCH_ME = (r"(?:please )?(?:(?:now |just )?watch (?:me|what i(?:'m| am)? do(?:ing)?|how i do (?:it|this|that))|(?:let me|i(?:'ll| will| want to| would like to|'d like to)) (?:show|teach) you"
            r"(?: how(?: i do (?:it|this|that)|(?: it| this)(?: is|'s) done)?| something| a (?:new )?(?:process|job|routine|task)| this(?: process| job)?)?|learn from me)")
LEARN = r"(?:remember|learn|memori[sz]e|save|record) (?:this|the|that|my) (?:whole )?(?:process|procedure|workflow|routine|job|task|steps?)(?: (?:as|and call it|called) (.+))?"
DONE = re.compile(r"\W*(?:(?:ok|okay|alright|all right|right|and|so|now|yes|jellivo|nova)[ ,.]+)*(?:(?:(?:i(?:'m| am) |we(?:'re| are) |it(?:'s| is) )?(?:all )?(?:done|finished|ready)|the end|"
                  r"that(?:'s| is| was) (?:it|all|everything|the end))(?: now| then)?|(?:stop|finish|end) (?:watching|recording|learning)(?: me)?)(?:[ ,.]+(?:jellivo|nova|thanks|thank you|please))*\W*", re.I)
LONGEST_SECONDS = 900
MOST = 80
PRIVATE = re.compile(r"\b(?:pass(?:word|code|phrase)|pin|cvv|cvc|security code|card number|sort code|account number|iban)\b", re.I)
QUIET_KEYS = {"shift", "shift_l", "shift_r", "ctrl", "ctrl_l", "ctrl_r", "alt", "alt_l", "alt_r", "alt_gr", "cmd", "cmd_l", "cmd_r", "caps_lock", "num_lock"}
HELD = {"ctrl": "ctrl", "alt": "alt", "cmd": "win"}
RULES = """\
Learning a job: “when I say work time, open Outlook and put Chrome on the left” and “work time means …” give you a routine: save it at once with save_routine under exactly \
the words that they will say (work time), do nothing of it now, and answer with one short sentence, such as “Say work time, and I do both.”. If a part of it can't be a step, save the rest and say \
what is missing. “Add my calendar to work time” or “work time without the music” changes it: save all of its steps again. If they say something like “remember this process” right after you did it for them, save those steps with \
save_routine. If they want to show you how they do it themselves, call watch_me, say that you are watching and that they should say \
“done” at the end, and do nothing more until you get their steps."""
TEACH = """[They have just shown you how they do a job, so that you can do it for them next time.{name} This is what they did, as the laptop saw it, \
with what they said meanwhile:
{steps}
Make a routine of it. Leave out detours, mistakes and clicks that only put the cursor somewhere or brought a window to the front: use \
open_app, open_url and type_text with `into` for those. Click by the exact names above. What will differ each time, such as a name, a date \
or a message, becomes {{blank}}, if there is one such thing. A person, address or place that looks the same every time stays as it is. Never put a password in it: if one was needed, end the routine before that, \
and say so. Do nothing on the screen now. Save it with save_routine{under}. Then tell them in at most three short sentences \
which steps you have learned, in plain words, and what to say to have it done, and ask whether that is right. A yes to that only means that you have learned it well: don't run it then. If the steps make no sense or \
something essential couldn’t be read, ask about that one thing first.]"""


class Lesson:
    def __init__(self, desktop: Desktop, name: str = "", listen: bool = True):
        self.desktop, self.name, self.steps = desktop, name.strip(), []
        self.began = time.monotonic()
        self.thread = ThreadPoolExecutor(1, "lesson")  # in the order in which you did it
        self._field: dict = {}  # where you are typing: its name, and what was in it before
        self._typing = False
        self._held: set[str] = set()
        self._front: tuple = ()
        self._page = ""
        self._last_click: tuple = (0.0, 0, 0)
        self._waiting = 0
        self._over = threading.Event()
        self._listeners: list = []
        self._after(self._begin)
        if listen:
            self._listeners = [desktop._ms.Listener(on_click=self._clicked), desktop._kb.Listener(on_press=self._pressed, on_release=self._released)]
            for listener in self._listeners:
                listener.start()
            threading.Thread(target=self._keep_looking, daemon=True).start()

    # ---- what comes in --------------------------------------------------------
    def _clicked(self, x: int, y: int, button, pressed: bool, *_) -> None:
        if pressed:
            when, twice = time.monotonic(), False
            before, bx, by = self._last_click
            twice, self._last_click = when - before < 0.5 and abs(x - bx) + abs(y - by) < 8, (when, x, y)
            self._after(self._click, x, y, button.name, twice)

    def _pressed(self, key, *_) -> None:
        name = getattr(key, "name", None) or ""
        if name in QUIET_KEYS:
            self._held.add(name.split("_")[0])
            return
        held = [HELD[h] for h in ("ctrl", "alt", "cmd") if h in self._held]
        if held or name and name not in ("space", "backspace"):
            char = getattr(key, "char", None) or ""
            if held and len(char) == 1 and ord(char) < 32:  # with Ctrl, Windows gives a letter's number in the alphabet
                char = chr(ord(char) + 96)
            shift = ["shift"] * ("shift" in self._held)
            self._after(self._key, "+".join([*held, *shift, name or char.lower() or "?"]))
        else:
            self._after(self._letter)  # not which one

    def _released(self, key, *_) -> None:
        self._held.discard((getattr(key, "name", None) or "").split("_")[0])

    def said(self, text: str) -> None:
        self._after(self._add, f"they said: “{text}”")

    def finish(self) -> list[str]:
        """The steps, in words."""
        self._over.set()
        for listener in self._listeners:
            listener.stop()
        self._after(self._leave_field)
        self.thread.shutdown(wait=True)
        return self.steps

    def for_ai(self, steps: list[str]) -> str:
        return TEACH.format(steps="\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)), name=f" They call it “{self.name}”." if self.name else "",
                            under=f" under the name “{self.name}”" if self.name else ", under a short name that they would say")

    # ---- on the lesson's own thread ---------------------------------------------
    def _after(self, function: Callable, *args) -> None:
        def do():
            try:
                function(*args)
            except Exception as error:
                print("lesson:", type(error).__name__, error)
            finally:
                self._waiting -= 1
        try:
            self.thread.submit(do)
            self._waiting += 1
        except RuntimeError:
            pass  # it is over

    def _add(self, step: str) -> None:
        if len(self.steps) < MOST and (not self.steps or self.steps[-1] != step):
            self.steps.append(step)

    def _begin(self) -> None:
        self._look()
        self._field = self.desktop.focused()

    def _keep_looking(self) -> None:
        while not self._over.wait(0.7) and time.monotonic() - self.began < LONGEST_SECONDS:
            if self._waiting < 2:
                self._after(self._look)
        for listener in self._listeners:
            listener.stop()

    def _look(self) -> None:
        """Another window in front, or another page in the browser?"""
        front = self.desktop.in_front()
        if not front.handle or front.title == self.desktop.own_title:
            return
        if self.desktop.secret_at():
            return self._add("in front now: a password manager, whose content you can’t see")
        if (front.handle, front.process) != self._front[:2]:
            self._leave_field()
            self._front = front.handle, front.process
            self._add(f"in front now: “{front.title}” ({front.process})")
        if front.process in BROWSERS and (address := self.desktop.address()) and "." in address:
            url = urlsplit(address if "://" in address else f"https://{address}")
            page = f"{url.netloc}{url.path}".rstrip("/")  # what comes after a question mark can be private
            if page != self._page and url.netloc and " " not in address and not self._typing:
                self._page = page
                self._add(f"the page is now {page}")

    def _click(self, x: int, y: int, button: str, twice: bool) -> None:
        thing = self.desktop.thing_at(x, y)
        self._leave_field()
        if not thing:
            return  # the assistant's own window
        self._look()
        where = f" in “{thing['window']}” ({thing['app']})"
        name = f"{thing['kind'] or 'something'} “{thing['name'][:100]}”" if thing["name"] else "something without a name"
        if thing.get("password"):
            name = "a password field"
        if twice and self.steps and self.steps[-1].startswith("clicked "):
            self.steps[-1] = "double-" + self.steps[-1]
        else:
            self._add(f"{'right-' if button == 'right' else ''}clicked {name}{where}")
        time.sleep(0.15)
        self._field = self.desktop.focused()

    def _key(self, keys: str) -> None:
        if keys in ("enter", "tab", "esc") or "+" in keys or keys.startswith("f") and keys[1:].isdigit():
            self._leave_field()
        elif self._typing:
            return  # the cursor was moved within the text
        self._add(f"pressed {keys}")
        time.sleep(0.15)
        self._look()
        self._field = self.desktop.focused()

    def _letter(self) -> None:
        now = self.desktop.focused()
        if not self._typing:
            self._typing = True
            if now.get("name") != self._field.get("name"):
                self._field = now | {"value": None}  # it began before this field was looked at
        if now.get("name") == self._field.get("name"):
            self._field |= {"now": now.get("value"), "password": now.get("password") or self._field.get("password")}

    def _leave_field(self) -> None:
        if not self._typing:
            return
        self._typing = False
        field, into = self._field, f" into “{self._field['name'][:80]}”" if self._field.get("name") else ""
        if field.get("password") or PRIVATE.search(field.get("name") or ""):
            return self._add("typed a password or something as private, which was not recorded")
        now = self.desktop.focused()
        written = now.get("value") if now.get("name") == field.get("name") and now.get("value") else field.get("now")
        before = field.get("value") or ""
        if not written:
            return self._add(f"typed something that couldn’t be read{into}")
        if SECRET.search(written):
            return self._add(f"typed something private{into}, which was not recorded")
        kept = f", after “{before[-60:]}”, which was there already" if before and written.startswith(before) and written != before else ""
        self._add(f"typed “{(written[len(before):] if kept else written)[:500]}”{into}{kept}")
