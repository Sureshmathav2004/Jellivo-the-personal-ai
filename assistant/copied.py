"""What you copied lately, for "paste the link I copied earlier". It is only kept in memory: when Jellivo ends, it is gone. Passwords, codes and card numbers are left out
where that can be seen: from what the app that they come from tells Windows, and from what they look like."""

from __future__ import annotations

import asyncio
import ctypes
import re
import sys
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .memory import SECRET

if TYPE_CHECKING:
    from .desktop import Desktop

LOOK_SECONDS = 0.7
MOST, LONGEST, ALL_LETTERS = 30, 20_000, 200_000  # with this, it can't take more than about half a megabyte
KEPT_SECONDS = 24 * 3600
LINK = re.compile(r"(?:https?://|www\.)\S+", re.I)
MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"\+?\d[\d ()/-]{6,}\d")
# Password managers and browsers mark a password with these, so that nothing keeps it.
PRIVATE = ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")
UNLESS = ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")  # these say 0 when it may not be kept
KEY = re.compile(r"(?:sk|pk|rk|ghp|gho|ghs|ghu|github_pat|glpat|xox[a-z]|AKIA|ASIA|AIza|ya29|eyJ|hf|npm|pypi)[-_.]?[\w.+/=-]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY", re.A)
SECRET_LINK = re.compile(r"[?&#](?:[\w-]*(?:token|secret|password|passwd|pwd|signature|api_?key|access_?key)|key|code|sig|auth|otp)=|//[^/\s:@]+:[^/\s@]+@", re.I)


@dataclass
class Copy:
    text: str
    kind: str  # link, email address, phone number or text
    when: float
    where: str = ""  # the window that was in front

    @property
    def called(self) -> str:
        return f"the {self.kind} you copied" + (f" in {self.where}" if self.where else "")


def ago(when: float) -> str:
    minutes = int((time.time() - when) / 60)
    return "just now" if minutes < 1 else f"{minutes} minute{'s' * (minutes > 1)} ago" if minutes < 60 else f"{minutes // 60} hour{'s' * (minutes >= 120)} ago"


def kind(text: str) -> str:
    text = text.strip()
    return "link" if LINK.fullmatch(text) else "email address" if MAIL.fullmatch(text) else "phone number" if PHONE.fullmatch(text) and 7 <= len(re.sub(r"\D", "", text)) <= 15 else "text"


def _card(digits: str) -> bool:
    """Do the digits add up as those of a bank card do?"""
    total = sum(sum(divmod(2 * int(d), 10)) if i % 2 else int(d) for i, d in enumerate(reversed(digits)))
    return 13 <= len(digits) <= 19 and total % 10 == 0


def secret(text: str) -> bool:
    """Does it look like a password, a code or a card? Rather one too many than one too few."""
    text = text.strip()
    if SECRET.search(text) or KEY.search(text) or any(_card(re.sub(r"\D", "", n)) for n in re.findall(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)", text)):
        return True
    if LINK.fullmatch(text):
        return bool(SECRET_LINK.search(text))
    if re.fullmatch(r"\d{3,8}|\d{3}[ -]\d{3}", text):  # a code that was sent to you
        return True
    if re.search(r"\s", text) or not 6 <= len(text) <= 200 or MAIL.fullmatch(text) or PHONE.fullmatch(text):
        return False
    if re.fullmatch(r"(?:[A-Za-z]:)?(?:[\\/]?[\w .()-]+[\\/])+[\w .()-]*|[\w-]+(?:\.[A-Za-z]\w{0,4})", text):  # a path or a file
        return False
    if not re.search(r"\d", text) and not re.search(r"[^\w.'’-]", text):  # "Meeting-notes"
        return False
    sorts = sum(bool(re.search(p, text)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w]|_"))
    return sorts >= 3 or sorts == 2 and bool(re.search(r"\d", text)) and bool(re.search(r"[A-Za-z]", text)) and len(text) >= 8


def number() -> int:
    """It goes up with everything that is copied. Asking costs nothing, and opens nothing."""
    return ctypes.windll.user32.GetClipboardSequenceNumber() if sys.platform == "win32" else 0


def _api():
    from ctypes import c_int, c_size_t, c_uint, c_void_p, c_wchar_p

    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    for function, result, given in ((user32.OpenClipboard, c_int, [c_void_p]), (user32.GetClipboardData, c_void_p, [c_uint]), (user32.IsClipboardFormatAvailable, c_int, [c_uint]),
                                    (user32.RegisterClipboardFormatW, c_uint, [c_wchar_p]), (user32.SetClipboardData, c_void_p, [c_uint, c_void_p]), (kernel32.GlobalLock, c_void_p, [c_void_p]),
                                    (kernel32.GlobalUnlock, c_int, [c_void_p]), (kernel32.GlobalSize, c_size_t, [c_void_p]), (kernel32.GlobalAlloc, c_void_p, [c_uint, c_size_t])):
        function.restype, function.argtypes = result, given
    return user32, kernel32


def _open(user32) -> bool:
    for _ in range(8):  # the app that copies may still have it open
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.03)
    return False


def read() -> str:
    """The text that was copied. Nothing if it is something else, or marked as private."""
    user32, kernel32 = _api()
    there = lambda name: user32.IsClipboardFormatAvailable(user32.RegisterClipboardFormatW(name))
    if any(there(name) for name in PRIVATE) or not user32.IsClipboardFormatAvailable(13) or not _open(user32):
        return ""

    def data(format_: int) -> bytes:
        if not (handle := user32.GetClipboardData(format_)) or not (at := kernel32.GlobalLock(handle)):
            return b""
        try:
            return ctypes.string_at(at, min(kernel32.GlobalSize(handle), 2 * LONGEST + 4))
        finally:
            kernel32.GlobalUnlock(handle)

    try:
        for name in UNLESS:
            if there(name) and data(user32.RegisterClipboardFormatW(name))[:4] == b"\0\0\0\0":
                return ""
        raw = data(13)
        return raw[:len(raw) // 2 * 2].decode("utf-16-le", "ignore").split("\0")[0]
    finally:
        user32.CloseClipboard()


def put(text: str) -> None:
    """Copy this, as if you had done it."""
    user32, kernel32 = _api()
    raw = (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")
    handle = kernel32.GlobalAlloc(2, len(raw))  # movable, as the clipboard wants it
    ctypes.memmove(kernel32.GlobalLock(handle), raw, len(raw))
    kernel32.GlobalUnlock(handle)
    if not _open(user32):
        raise RuntimeError("another app is using the clipboard")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(13, handle):
            raise RuntimeError("Windows didn’t take it")
    finally:
        user32.CloseClipboard()


class Copies:
    def __init__(self, desktop: Desktop, on):
        self.desktop, self.on = desktop, on
        self.all: list[Copy] = []  # the newest first
        self._number: int | None = None

    def add(self, text: str, where: str = "") -> bool:
        text = text.replace("\r\n", "\n")
        if not text.strip() or len(text) > LONGEST or secret(text):
            return False
        self.all = [Copy(text, kind(text), time.time(), where), *(c for c in self.all if c.text != text)][:MOST]
        while sum(len(c.text) for c in self.all) > ALL_LETTERS:
            self.all.pop()
        return True

    def lately(self) -> list[Copy]:
        self.all = [c for c in self.all if time.time() - c.when < KEPT_SECONDS]
        return self.all

    def look(self) -> None:
        """Has something been copied since the last time?"""
        now = number()
        if now == self._number:
            return
        first, self._number = self._number is None, now
        if first or not self.on():  # what was there before Jellivo isn't looked at
            return
        window = self.desktop.in_front()
        if self.desktop._secret(window.handle, window.title):
            return
        if text := read():
            self.add(text, re.split(r" [-–—] ", window.title)[-1][:40])

    async def watch(self) -> None:
        loop, troubled = asyncio.get_running_loop(), False
        while True:
            await asyncio.sleep(LOOK_SECONDS)
            if number() == self._number:
                continue
            try:
                await loop.run_in_executor(None, self.look)
            except Exception as error:
                if not troubled:
                    print("copied:", type(error).__name__, error)
                troubled = True


# ---- what you say about it -----------------------------------------------------------
_KIND = r"(?P<kind>links?|urls?|web ?(?:address|site)|addresses|address|e-?mail(?: address)?|(?:phone |mobile )?number|text|thing|one|message|paragraph|sentence|code)"
_WHICH = r"(?P<which>last|latest|previous|second(?: last| to last)?|third(?: last| to last)?|other|first)"
_SINCE = r"(?: (?:earlier|before|just now|previously|a (?:while|minute|moment) ago|last|first|before (?:that|this|it)))?"
PASTE = re.compile(rf"(?:paste|put|insert|type|write) (?:in )?(?:(?:the|that|my) (?:{_WHICH} )?{_KIND}(?: (?:that |which )?(?:i(?:'ve| have| had)?) (?:just )?copied(?P<since>{_SINCE}))|what i (?:just )?copied(?P<ago>{_SINCE})|"
                   rf"(?:the|my) (?P<old>last|previous|second last|third last) (?:copied )?(?P<sort>link|url|copy|copied (?:text|link|thing)))(?: (?:here|in here|there))?")
_KINDS = {"link": "link", "url": "link", "web": "link", "email": "email address", "e-mail": "email address", "phone": "phone number", "mobile": "phone number", "number": "phone number"}


def asked(said: str) -> dict | None:
    """ "paste the link I copied earlier": which kind, and how many of them back. None if it takes more thought."""
    if not (m := PASTE.fullmatch(said)):
        return None
    word = (m["kind"] or m["sort"] or "").removeprefix("copied ")
    sort = next((k for w, k in _KINDS.items() if word.startswith(w)), "")
    if word in ("address", "addresses", "code", "message", "paragraph", "sentence"):
        return None  # Claude looks which one that is
    which = m["which"] or m["old"] or ""
    before = "before" in (m["since"] or m["ago"] or "") and not sort
    back = 2 if which.startswith("third") else 1 if which.startswith(("second", "previous", "other")) or before else 0
    return None if which == "first" else {"kind": sort, "back": back}
