"""Eyes and hands: capture the screen, read on-screen controls, move the mouse and type."""

from __future__ import annotations

import io
import os
import math
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterator

from PIL import Image, ImageChops, ImageDraw

from .backstage import IN_FRONT_ONLY, Backstage

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import ctypes

    sys.coinit_flags = 0  # for comtypes: any thread may use what another one found, as Microsoft advises for reading the screen

    # Real pixels everywhere, so screenshots, controls and clicks share one coordinate system.
    # Must run before pynput loads.
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except OSError:
        pass

TERMINALS = {"windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "openconsole.exe",
             "wsl.exe", "mintty.exe", "powershell_ise.exe"}
# What apps are made with, as Windows names it, where a press through Windows does the same as a click and never blocks the app:
# Chrome and apps built on it, Firefox, and the two kinds that Microsoft makes now. All others get a click with the real mouse.
SAFE_TO_PRESS = {"Chrome", "Gecko", "WPF", "XAML"}
NOT_DONE = -2147467259  # what Chrome and its relatives answer when a button didn't take the press, such as an extension's in Brave. So nothing has happened, and the mouse can do it
DONT_SAVE = re.compile(r"\W*(?:do&?n['’]?&?t sav&?e|do not save|discard(?: changes| all)?|close without saving)\W*", re.I)  # on a button of a window that is about to close
# So much of the screen changes all the time while a video plays. What turns while a page loads is much smaller.
PIECES, FILM, FILM_SECONDS, KNOWN_FILM_SECONDS = 600, 0.04, 0.7, 0.25
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe"}
A_BROWSER = re.compile(r"(?:the )?(?:google |microsoft |ms |mozilla )?(chrome|edge|firefox|brave|opera|vivaldi|arc)(?: browser)?", re.I)
# Blacked out in every picture that the AI gets. The last one is where Windows itself asks for a password.
DOCUMENTS = {f".{end}" for end in ("pdf docx doc odt rtf txt md xlsx xls ods csv pptx ppt odp epub jpg jpeg png gif webp bmp heic tif tiff mp3 m4a wav flac "
                                   "ogg mp4 mkv mov avi webm zip").split()}
PICTURE = 100, 70  # what is smaller is an icon
PAINT = "mspaint.exe"
PAINT_BUTTON = -237, 282  # OK in its colour window, from the middle of the window on a 100 % screen
SECRET_APPS = {"1password.exe", "bitwarden.exe", "keepass.exe", "keepassxc.exe", "lastpass.exe", "dashlane.exe", "nordpass.exe",
               "protonpass.exe", "keeperpasswordmanager.exe", "enpass.exe", "roboform.exe", "credentialuibroker.exe"}
SECRET_TITLE = re.compile(r"1password|bitwarden|lastpass|dashlane|nordpass|proton pass|keeper|.*\bweb vault\b.*", re.I)  # in a browser
KEY_NAMES = {
    "win": "cmd", "windows": "cmd", "super": "cmd", "control": "ctrl", "return": "enter", "escape": "esc", "del": "delete",
    "pageup": "page_up", "pagedown": "page_down", "pgup": "page_up", "pgdn": "page_down",
    "play": "media_play_pause", "next": "media_next", "previous": "media_previous",
    "volume_up": "media_volume_up", "volume_down": "media_volume_down", "mute": "media_volume_mute",
    "printscreen": "print_screen", "capslock": "caps_lock",
}


@dataclass
class Element:
    id: int
    kind: str  # "Words" were read from the picture. Everything else is what the app told Windows about itself
    name: str
    box: tuple[int, int, int, int]  # left, top, right, bottom in screen pixels
    ref: object = None  # the live control, for its exact clickable point
    window: int = 0  # the window or pop-up it is in

    @property
    def center(self) -> tuple[int, int]:
        left, top, right, bottom = self.box
        return (left + right) // 2, (top + bottom) // 2


@dataclass
class Node:
    """A piece of a window, the way the app describes it to screen readers, with all that is in it."""

    kind: str
    name: str
    box: tuple[int, int, int, int]
    role: str = ""  # what a web page calls it, such as row
    ref: object = None
    hidden: bool = False  # out of sight, such as further down in a list
    children: list[Node] = field(default_factory=list)

    @property
    def center(self) -> tuple[int, int]:
        left, top, right, bottom = self.box
        return (left + right) // 2, (top + bottom) // 2

    def walk(self) -> Iterator[Node]:
        yield self
        for child in self.children:
            yield from child.walk()


def moving_part(before: bytes, after: bytes) -> float:
    """How much of the screen is different, from 0 to 1. Roughly, but in no time."""
    if len(before) != len(after):
        return 1.0
    step = max(1, len(after) // PIECES)
    return sum(before[i:i + step] != after[i:i + step] for i in range(0, len(after), step)) / PIECES


KINDS = set("the a an and button link icon tab field box menu item checkbox option".split())  # what people add to a control's name


def browser_called(name: str) -> str:
    """The program of the browser with this name, if it is one."""
    found = A_BROWSER.fullmatch(name.strip())
    return {"edge": "msedge"}.get(found[1].lower(), found[1].lower()) + ".exe" if found else ""


def plain(text: str) -> str:
    """Letters and digits only: text read from a picture often gets a dot or a dash wrong."""
    return re.sub(r"[\W_]+", " ", text).strip().casefold()


def seen_as(text: str) -> str:
    """The same for all texts that look alike in small letters: "Garnet" is easily read as "Gamet"."""
    text = plain(text)
    for looks, like in (("rn", "m"), ("vv", "w"), ("cl", "d"), ("0", "o"), ("1", "l"), ("i", "l"), ("5", "s")):
        text = text.replace(looks, like)
    return text


@dataclass
class Window:
    handle: int
    title: str
    process: str


def turned(part: float) -> float:
    """How far a page has scrolled after this part of the time: off at once, and gently to a stop."""
    return 1 - (1 - min(max(part, 0.0), 1.0)) ** 3


class Desktop(Backstage):
    def __init__(self):
        from pynput import keyboard, mouse

        self._kb, self._ms = keyboard, mouse
        self.keyboard, self.mouse = keyboard.Controller(), mouse.Controller()
        # mss and COM objects belong to the thread that made them: one thread each.
        self.eyes = ThreadPoolExecutor(1, "eyes")
        self.hands = ThreadPoolExecutor(1, "hands")
        self._local = threading.local()
        self.elements: dict[int, Element] = {}
        self.elements_window = self.tree_window = 0
        self.cover = "another window"  # what lay on top of a control that could not be clicked
        self.own_pointer = False  # press controls without your mouse where Windows allows it
        self.pressed = 0  # how often it did
        self._read_at = 0.0
        self._overlay = None
        self.creature = None  # swims to what is clicked, see swim.py
        self._last_number = 0
        self._woken: set[int] = set()  # browser windows that had their time to list the page
        self._in_parts = {"WinUIDesktopWin32WindowClass"}  # kinds of windows whose page has to be read by itself
        self._noticed: set[int] = set()  # Windows' own notifications that show now
        self._greyed: set[str] = set()  # names of controls that are there but can't be used now
        self._words: tuple = (None, [])  # the last picture that was read, and what it said
        self._programs: dict[tuple[int, int], str] = {}  # by window and process
        self._apps: list[tuple[str, str]] = []  # what is installed, once that has been asked
        self.view = b""  # the screen as it was after the last action
        self._film_until = 0.0  # so long it is likely that a video still plays on it
        self.own_title = ""  # of the assistant's own window
        self.last_action = 0.0  # with your mouse or keyboard
        self.last_pointer = 0.0  # with your mouse
        self.last_keys = 0.0
        self.touched = 0.0  # when you last pressed a key or clicked yourself
        self.touched_in = 0  # and in which window
        self._over: tuple[int, int] | None = None  # where the wheel turns
        self.bounds = self.eyes.submit(self._monitor).result()

    # ---- eyes -------------------------------------------------------------
    def _mss(self):
        if not hasattr(self._local, "mss"):
            import mss

            self._local.mss = mss.MSS()
        return self._local.mss

    def _monitor(self) -> dict:
        monitors = self._mss().monitors[1:]
        found = next((m for m in monitors if m.get("is_primary")), monitors[0])
        return {k: found[k] for k in ("left", "top", "width", "height")}

    def grab(self) -> Image.Image:
        """The primary screen. Raises when it can't be captured, for example while locked."""
        if WINDOWS and self._locked():
            raise RuntimeError("the laptop is locked")
        self.bounds = self._monitor()
        shot = self._mss().grab(self.bounds)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def picture(self) -> Image.Image:
        """The screen as the AI may see it: password managers are blacked out."""
        image, windows = self.grab(), self.windows()
        if any(self._secret(handle, title) for handle, title in windows):
            hidden, b = Image.new("L", image.size), self.bounds
            for handle, title in reversed(windows):  # back to front, because what lies on top of it may be seen
                if not ctypes.windll.user32.IsIconic(ctypes.c_void_p(handle)):
                    left, top, right, bottom = self._box(handle)
                    ImageDraw.Draw(hidden).rectangle((left - b["left"], top - b["top"], right - b["left"] - 1, bottom - b["top"] - 1),
                                                     fill=255 * self._secret(handle, title))
            image.paste((0, 0, 0), mask=hidden)
        if self.at_work:
            self._as_if_in_front(image)
        return image

    def outline(self, image: Image.Image) -> Image.Image:
        """A small copy to compare with a later one, without the assistant's own window: that changes with every word you say."""
        small, b = image.reduce(6), self.bounds
        for handle, title in self.windows():
            if title == self.own_title:
                left, top, right, bottom = self._box(handle)
                ImageDraw.Draw(small).rectangle([v // 6 for v in (left - b["left"], top - b["top"], right - b["left"] + 5, bottom - b["top"] + 5)], fill=0)
        return small

    @staticmethod
    def difference(before: Image.Image, after: Image.Image) -> float:
        """Which part of the screen looks different, from 0 to 1."""
        if before.size != after.size:
            return 1.0
        changed = ImageChops.difference(before, after).convert("L").point(lambda v: 255 * (v > 6)).histogram()[255]
        return changed / (before.width * before.height)

    @property
    def locked(self) -> bool:
        return WINDOWS and self._locked()

    @staticmethod
    def _locked() -> bool:
        user32 = ctypes.windll.user32
        user32.OpenInputDesktop.restype = ctypes.c_void_p
        desk = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
        if not desk:
            return True
        user32.CloseDesktop(ctypes.c_void_p(desk))
        return False

    @staticmethod
    def jpeg(image: Image.Image, width: int, quality: int = 70) -> bytes:
        if image.width > width:
            image = image.resize((width, round(image.height * width / image.width)), Image.BILINEAR)
        out = io.BytesIO()
        image.save(out, "JPEG", quality=quality)
        return out.getvalue()

    def fingerprint(self) -> bytes:
        if self.at_work:  # what you do meanwhile is none of its business
            return self._backstage_print()
        return self.grab().reduce(6).tobytes()

    def settle(self, before: bytes, patience: float, longest: float = 2.5) -> bool:
        """Wait only as long as needed: until something changes (up to `patience`), then until it stops changing. A film never does."""
        started, last, changed, moving = time.monotonic(), before, False, 0.0
        still_playing = started < self._film_until
        while time.monotonic() - started < max(longest, patience):
            time.sleep(0.05)
            now = self.fingerprint()
            if changed and now == last:
                self._film_until = 0.0
                break
            if not changed or moving_part(last, now) < FILM:
                moving = time.monotonic()  # from now on, perhaps
            elif time.monotonic() - moving > (KNOWN_FILM_SECONDS if still_playing else FILM_SECONDS):
                self._film_until, last = time.monotonic() + 60, now
                break
            changed = changed or now != before
            if not changed and time.monotonic() - started > patience:
                break
            last = now
        self.view = last
        return changed

    def reacts(self, before: bytes, patience: float) -> bool:
        """Does anything change? Unlike settle, it doesn't wait until that is finished."""
        end = time.monotonic() + patience
        while (now := self.fingerprint()) == before and time.monotonic() < end:
            time.sleep(0.03)
        self.view = now
        return now != before

    def cursor(self) -> tuple[float, float]:
        """Pointer position as a fraction of the screen."""
        return self.fraction(*self.mouse.position)

    def fraction(self, x: int, y: int) -> tuple[float, float]:
        b = self.bounds
        return (x - b["left"]) / b["width"], (y - b["top"]) / b["height"]

    def point(self, fx: float, fy: float) -> tuple[int, int]:
        b = self.bounds
        fx, fy = min(max(fx, 0), 0.9999), min(max(fy, 0), 0.9999)
        return b["left"] + int(fx * b["width"]), b["top"] + int(fy * b["height"])

    # ---- windows and controls ----------------------------------------------
    def in_front(self) -> Window:
        if not WINDOWS:
            return Window(0, "", "")
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        handle = user32.GetForegroundWindow() or 0
        return Window(handle, self._title(handle), self._program(handle))

    def window(self) -> Window:
        """Where Jellivo looks, clicks and types: the window in front, or that of a job that goes on behind it."""
        if self.at_work and self.still_open(self.at_work):
            return Window(self.at_work, self._title(self.at_work), self._program(self.at_work))
        return self.in_front()

    @staticmethod
    def _title(handle: int) -> str:
        title = ctypes.create_unicode_buffer(300)
        ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(handle), title, 300)
        return title.value

    def _program(self, handle: int) -> str:
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(handle), ctypes.byref(pid))
        if (handle, pid.value) not in self._programs:
            try:
                import psutil

                self._programs[handle, pid.value] = psutil.Process(pid.value).name().lower()
            except Exception:
                return ""
        return self._programs[handle, pid.value]

    def _secret(self, handle: int, title: str) -> bool:
        """Is it a password manager's window?"""
        program = self._program(handle).replace(" ", "")
        return program in SECRET_APPS or program in BROWSERS and bool(SECRET_TITLE.fullmatch(title))

    def secret_at(self, x: int | None = None, y: int | None = None) -> bool:
        """Is a password manager in front, or at this place?"""
        if not WINDOWS:
            return False
        handle = self.window().handle if x is None or self.at_work else self._window_at(x, y)
        return self._secret(handle, self._title(handle))

    @staticmethod
    def _box(handle: int) -> tuple[int, int, int, int]:
        """Where a window is, without the invisible edge that Windows adds."""
        from ctypes import wintypes

        r = wintypes.RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(handle), 9, ctypes.byref(r), ctypes.sizeof(r)):
            ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(handle), ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def _inside(self, window: int, x: int, y: int) -> bool:
        left, top, right, bottom = self._box(window)
        return left <= x < right and top <= y < bottom

    def in_terminal(self) -> bool:
        return self.window().process in TERMINALS

    def _uia(self):
        """Windows UI Automation: the exact names and places of controls, as screen readers get them."""
        if not hasattr(self._local, "uia"):
            import comtypes
            import comtypes.client

            comtypes.CoInitializeEx(sys.coinit_flags)
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as U

            client = comtypes.client.CreateObject("{e22ad333-b25f-460c-83d0-0581107395c9}", interface=U.IUIAutomation2)
            client.TransactionTimeout = 6000  # an app that is stuck would hold everything up for 20 seconds, for each question
            # One cached read of the whole window instead of one cross-process call per property.
            cache = client.CreateCacheRequest()
            for prop in (U.UIA_NamePropertyId, U.UIA_ControlTypePropertyId, U.UIA_BoundingRectanglePropertyId,
                         U.UIA_LocalizedControlTypePropertyId, U.UIA_IsEnabledPropertyId, U.UIA_IsOffscreenPropertyId, U.UIA_AriaRolePropertyId):
                cache.AddProperty(prop)
            cache.TreeScope = U.TreeScope_Subtree
            # The raw view, because the tidier one leaves out Edge's address bar and Back button.
            # Menu items are kept even when "off screen": some apps say that of items in an open menu.
            cache.TreeFilter = client.CreateAndCondition(client.RawViewCondition, client.CreateOrCondition(
                client.CreatePropertyCondition(U.UIA_IsOffscreenPropertyId, False),
                client.CreatePropertyCondition(U.UIA_ControlTypePropertyId, U.UIA_MenuItemControlTypeId)))
            kinds = {getattr(U, f"UIA_{k}ControlTypeId"): k for k in (
                "Button", "CheckBox", "ComboBox", "Edit", "Hyperlink", "ListItem", "MenuItem", "RadioButton", "TabItem",
                "TreeItem", "Document", "SplitButton", "Slider", "Spinner", "DataItem", "Text", "Image", "Custom", "Group")}
            self._local.uia = (U, client, cache, kinds)
        return self._local.uia

    @staticmethod
    def _popups(handle: int) -> list[int]:
        """Open menus and drop-downs are windows of their own. They come first: they cover the rest."""
        from ctypes import wintypes

        user32, found = ctypes.windll.user32, []
        user32.GetWindow.restype = ctypes.c_void_p
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(handle), ctypes.byref(pid))

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if hwnd == handle:
                return False  # windows come front to back: what is behind the front window doesn't matter
            other, name = wintypes.DWORD(), ctypes.create_unicode_buffer(64)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(other))
            user32.GetClassNameW(hwnd, name, 64)
            if user32.IsWindowVisible(hwnd) and (other.value == pid.value or name.value == "#32768"):
                found.append(hwnd)
            return True

        user32.EnumWindows(visit, 0)
        return found

    def read_controls(self, words: bool = False) -> list[Element]:
        """Everything clickable in the front window, numbered. Runs on the hands thread.

        Some apps don't tell Windows about their buttons. For those, and when asked, it adds the words on the screen.
        """
        self.elements = {}
        self._greyed.clear()
        window = self.window()
        self.elements_window = window.handle
        if not WINDOWS or not window.handle or self._secret(window.handle, window.title) or self.frozen(window.handle):
            return []
        if window.process == PAINT and self._paint_asks(window.handle):
            page, frame = [], []  # only its picture is read, else it freezes
        else:
            page, frame = self._read_front(window.handle)
        web = self._is_browser(window.handle) or bool(self._page_inside(window.handle))
        # Chrome lists a page's controls only once something asks, and then often leaves them out for 10 seconds or more.
        if not page and window.handle not in self._woken and web:
            self._woken.add(window.handle)
            end = time.monotonic() + 5
            while not page and time.monotonic() < end and self.window().handle == window.handle:
                self._wake_page(window.handle)
                time.sleep(0.2)
                page, frame = self._read_front(window.handle)
        found = page + frame  # a web page's own content before the browser's buttons
        # Three or four of a window's controls are always there: minimise, maximise, close.
        if words or (len(page) < 5 if web else len(found) < 8):
            found += self._read_words(window.handle, found)
        found = self._read_notices() + found
        # Numbers aren't used again soon, so a number from an old list can't mean another control in the new one.
        if self._last_number > 9000:
            self._last_number = 0
        for number, element in enumerate(found, self._last_number + 1):
            element.id = self._last_number = number
        self.elements, self._read_at = {e.id: e for e in found}, time.monotonic()
        return found

    def _paint_asks(self, window: int) -> bool:
        """Is Paint's colour window open? As long as it is, Paint freezes for good if anybody asks Windows what is in it. So this is told by its blue button."""
        left, top, right, bottom = self._box(window)
        scale = ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(window)) / 96
        x, y = (left + right) / 2 + PAINT_BUTTON[0] * scale, (top + bottom) / 2 + PAINT_BUTTON[1] * scale
        b = self.bounds
        strip = self.grab().crop((round(x) - b["left"], round(y) - b["top"], round(x) - b["left"] + 1, round(y + 24 * scale) - b["top"]))
        return sum(many for many, (red, _, blue) in strip.getcolors() if blue > 200 and red < 160) > strip.height * 0.6

    def _read_words(self, front: int, known: list[Element]) -> list[Element]:
        """The words in the front window and its pop-ups, except those on controls that are listed already."""
        from ctypes import wintypes

        from .reading import read_words

        user32, windows = ctypes.windll.user32, [*(self._menus if self.at_work else self._popups)(front), front]
        try:
            picture, b, area = self.picture(), self.bounds, None
            for handle in windows:
                r = wintypes.RECT()
                user32.GetWindowRect(ctypes.c_void_p(handle), ctypes.byref(r))
                box = (max(r.left - b["left"], 0), max(r.top - b["top"], 0),
                       min(r.right - b["left"], b["width"]), min(r.bottom - b["top"], b["height"]))
                if box[2] - box[0] > 8 and box[3] - box[1] > 8:
                    area = (min(area[0], box[0]), min(area[1], box[1]), max(area[2], box[2]), max(area[3], box[3])) if area else box
            if not area:
                return []  # on another screen
            picture = picture.crop(area)
            seen = (area, hash(picture.tobytes()))
            if self._words[0] != seen:
                self._words = (seen, read_words(picture))
        except Exception as error:
            print("words:", error)
            return []
        x0, y0, found = b["left"] + area[0], b["top"] + area[1], []
        for text, (left, top, right, bottom) in self._words[1]:
            words = Element(0, "Words", text, (x0 + left, y0 + top, x0 + right, y0 + bottom))
            (x, y), name = words.center, plain(text)
            listed = any(name in plain(e.name) and e.box[0] <= x < e.box[2] and e.box[1] <= y < e.box[3] for e in known)
            if len(name) < 2 or listed or name in self._greyed:
                continue
            words.window = front if self.at_work else self._window_at(x, y)
            if words.window in windows:  # not the words of something else that lies on top
                found.append(words)
        return found

    @staticmethod
    def _window_at(x: int, y: int) -> int:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wintypes.POINT], ctypes.c_void_p
        user32.GetAncestor.argtypes, user32.GetAncestor.restype = [ctypes.c_void_p, wintypes.UINT], ctypes.c_void_p
        return user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(x, y)), 2) or 0  # GA_ROOT

    @staticmethod
    def _class(handle: int) -> str:
        name = ctypes.create_unicode_buffer(64)
        ctypes.windll.user32.GetClassNameW(ctypes.c_void_p(handle), name, 64)
        return name.value

    def _is_browser(self, handle: int) -> bool:
        """Chrome, Edge, Brave, and the many apps built on them."""
        return self._class(handle).startswith("Chrome_WidgetWin")

    def _page_inside(self, window: int) -> int:
        """The web page that an app such as WhatsApp shows in a window of its own making, or 0."""
        from ctypes import wintypes

        user32, pages = ctypes.windll.user32, []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if user32.IsWindowVisible(hwnd) and self._class(hwnd) == "Chrome_WidgetWin_0":
                pages.append(hwnd)
            return not pages

        if window and not self._is_browser(window):
            user32.EnumChildWindows(ctypes.c_void_p(window), visit, 0)
        return pages[0] if pages else 0

    def _page_apart(self, window: int) -> bool:
        """Does an app such as WhatsApp only show a page that really has a window of its own? Giving a field there the cursor
        without the mouse would put that second window on top of the app."""
        page = self._page_inside(window) if WINDOWS and window else 0
        return bool(page) and not ctypes.windll.user32.GetWindow(ctypes.c_void_p(page), 5)  # GW_CHILD

    def _read_whole(self, window: int, cache) -> list:
        """A window with all that is in it. Windows can't hand over some apps in one piece: with WhatsApp it gives up after five seconds.

        From those it gets the page, in no time, and what the app itself has put around it.
        """
        import comtypes

        client, kind = self._uia()[1], self._class(window)
        if kind not in self._in_parts:
            try:
                return [client.ElementFromHandleBuildCache(window, cache)]
            except comtypes.COMError:
                if not self._page_inside(window):
                    raise
                self._in_parts.add(kind)
        if page := self._page_inside(window):
            return [client.ElementFromHandleBuildCache(page, cache), *self._around_page(window, cache)]
        return [client.ElementFromHandleBuildCache(window, cache)]

    def _around_page(self, window: int, cache, seconds: float = 0.6) -> list:
        """The app's own controls, such as the X, level by level and for as long as that is quick."""
        U, client, *_ = self._uia()
        near = cache.Clone()
        near.AddProperty(U.UIA_ClassNamePropertyId)
        near.TreeScope = U.TreeScope_Element | U.TreeScope_Children
        found, end = [], time.monotonic() + seconds
        try:
            level = [client.ElementFromHandleBuildCache(window, near)]
            while level and time.monotonic() < end and len(found) < 150:
                inside = level.pop(0).GetCachedChildren()
                for item in (inside.GetElement(i) for i in range(inside.Length if inside else 0)):
                    if item.CachedClassName != "Chrome_WidgetWin_0" and not (item.CachedClassName or "").endswith("WebView2"):
                        found.append(item)
                        level.append(item.BuildUpdatedCache(near))
        except Exception as error:  # the page is what matters
            print("around the page:", error)
        return found

    def _wake_page(self, window: int) -> None:
        """Ask the still empty page to scroll itself into view. Nothing moves, but Chrome then sends the page's controls."""
        from ctypes import wintypes

        user32, pages = ctypes.windll.user32, []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            name = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, name, 64)
            if name.value == "Chrome_RenderWidgetHostHWND" and user32.IsWindowVisible(hwnd):
                pages.append(hwnd)
            return True

        user32.EnumChildWindows(ctypes.c_void_p(window), visit, 0)
        try:
            U, client, *_ = self._uia()
            top = [client.RawViewWalker.GetFirstChildElement(client.ElementFromHandle(hwnd)) for hwnd in pages]
            if not pages and (inside := self._page_inside(window)):
                top = [client.ElementFromHandle(inside).FindFirst(U.TreeScope_Descendants, client.CreatePropertyCondition(U.UIA_ControlTypePropertyId, U.UIA_DocumentControlTypeId))]
            for page in top:
                pattern = page and page.GetCurrentPattern(U.UIA_ScrollItemPatternId)
                if pattern:
                    pattern.QueryInterface(U.IUIAutomationScrollItemPattern).ScrollIntoView()
        except Exception as error:
            print("controls:", error)

    def _read_front(self, window: int) -> tuple[list[Element], list[Element]]:
        page: list[Element] = []
        frame: list[Element] = []
        menus: list[tuple[int, tuple[int, int, int, int]]] = []
        for handle in [*(self._menus if self.at_work else self._popups)(window), window]:
            try:
                self._read_window(handle, page, frame, menus)
            except Exception as error:  # an app without accessibility support: the picture still works
                print("controls:", error)
        return page, frame

    def _read_notices(self) -> list[Element]:
        self._noticed, found = set(), []
        try:
            self._noticed = set() if self.at_work else set(self._notices())
        except Exception as error:
            print("notifications:", type(error).__name__)
        for handle in self._noticed:
            try:
                self._read_window(handle, found, found, [])
            except Exception as error:
                print("notification:", error)
        return [e for e in found if e.name][:12]

    def _notices(self) -> list[int]:
        """Windows' own notifications: they lie over everything, and "dismiss" means theirs."""
        from ctypes import wintypes

        user32, found = ctypes.windll.user32, []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            cloaked = wintypes.DWORD()
            if user32.IsWindowVisible(hwnd) and self._class(hwnd) == "Windows.UI.Core.CoreWindow" and not ctypes.windll.dwmapi.DwmGetWindowAttribute(
                    hwnd, 14, ctypes.byref(cloaked), 4) and not cloaked.value and self._program(hwnd) == "shellexperiencehost.exe":
                found.append(hwnd)
            return True

        user32.EnumWindows(visit, 0)
        return found

    def _read_window(self, handle: int, page: list[Element], frame: list[Element], menus: list, limit: int = 500) -> None:
        from ctypes import wintypes

        U, client, cache, kinds = self._uia()
        root, *more = self._read_whole(handle, cache)
        edge = root.CachedBoundingRectangle
        if more:  # the page alone doesn't know how large its window is
            edge = wintypes.RECT(*self._box(handle))
        if root.CachedControlType == U.UIA_MenuControlTypeId:
            menus.append((handle, (edge.left, edge.top, edge.right, edge.bottom)))
        text_kinds = {"Text", "Image", "Custom", "Group"}
        stack = [(item, False, "", None) for item in (*reversed(more), root)]  # and the heading that it is in
        while stack and len(page) + len(frame) < limit:
            item, in_page, parent, heading = stack.pop()
            kind = kinds.get(item.CachedControlType, "")
            name = " ".join((item.CachedName or "").split())
            r = item.CachedBoundingRectangle
            # A control half out of the window can only be clicked on the half you can see.
            box = (max(r.left, edge.left), max(r.top, edge.top), min(r.right, edge.right), min(r.bottom, edge.bottom))
            seen = box[2] - box[0] > 2 and box[3] - box[1] > 2
            owner = handle
            if kind == "MenuItem":  # some apps list an open menu's items under the main window, not under the menu's own
                x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
                inside = next((m for m in menus if m[1][0] <= x < m[1][2] and m[1][1] <= y < m[1][3]), None)
                if inside:
                    owner, box, seen = inside[0], (r.left, r.top, r.right, r.bottom), r.right - r.left > 2 and r.bottom - r.top > 2
                elif item.CachedIsOffscreen:
                    seen = False
            wanted = kind and seen and item.CachedIsEnabled and kind != "Document"
            if kind and seen and name and not item.CachedIsEnabled:
                self._greyed.add(plain(name))
            if kind in text_kinds:  # only headings, and named custom widgets that aren't mere text
                kind = "Heading" if "heading" in (item.CachedLocalizedControlType or "").lower() else kind
                wanted = wanted and name and kind in ("Heading", "Custom")
            if wanted and heading and kind in ("Hyperlink", "Button") and self._is_its_link(heading, name):
                heading.kind, heading.box, heading.ref, heading = kind, box, item, None  # a title that can be clicked, such as a video's: the link is what counts
            elif wanted and (name or kind in ("Edit", "ComboBox", "Button")) and name != parent:
                (page if in_page else frame).append(made := Element(0, kind, name, box, item, owner))
                parent, heading = name or parent, made if kind == "Heading" else heading
            children = item.GetCachedChildren()
            if children:
                below = in_page or item.CachedControlType == U.UIA_DocumentControlTypeId
                stack += [(children.GetElement(i), below, parent, heading) for i in range(children.Length - 1, -1, -1)]

    @staticmethod
    def _is_its_link(heading: Element, name: str) -> bool:
        ours, its = plain(heading.name), plain(name)
        return heading.kind == "Heading" and (not its or its in ours or ours in its)

    def tree(self, window: int = 0) -> Node:
        """All that a window tells, the front one if you don't say which, with what is inside what."""
        window = self.tree_window = window or self.window().handle
        U, client, seen, kinds = self._uia()
        cache = seen.Clone()
        cache.TreeFilter = client.RawViewCondition  # also what is further up or down
        root = self._read_whole(window, cache)[0]

        def node(item) -> Node:
            r, name, kind = item.CachedBoundingRectangle, re.sub(r"\s+", " ", item.CachedName or ""), kinds.get(item.CachedControlType, "")
            made = Node(kind, name if kind == "Text" else name.strip(), (r.left, r.top, r.right, r.bottom),
                        (item.GetCachedPropertyValue(U.UIA_AriaRolePropertyId) or "").lower(), item, bool(item.CachedIsOffscreen))
            inside = item.GetCachedChildren()
            made.children = [node(inside.GetElement(i)) for i in range(inside.Length)] if inside else []
            return made

        made = node(root)
        if sum(1 for _ in made.walk()) < 40:
            self._wake_page(window)  # a page tells little until somebody has asked, so there is more next time
        return made

    def find(self, name: str, near: Element | None = None, to_type: bool = False) -> Element | None:
        """The control with this name in the latest reading: exact first, then the tightest partial match. to_type: of several, the only one that takes text."""
        want = " ".join(name.lower().split())
        words = [e for e in self.elements.values() if e.kind == "Words"]
        controls = [e for e in self.elements.values() if e.kind != "Words"]
        everything = [e for e in controls if e.kind != "Heading"] or controls
        if near:
            (x, y) = near.center
            same = [e for e in controls if (e.kind, e.name) == (near.kind, near.name)]
            if near.kind == "Words":  # a letter may be read differently once the pointer is on it
                same = [e for e in words if plain(e.name) == plain(near.name)] or [
                    e for e in words if e.box[0] <= x < e.box[2] and e.box[1] <= y < e.box[3]
                    and SequenceMatcher(None, plain(e.name), plain(near.name)).ratio() > 0.7]
            return min(same, key=lambda e: abs(e.center[0] - x) + abs(e.center[1] - y), default=None)
        exact = [e for e in everything if e.name.lower() == want] or [e for e in controls if e.name.lower() == want] or [e for e in words if plain(want) and plain(e.name) == plain(want)]
        if len(exact) > 1:  # a link around its own words, or a row around its button's name: one place, so it's the same
            small = min(exact, key=lambda e: (e.box[2] - e.box[0]) * (e.box[3] - e.box[1]))
            if all(e.box[0] <= small.box[0] and e.box[1] <= small.box[1] and e.box[2] >= small.box[2] and e.box[3] >= small.box[3] for e in exact):
                exact = [small]
        if len(exact) > 1 and self._noticed:  # "Close" means the app's, unless only the notification has one
            exact = [e for e in exact if e.window not in self._noticed] or exact
        if to_type:
            exact = fields if len(fields := [e for e in exact if e.kind in ("Edit", "ComboBox")]) == 1 else exact
        if len(exact) > 1 and len({e.box for e in exact}) > 1:
            raise ValueError(f"{len(exact)} controls are called {name!r}. Use the number: "
                             + ", ".join(f"{e.id} {e.kind}" for e in exact[:8]))
        partial = [e for e in everything if want and want in e.name.lower()]
        if not exact and not partial and len(plain(want)) > 3:
            alike = [e for e in words if seen_as(e.name) == seen_as(want)]
            return alike[0] if len(alike) == 1 else None
        return exact[0] if exact else min(partial, key=lambda e: len(e.name), default=None)

    def shows(self, name: str, words: bool = False) -> bool:
        """Is a control or a text with this name in the window in front, or is it in its title? words: also read them from the picture."""
        if plain(name) and plain(name) in plain(self.window().title):
            return True
        self.read_controls(words=words)
        want, there = plain(name), list(self.elements.values())
        whole = re.compile(rf"(?<!\w){re.escape(want)}(?!\w)")
        return bool(want) and (any(whole.search(plain(e.name)) for e in there) or words and bool(whole.search(plain(" ".join(e.name for e in there if e.kind == "Words")))))

    @staticmethod
    def nearly(name: str, there: list[Element]) -> Element | None:
        """The one control that is surely meant, though it is written a little differently: "the Search button", "Sign-in" for "Sign in", "Setting" for "Settings".

        Not by how alike they look: "Turn on sound" and "Turn off sound" do, and so do two people's names."""
        bare = lambda text: "".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in plain(text).split() if w not in KINDS)
        want = bare(name)
        fits = [e for e in there if want and bare(e.name) == want]
        return fits[0] if len({e.box for e in fits}) == 1 else None

    def locate_nearly(self, name: str) -> tuple[Element, tuple[int, int]] | None:
        """When there is no such control, also after waiting for it."""
        found = self.nearly(name, [e for e in self.elements.values() if e.kind not in ("Words", "Heading")])
        return (found, self._clickable_point(found)) if found else None

    def locate(self, element: Element | None = None, name: str = "", to_type: bool = False) -> tuple[Element, tuple[int, int]]:
        """Read the window again right before clicking, so a page that moved can't cause a wrong click."""
        if element and time.monotonic() - self._read_at < 0.15 and self.elements.get(element.id) is element:
            return element, self._clickable_point(element)
        for attempt in range(3):
            # The last look includes the words on the screen, for a button that the app doesn't tell Windows about.
            self.read_controls(words=element.kind == "Words" if element else attempt == 2)
            found = self.find(name, element, to_type)
            if found:
                return found, self._clickable_point(found)
            if attempt == 0 and self._scroll_to(element.name if element else name):
                time.sleep(0.25)
            else:
                time.sleep(0.2)
        wanted = element.name if element else name
        if plain(wanted) in self._greyed:
            raise LookupError(f"{wanted!r} is greyed out, so it can't be clicked now. Something else has to be done first")
        raise LookupError(f"there is no {wanted!r} here now. Look at the screen again")

    def _clickable_point(self, element: Element) -> tuple[int, int]:
        """The middle, unless the app knows better, as for a link that wraps over two lines."""
        left, top, right, bottom = element.box
        try:
            if element.kind == "Hyperlink":  # browsers call the middle clickable even where a wrapped link has a gap
                U = self._uia()[0]
                flat = element.ref.GetCurrentPattern(U.UIA_TextChildPatternId).QueryInterface(
                    U.IUIAutomationTextChildPattern).TextRange.GetBoundingRectangles()
                lines = [flat[i:i + 4] for i in range(0, len(flat), 4)]  # left, top, width, height
                if len(lines) > 1:
                    x, y, width, height = max(lines, key=lambda line: line[2] * line[3])
                    x, y = int(x + width / 2), int(y + height / 2)
                    if left <= x < right and top <= y < bottom:
                        return x, y
        except Exception:
            pass
        try:
            point, known = element.ref.GetClickablePoint()
            if known and left <= point.x < right and top <= point.y < bottom:
                return point.x, point.y
        except Exception:
            pass
        return element.center

    def _covered(self, element: Element, x: int, y: int) -> bool:
        """Is another window, such as a message that popped up, on top of this control?"""
        if not WINDOWS or not element.window or self.at_work or element.window == self.behind:
            return False
        there = self._window_at(x, y)
        if there == ctypes.windll.user32.GetAncestor(element.window, 2):
            return False
        title = next((t for h, t in self.windows() if h == there), "")
        self.cover = f"“{title}”" if title else f"a window of {self._program(there) or 'Windows'} ({self._class(there)})"
        return True

    def _scroll_to(self, name: str) -> bool:
        """Bring a control further down the page into view."""
        if not (WINDOWS and name):
            return False
        try:
            U, client, *_ = self._uia()
            root = client.ElementFromHandle(self._class(self.elements_window) in self._in_parts and self._page_inside(self.elements_window) or self.elements_window)
            found = root.FindFirst(U.TreeScope_Descendants, client.CreatePropertyConditionEx(
                U.UIA_NamePropertyId, name, U.PropertyConditionFlags_IgnoreCase))
            if not found:
                return False
            pattern = found.GetCurrentPattern(U.UIA_ScrollItemPatternId)
            if pattern:
                pattern.QueryInterface(U.IUIAutomationScrollItemPattern).ScrollIntoView()
                return True
            # Older lists can't bring a row into view, so scroll the list to that row's place in it.
            row, walker = found, client.RawViewWalker
            while parent := walker.GetParentElement(row):
                pattern = parent.GetCurrentPattern(U.UIA_ScrollPatternId)
                if pattern:
                    rows = parent.FindAll(U.TreeScope_Children, client.CreatePropertyCondition(
                        U.UIA_ControlTypePropertyId, row.CurrentControlType))
                    place = next(i for i in range(rows.Length) if client.CompareElements(rows.GetElement(i), row))
                    pattern.QueryInterface(U.IUIAutomationScrollPattern).SetScrollPercent(
                        -1, 100 * place / max(rows.Length - 1, 1))
                    return True
                row = parent
            return False
        except Exception:
            return False

    def closes_window(self, x: int, y: int) -> bool:
        """Is that the X in the corner of the window in front? A tab has one too, further to the left."""
        if not WINDOWS:
            return False
        window = self.window().handle
        (_, top, right, _), scale = self._box(window), ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(window)) / 96
        return right - 60 * scale <= x and y <= top + 45 * scale

    def name_at(self, x: int, y: int) -> str:
        """What is written there, or else what the app calls it."""
        self.read_controls()
        words = (e for e in self.elements.values() if e.kind == "Words")
        if on_it := next((e for e in words if e.box[0] <= x < e.box[2] and e.box[1] <= y < e.box[3]), None):
            return on_it.name
        if not WINDOWS or self.secret_at(x, y):
            return ""
        if self.at_work:
            on_it = [e for e in self.elements.values() if e.box[0] <= x < e.box[2] and e.box[1] <= y < e.box[3]]
            return min(on_it, key=lambda e: (e.box[2] - e.box[0]) * (e.box[3] - e.box[1])).name if on_it else ""
        try:
            from ctypes.wintypes import POINT

            _, client, *_ = self._uia()
            return (client.ElementFromPoint(POINT(x, y)).CurrentName or "").strip()
        except Exception:
            return ""

    def _with_cursor(self):
        """What has the keyboard, in the window in front or in that of a job behind it."""
        U, client, *_ = self._uia()
        if not self.at_work:
            return client.GetFocusedElement()
        return client.ElementFromHandle(self.at_work).FindFirst(U.TreeScope_Subtree, client.CreatePropertyCondition(U.UIA_HasKeyboardFocusPropertyId, True))

    def focused(self) -> dict:
        """The field that has the keyboard: its name, whether it is a text field, and its text if it can be read."""
        if not WINDOWS:
            return {}
        if self.secret_at():
            return {"password": True}
        try:
            U, client, *_ = self._uia()
            item = self._with_cursor()
            field = {"name": item.CurrentName or "", "password": bool(item.CurrentIsPassword),
                     "text_field": item.CurrentControlType in (U.UIA_EditControlTypeId, U.UIA_DocumentControlTypeId),
                     "whole_page": item.CurrentControlType == U.UIA_DocumentControlTypeId,  # or a document, as in Word
                     "box": item.CurrentControlType in (U.UIA_EditControlTypeId, U.UIA_ComboBoxControlTypeId, U.UIA_SpinnerControlTypeId),  # also a list to choose from
                     "value": None}
            if not field["password"]:
                pattern = item.GetCurrentPattern(U.UIA_ValuePatternId)
                if pattern:
                    field["value"] = pattern.QueryInterface(U.IUIAutomationValuePattern).CurrentValue
            return field
        except Exception:
            return {}

    def all_boxes(self) -> list[Element]:
        """Every box of the form in front, also those that you would have to scroll to. Only their names and kinds."""
        if not WINDOWS:
            return []
        try:
            U, client, *_ = self._uia()
            root = client.ElementFromHandle(self._class(self.elements_window) in self._in_parts and self._page_inside(self.elements_window) or self.elements_window)
            out = []
            for kind in ("Edit", "ComboBox", "Spinner", "CheckBox", "RadioButton"):
                found = root.FindAll(U.TreeScope_Descendants, client.CreatePropertyCondition(U.UIA_ControlTypePropertyId, getattr(U, f"UIA_{kind}ControlTypeId")))
                out += [Element(0, kind, found.GetElement(i).CurrentName or "", (0, 0, 0, 0)) for i in range(min(found.Length, 200))]
            return out
        except Exception as error:
            print("boxes:", error)
            return []

    def value_of(self, element: Element) -> str | None:
        """What is written in a box. None if it doesn't tell, or if it is a password."""
        try:
            U = self._uia()[0]
            if element.ref.CurrentIsPassword:
                return None
            pattern = element.ref.GetCurrentPattern(U.UIA_ValuePatternId)
            return pattern.QueryInterface(U.IUIAutomationValuePattern).CurrentValue or "" if pattern else None
        except Exception:
            return None

    def ticked(self, element: Element) -> bool | None:
        """Is this box ticked, or this one of several chosen? None if it doesn't tell."""
        try:
            U = self._uia()[0]
            if element.kind == "RadioButton":
                pattern = element.ref.GetCurrentPattern(U.UIA_SelectionItemPatternId)
                return bool(pattern.QueryInterface(U.IUIAutomationSelectionItemPattern).CurrentIsSelected) if pattern else None
            pattern = element.ref.GetCurrentPattern(U.UIA_TogglePatternId)
            return pattern.QueryInterface(U.IUIAutomationTogglePattern).CurrentToggleState == 1 if pattern else None
        except Exception:
            return None

    def before_cursor(self, most: int = 300) -> str | None:
        """The text just before the cursor. None if the app doesn't tell, or if it is a password."""
        if not WINDOWS or self.secret_at():
            return None
        try:
            U, client, *_ = self._uia()
            item = self._with_cursor()
            pattern = None if item.CurrentIsPassword else item.GetCurrentPattern(U.UIA_TextPatternId)
            if not pattern:
                return None
            pattern = pattern.QueryInterface(U.IUIAutomationTextPattern)
            chosen, start, end = pattern.GetSelection(), U.TextPatternRangeEndpoint_Start, U.TextPatternRangeEndpoint_End
            if not chosen.Length:
                return None
            text, everything = chosen.GetElement(0).Clone(), pattern.DocumentRange
            text.MoveEndpointByRange(end, text, start)
            text.MoveEndpointByUnit(start, U.TextUnit_Character, -most)
            if text.CompareEndpoints(start, everything, start) < 0:  # it went on into the page around the field
                text.MoveEndpointByRange(start, everything, start)
            # All of it: a new line is one letter when moving, but two here, so with a limit the end would be missing.
            return text.GetText(-1).replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ").replace("\ufffc", "")
        except Exception:
            return None

    def address(self) -> str:
        """The web address in the browser in front, or nothing."""
        if not WINDOWS or self.window().process not in BROWSERS:
            return ""
        try:
            U, client, *_ = self._uia()
            bar = client.ElementFromHandle(self.window().handle).FindFirst(U.TreeScope_Descendants, client.CreateOrCondition(
                client.CreatePropertyCondition(U.UIA_ClassNamePropertyId, "OmniboxViewViews"),  # Chrome and its relatives
                client.CreatePropertyCondition(U.UIA_AutomationIdPropertyId, "urlbar-input")))  # Firefox
            return bar.GetCurrentPattern(U.UIA_ValuePatternId).QueryInterface(U.IUIAutomationValuePattern).CurrentValue or ""
        except Exception:
            return ""

    def thing_at(self, x: int, y: int) -> dict:
        """What you clicked: its name, its kind and the window it is in. Nothing for the assistant's own window."""
        if not WINDOWS or not (handle := self._window_at(x, y)):
            return {}
        title = ctypes.create_unicode_buffer(300)
        ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(handle), title, 300)
        found = {"window": title.value, "app": self._program(handle), "kind": "", "name": ""}
        if title.value == self.own_title and found["app"] in ("chrome.exe", "msedge.exe"):
            return {}
        if self._secret(handle, title.value):
            return found | {"window": "a password manager", "password": True}
        try:
            from ctypes.wintypes import POINT

            _, client, _, kinds = self._uia()
            item = client.ElementFromPoint(POINT(x, y))
            for _ in range(5):  # the words or the picture on a button, then the button itself
                kind, name = kinds.get(item.CurrentControlType, ""), " ".join((item.CurrentName or "").split())
                if item.CurrentIsPassword:
                    return found | {"kind": "Edit", "name": name, "password": True}
                if name and not found["name"]:
                    found |= {"kind": kind, "name": name}
                if name and kind not in ("Text", "Image", "Group", "Custom", ""):
                    return found | {"kind": kind, "name": name}
                if not (item := client.RawViewWalker.GetParentElement(item)):
                    break
        except Exception:
            pass
        return found

    def you_did(self, place: tuple[int, int] | None = None, leaving: bool = False) -> None:
        """You pressed a key, or clicked at this place. leaving: the key was one that goes to another window."""
        self.touched = time.monotonic()
        if WINDOWS:
            self.touched_in = ctypes.windll.user32.GetForegroundWindow() or 0
            there = self._window_at(*place) if place else 0
            if leaving or there not in (0, self.touched_in) and not self._own(there):
                self.moved_on, self.moved_to = self.touched, there

    def _own(self, window: int) -> bool:
        """Jellivo's window, the creature or its bubble. A click there, such as on Allow, doesn't mean that you work somewhere else now."""
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(pid))
        return pid.value == os.getpid() or self._title(window) == self.own_title

    @property
    def in_your_way(self) -> bool:
        """Is it using your mouse, or typing into a window that needs your keyboard for that?"""
        now = time.monotonic()
        return now - self.last_pointer < 1.5 or now - self.last_action < 1.5 and not self.works_behind(self.in_front().handle)

    @staticmethod
    def minimised(handle: int) -> bool:
        return bool(ctypes.windll.user32.IsIconic(ctypes.c_void_p(handle)))

    def frozen(self, handle: int = 0) -> bool:
        """Doesn't the window in front answer any more? Windows says so after five seconds. Asking such an app for its controls would take for ever."""
        handle = handle or self.window().handle
        return bool(WINDOWS and handle and ctypes.windll.user32.IsHungAppWindow(ctypes.c_void_p(handle)))

    def still_open(self, handle: int) -> bool:
        return bool(WINDOWS and ctypes.windll.user32.IsWindow(ctypes.c_void_p(handle)))

    def close_window(self, handle: int) -> bool:
        """Ask a window to close, as its own X does. False if it stays, mostly because it wants to know whether to save."""
        ctypes.windll.user32.PostMessageW(ctypes.c_void_p(handle), 0x0010, None, None)  # WM_CLOSE
        for _ in range(30):
            if not self.still_open(handle) or not ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(handle)):
                return True
            time.sleep(0.05)
        return False

    def look_into(self, handle: int, most: int = 3000) -> tuple[str, list[tuple[float, float]]]:
        """Everything written in a window, also when it isn't in front, and how far its progress bars are: now and at the end."""
        title = ctypes.create_unicode_buffer(300)
        ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(handle), title, 300)
        if self._secret(handle, title.value):
            return "", []
        U, client, cache, _ = self._uia()
        written, bars, stack = [title.value], [], self._read_whole(handle, cache)
        while stack and len(written) < most:
            item = stack.pop()
            if item.CachedName:
                written.append(item.CachedName)
            if item.CachedControlType == U.UIA_ProgressBarControlTypeId:
                now, end = (item.GetCurrentPropertyValue(p) for p in (U.UIA_RangeValueValuePropertyId, U.UIA_RangeValueMaximumPropertyId))
                bars.append((float(now or 0), float(end or 0)))
            if children := item.GetCachedChildren():
                stack += [children.GetElement(i) for i in range(children.Length - 1, -1, -1)]
        return "\n".join(written), bars

    def pictures(self, window: int) -> list[Element]:
        """The pictures that a window shows, the largest first. Of one that is partly scrolled away you get the part in view."""
        U, client, seen, _ = self._uia()
        cache = seen.Clone()
        cache.TreeScope = U.TreeScope_Element
        kind = lambda number: client.CreatePropertyCondition(U.UIA_ControlTypePropertyId, number)
        root = client.ElementFromHandle(self._class(window) in self._in_parts and self._page_inside(window) or window)

        def look() -> list[Element]:
            page = root.FindFirstBuildCache(U.TreeScope_Descendants, kind(U.UIA_DocumentControlTypeId), cache) if self._is_browser(window) else None
            edge, found, shown = self._box(window), [], root.FindAllBuildCache(U.TreeScope_Descendants, kind(U.UIA_ImageControlTypeId), cache)
            if page:
                r = page.CachedBoundingRectangle
                edge = max(edge[0], r.left), max(edge[1], r.top), min(edge[2], r.right), min(edge[3], r.bottom)
            for item in (shown.GetElement(i) for i in range(shown.Length)):
                r = item.CachedBoundingRectangle
                box = max(r.left, edge[0]), max(r.top, edge[1]), min(r.right, edge[2]), min(r.bottom, edge[3])
                if box[2] - box[0] >= PICTURE[0] and box[3] - box[1] >= PICTURE[1]:
                    found.append(Element(0, "Image", " ".join((item.CachedName or "").split()), box, item, window))
            return sorted(found, key=lambda e: (e.box[0] - e.box[2]) * (e.box[3] - e.box[1]))
        if not (found := look()) and self._is_browser(window):  # a page tells little until somebody has asked
            self._wake_page(window)
            found = look()
        return found

    def windows(self) -> list[tuple[int, str]]:
        """Open windows, front to back."""
        if not WINDOWS:
            return []
        from ctypes import wintypes

        user32, dwm, found = ctypes.windll.user32, ctypes.windll.dwmapi, []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            title, cloaked = ctypes.create_unicode_buffer(300), wintypes.DWORD()
            user32.GetWindowTextW(hwnd, title, 300)
            dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)  # hidden store apps claim to be visible
            if title.value and user32.IsWindowVisible(hwnd) and not cloaked.value and title.value != "Program Manager":
                found.append((hwnd, title.value))
            return True

        user32.EnumWindows(visit, 0)
        return found

    def chat_window(self) -> int:
        """WhatsApp: the app, or its page if that is the tab in front of a browser window. 0 if it isn't open."""
        there = [(h, t, self._program(h)) for h, t in self.windows() if t != self.own_title]
        return next((h for h, t, p in there if p.startswith("whatsapp") or p == "applicationframehost.exe" and t == "WhatsApp"), 0) or next((h for h, t, p in there if p in BROWSERS and re.match(r"(?:\(\d+\) )?WhatsApp\b", t)), 0)

    def switch_to(self, title: str) -> str:
        """Bring an open window to the front."""
        hit = self.open_window(title)
        self._to_front(*hit)
        return hit[1]

    def open_window(self, title: str) -> tuple[int, str]:
        fits = lambda there: next(((h, t) for h, t in there if title.lower() in t.lower()), None) or next(((h, t) for h, t in there if plain(title) and plain(title) in plain(t)), None)
        hit = fits(self.windows())
        if not hit:
            from .desks import elsewhere

            hit = fits(elsewhere(self))  # Windows goes to its desktop by itself
        if not hit:
            raise LookupError(f"no open window called {title!r}. Open: " + "; ".join(t for _, t in self.windows()[:12]))
        return hit

    def to_minimize(self, title: str = "") -> tuple[int, str]:
        """The window meant by "minimise WhatsApp", or by "minimise this": the one in front that isn't the assistant's own."""
        small = lambda handle: ctypes.windll.user32.IsIconic(ctypes.c_void_p(handle))
        there, front = [(h, t) for h, t in self.windows() if not small(h)], self.window().handle
        fits = [w for w in there if title.lower() in w[1].lower()] if title else [w for w in there if w[1] != self.own_title]
        if not fits:
            raise LookupError((f"no window called {title!r} is showing. Showing: " + "; ".join(t for _, t in there[:12])) if title else "no window is showing")
        return next((w for w in fits if w[0] == front), fits[0])

    def minimize(self, handle: int, title: str) -> None:
        user32 = ctypes.windll.user32
        user32.ShowWindowAsync(ctypes.c_void_p(handle), 6)
        for _ in range(20):
            if user32.IsIconic(ctypes.c_void_p(handle)):
                return
            time.sleep(0.05)
        raise RuntimeError(f"{title!r} doesn't let itself be minimised")

    def fills_screen(self, handle: int = 0) -> bool:
        """Does the window in front cover the taskbar too, as a film does? A maximised one doesn't count."""
        user32, box = ctypes.windll.user32, (ctypes.c_int32 * 4)()
        window = ctypes.c_void_p(handle or self.window().handle)
        user32.GetWindowRect(window, box)
        framed = user32.GetWindowLongW(window, -16) & 0xC00000 == 0xC00000
        return bool(window.value) and self._class(window.value) not in ("Progman", "WorkerW") and not (framed and user32.IsZoomed(window)) and (
            box[0] <= 0 and box[1] <= 0 and box[2] >= user32.GetSystemMetrics(0) and box[3] >= user32.GetSystemMetrics(1))

    def film_at(self) -> tuple[int, int]:
        """The middle of what moves in the window in front. If nothing does, the middle of the window."""
        (left, top, right, bottom), b = self._box(self.window().handle), self.bounds
        left, top, right, bottom = max(left, b["left"]), max(top, b["top"]), min(right, b["left"] + b["width"]), min(bottom, b["top"] + b["height"])
        before = self.outline(self.grab())
        time.sleep(0.12)
        moved = ImageChops.difference(before, self.outline(self.grab())).convert("L").point(lambda v: 255 * (v > 6)).crop([v // 6 for v in (left - b["left"], top - b["top"], right - b["left"], bottom - b["top"])])
        x1, y1, x2, y2 = (6 * v for v in moved.getbbox() or (0, 0, 0, 0))
        if (x2 - x1) * (y2 - y1) < FILM * b["width"] * b["height"]:
            return (left + right) // 2, (top + bottom) // 2
        return left + (x1 + x2) // 2, top + (y1 + y2) // 2

    def step_aside(self) -> None:
        """Talking to the assistant can put its own window in front. What you mean is the one behind it."""
        if self.at_work:  # the job is somewhere else, so you can look at Jellivo's window meanwhile
            return
        front = self.in_front()
        if front.title != self.own_title or front.process not in ("chrome.exe", "msedge.exe"):
            return
        for handle, title in self.windows():
            if title != self.own_title and not ctypes.windll.user32.IsIconic(ctypes.c_void_p(handle)):
                return self._to_front(handle, title)

    def _to_front(self, number: int, title: str) -> None:
        user32, handle = ctypes.windll.user32, ctypes.c_void_p(number)
        if user32.IsIconic(handle):
            user32.ShowWindow(handle, 9)
        # Windows only lets the program that received the last key press change the front window.
        self.keyboard.tap(self._kb.Key.f24)
        user32.SetForegroundWindow(handle)
        for _ in range(20):
            if self.in_front().handle == number:
                return
            time.sleep(0.05)
        raise RuntimeError(f"Windows kept {title!r} in the background. Click it on the taskbar")

    # ---- hands ------------------------------------------------------------
    def move(self, x: int, y: int, seconds: float | None = None) -> None:
        """Glide, so a person watching can follow what is about to be clicked. Without seconds, a longer way takes longer."""
        from .overlay import eased, travel

        x0, y0 = self.mouse.position
        seconds = travel(x0, y0, x, y) if seconds is None else seconds
        began, t = time.monotonic(), 0.0 if seconds else 1.0
        while True:
            self.last_action = self.last_pointer = time.monotonic()
            self.mouse.position = (round(x0 + (x - x0) * eased(t)), round(y0 + (y - y0) * eased(t)))
            if t >= 1:
                return
            time.sleep(0.008)
            t = min(1.0, (time.monotonic() - began) / seconds)  # by the clock, so it takes no longer when the laptop is busy

    @property
    def overlay(self):
        if not self._overlay:
            from .overlay import Overlay

            self._overlay = Overlay()
        return self._overlay

    def show_click(self, target: Element, x: int, y: int, what: str = "working") -> None:
        """So that you see what Jellivo does without your mouse. Nobody waits for it."""
        if self.at_work or target.window and target.window == self.behind and self._window_at(x, y) != target.window:
            return  # it happens behind what you see
        if self.creature and self.creature.on:
            self.creature.act(what, target.box)
        else:
            self.overlay.point(x, y, target.name, self.enlarged)

    @property
    def enlarged(self) -> float:
        """How much Windows enlarges everything, 1.25 for example."""
        return ctypes.windll.user32.GetDpiForSystem() / 96 if WINDOWS else 1.0

    def show_numbers(self, elements: list[Element]) -> None:
        b = self.bounds
        self.overlay.number(b["left"], b["top"], (b["width"], b["height"]), [
            (number, (e.box[0] - b["left"], e.box[1] - b["top"], e.box[2] - b["left"], e.box[3] - b["top"]))
            for number, e in enumerate(elements, 1)], self.enlarged)

    def press_control(self, target: Element, x: int, y: int) -> bool:
        """Press a control through Windows itself, so that your mouse stays where it is. False if this one needs the mouse."""
        if not self.own_pointer or not target.ref:
            return False
        if self._covered(target, x, y) and not self._only_beside(target, x, y):
            raise RuntimeError(f"{self.cover} covers {target.name!r}, so it was not clicked. Look at the screen again")
        if target.kind == "Edit":
            return self.enter_field(target, x, y)
        U, *_ = self._uia()
        if (made_with := target.ref.CurrentFrameworkId) in ("Win32", "WinForm"):
            # Older kinds of apps. A button that opens a window would stay "pressed" there until that window is closed, and
            # Windows can't read the app in the meantime. So leave a message for the button, which works like a click.
            button = target.ref.CurrentNativeWindowHandle
            if not button or "button" not in target.ref.CurrentClassName.lower() or not ctypes.windll.user32.PostMessageW(
                    ctypes.c_void_p(button), 0x00F5, None, None):  # BM_CLICK
                return False
            self.show_click(target, x, y)
            self.pressed += 1
            return True
        if made_with not in SAFE_TO_PRESS:
            return False
        press = None
        for way, kind, action in ((U.UIA_InvokePatternId, U.IUIAutomationInvokePattern, "Invoke"),
                                  (U.UIA_TogglePatternId, U.IUIAutomationTogglePattern, "Toggle"),
                                  (U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern, "Select"),
                                  (U.UIA_ExpandCollapsePatternId, U.IUIAutomationExpandCollapsePattern, "")):
            if pattern := target.ref.GetCurrentPattern(way):
                pattern = pattern.QueryInterface(kind)
                press = getattr(pattern, action or ("Collapse" if pattern.CurrentExpandCollapseState == U.ExpandCollapseState_Expanded else "Expand"))
                break
        if not press:
            return False
        self.show_click(target, x, y)
        trouble = []

        def go():
            try:
                press()
            except Exception as error:
                trouble.append(error)
        # An app can answer late, for example when a page is busy. That is no reason to wait.
        worker = threading.Thread(target=go, daemon=True)
        worker.start()
        worker.join(1.5)
        if trouble:
            print("press:", trouble[0])
            if made_with == "Chrome" and getattr(trouble[0], "hresult", 0) == NOT_DONE:
                return False
            raise TimeoutError()  # it may have worked all the same
        self.pressed += 1
        return True

    def _only_beside(self, target: Element, x: int, y: int) -> bool:
        """Is what covers it only something of another program, such as the bar of the Snipping Tool? A window of the app itself, which wants an answer first, is not."""
        pid = lambda window: self._owner(window)
        there = self._window_at(x, y)
        return bool(there) and pid(there) != pid(target.window) and bool(ctypes.windll.user32.IsWindowEnabled(ctypes.c_void_p(target.window)))

    @staticmethod
    def _owner(window: int) -> int:
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(pid))
        return pid.value

    def has_cursor(self, element: Element) -> bool:
        """Is the keyboard's cursor in this field? A click on it changes so little on the screen that it can look like nothing."""
        try:
            return bool(element.ref and element.ref.CurrentHasKeyboardFocus)
        except Exception:
            return False

    def enter_field(self, target: Element, x: int, y: int) -> bool:
        """Put the cursor in a field without the mouse. False if it didn't go there."""
        if not self.own_pointer or not target.ref or self.at_work or self._covered(target, x, y) or self._page_apart(target.window):
            return False
        try:
            target.ref.SetFocus()
            for _ in range(10):
                if target.ref.CurrentHasKeyboardFocus:
                    self.show_click(target, x, y, "typing")
                    self.pressed += 1
                    return True
                time.sleep(0.02)
        except Exception as error:
            print("focus:", error)
        return False

    def click(self, x: int, y: int, button: str = "left", count: int = 1, glide: bool = True,
              target: Element | None = None, mouse: bool = False) -> None:
        if self.at_work:
            if target and target.ref:
                x, y = self._aim_behind(target, x, y)
            return self.click_behind(target and target.window or next((w for w in self._menus(self.at_work) if self._inside(w, x, y)), self.at_work), x, y, button, count)
        if target and button == "left" and count == 1 and not mouse and self.press_control(target, x, y):
            return
        self._make_way()
        if self.creature:
            self.creature.act("working", target.box if target else (x - 14, y - 14, x + 14, y + 14))
        self.move(x, y, None if glide else 0)
        time.sleep(0.03)  # let the app notice the pointer first: hover menus and buttons need it
        if target:  # apps report moved controls late, so aim again now that the pointer is there
            for _ in range(5):
                target, point = self.locate(target)
                if point == (x, y):
                    break
                x, y = point
                self.move(x, y, 0)
                time.sleep(0.03)
            else:
                raise RuntimeError(f"{target.name!r} keeps moving, so it was not clicked")
            if self._covered(target, x, y):
                raise RuntimeError(f"{self.cover} covers {target.name!r}, so it was not clicked. Look at the screen again")
        which = getattr(self._ms.Button, button if button in ("left", "right", "middle") else "left")
        self._make_way()
        for i in range(count):
            if i:
                time.sleep(0.06)
            self.mouse.press(which)
            time.sleep(0.02)
            self.mouse.release(which)
        self.last_action = self.last_pointer = time.monotonic()

    def _make_way(self) -> None:
        """You can click the creature. Jellivo's own clicks go through it, to what is under it."""
        if self.creature:
            self.creature.stand_aside()

    def over_front(self) -> None:
        """The wheel turns whatever is under the pointer, so the pointer has to be over the window in front."""
        self._over = None
        if self.at_work:
            return
        self._make_way()
        front = self.window().handle
        if not WINDOWS or not front or self._window_at(*self.mouse.position) in (front, *self._popups(front)):
            return
        (left, top, right, bottom), b = self._box(front), self.bounds
        x = (max(left, b["left"]) + min(right, b["left"] + b["width"])) // 2
        y = (max(top, b["top"]) + min(bottom, b["top"] + b["height"])) // 2
        self.move(x, y, 0.1)

    def over(self, x: int, y: int) -> None:
        self._over = x, y
        if not self.at_work:
            self.move(x, y)

    def drag(self, start: tuple[int, int], end: tuple[int, int]) -> None:
        if self.at_work:
            raise RuntimeError(IN_FRONT_ONLY)
        self._make_way()
        self.move(*start, 0.05)
        self.mouse.press(self._ms.Button.left)
        try:
            self.move(*end, 0.25)
        finally:
            self.mouse.release(self._ms.Button.left)

    def scroll(self, dx: int, dy: int) -> None:
        if self.at_work:
            return self.scroll_behind(self.at_work, dx, dy, *(self._over or ()))
        self._make_way()
        fine = WINDOWS and self._over is None and self.in_front().process in BROWSERS  # others can lose turns that are smaller than a whole notch
        pieces, whole = 8 if fine else 1, max(abs(dx), abs(dy))
        began, done, seconds = time.monotonic(), 0, min(0.45, 0.15 + 0.03 * whole)
        while done < whole * pieces:  # it glides there, so that you can follow it with your eyes
            far = max(done + 1, round(whole * pieces * turned((time.monotonic() - began) / seconds)))
            turn = (far - done) / pieces
            self.last_action = self.last_pointer = time.monotonic()
            self.mouse.scroll(*(0 if not d else int(math.copysign(turn, d)) if turn.is_integer() else math.copysign(turn + 0.001, d) for d in (dx, dy)))
            if (done := far) < whole * pieces:
                time.sleep(0.012)

    def type(self, text: str, still_ok=lambda: True) -> None:
        if self.at_work:
            return self.type_behind(self.at_work, text, still_ok)
        if self.creature:
            self.creature.act("typing")
        began, there = time.monotonic(), self.in_front()
        for i in range(0, len(text), 16):
            if not still_ok():
                raise InterruptedError("stopped")
            if self.moved_on > began and self.in_front().handle != there.handle:  # these letters are not for the window that you went to
                if not self.works_behind(there.handle):
                    raise LookupError(f"they went to another window while you were typing into “{there.title}”. Only the first {i} letters are there")
                self.uncover(there.handle)
                return self.type_behind(there.handle, text[i:], still_ok)
            self.last_action = time.monotonic()
            if WINDOWS:
                self._send_text(text[i:i + 16])
            else:
                self._practice_type(text[i:i + 16])
            time.sleep(0.015)  # let slow apps keep up

    def _practice_type(self, text: str) -> None:
        """Real key presses for the Linux test machine (plain characters only)."""
        from Xlib import X, XK, display
        from Xlib.ext import xtest

        screen = self._local.x = getattr(self._local, "x", None) or display.Display()
        shift = screen.keysym_to_keycode(XK.XK_Shift_L)
        for char in text:
            code, shifted = min(screen.keysym_to_keycodes({"\n": XK.XK_Return, "\b": XK.XK_BackSpace}.get(char) or ord(char)), key=lambda k: k[1])
            for event, key in [(X.KeyPress, shift)] * shifted + [(X.KeyPress, code), (X.KeyRelease, code)] + [
                    (X.KeyRelease, shift)] * shifted:
                xtest.fake_input(screen, event, key)
        screen.sync()

    @staticmethod
    def _send_text(text: str) -> None:
        """Type exact characters, in any language and with any keyboard layout, emoji included."""
        from ctypes import wintypes

        class Key(ctypes.Structure):
            _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

        class Union(ctypes.Union):
            _fields_ = [("key", Key), ("size_of_mouse_input", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]

        class Input(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", Union)]

        unicode, up = 0x4, 0x2
        events = []
        for char in text.replace("\r\n", "\n"):
            if char in "\n\t\b":
                pairs = [({"\n": 0x0D, "\t": 0x09, "\b": 0x08}[char], 0, 0)]
            else:
                raw = char.encode("utf-16-le")
                pairs = [(0, int.from_bytes(raw[i:i + 2], "little"), unicode) for i in range(0, len(raw), 2)]
            for flag in (0, up):
                events += [Input(1, Union(key=Key(vk, scan, flags | flag, 0, 0))) for vk, scan, flags in pairs]
        batch = (Input * len(events))(*events)
        sent = ctypes.windll.user32.SendInput(len(events), batch, ctypes.sizeof(Input))
        if sent != len(events):
            raise PermissionError("Windows blocked the typing. The app in front may be running as administrator")

    def parse_keys(self, combo: str) -> list:
        keys = []
        for part in combo.lower().replace(" ", "").split("+"):
            part = KEY_NAMES.get(part, part)
            if len(part) == 1:
                keys.append(self._kb.KeyCode.from_char(part))
            elif part in self._kb.Key.__members__:
                keys.append(self._kb.Key[part])
            else:
                raise ValueError(f"unknown key: {part!r}")
        return keys

    def press(self, combo: str) -> None:
        keys = self.parse_keys(combo)
        if self.at_work and not any("media" in (getattr(k, "name", None) or "") for k in keys):
            return self.keys_behind(self.at_work, combo)
        self.last_action = self.last_keys = time.monotonic()
        held = []
        try:
            for key in keys:
                self.keyboard.press(key)
                held.append(key)
        finally:
            for key in reversed(held):
                self.keyboard.release(key)

    # ---- apps -------------------------------------------------------------
    def apps(self, afresh: bool = False) -> list[tuple[str, str]]:
        """What the Start menu lists: names, and what Windows calls them. Asking takes a second or two, so it is kept."""
        if WINDOWS and (afresh or not self._apps):
            listing = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }"],
                capture_output=True, text=True, encoding="utf-8", timeout=15, creationflags=subprocess.CREATE_NO_WINDOW,
            ).stdout
            self._apps = [tuple(line.rsplit("|", 1)) for line in listing.splitlines() if "|" in line]
        return self._apps

    def open_app(self, name: str) -> str:
        """Open an installed app by its Start menu name."""
        if not WINDOWS:
            raise RuntimeError("opening apps needs Windows")
        want = name.lower().strip()
        rank = lambda app: (app[0].lower() != want, not app[0].lower().startswith(want), len(app[0]))
        for afresh in (False, True):  # it may have been installed a moment ago
            if hits := sorted((a for a in self.apps(afresh) if want in a[0].lower()), key=rank):
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{hits[0][1]}"])
                return hits[0][0]
        raise LookupError(f"no installed app called {name!r}")

    @staticmethod
    def known_file(path: str) -> Path:
        """A folder or a document that may be opened. A program could do anything, and another computer's name would send yours to it."""
        where = Path(os.path.expandvars(path.strip().strip('"“”'))).expanduser()
        if str(where).startswith(("\\\\", "//")):
            raise PermissionError("that is on another computer. Open File Explorer and go there")
        if not where.is_absolute():
            raise ValueError("give the full path")
        if not where.exists():
            above = next((p for p in where.parents if p.exists()), None)
            near = [p.name for p in sorted(above.iterdir())[:40] if not p.name.startswith(("$", "."))] if above else []
            raise LookupError(f"{where} doesn't exist." + (f" In {above} there is: {', '.join(near)}" if near else ""))
        if where.is_file() and where.suffix.lower() not in DOCUMENTS:
            raise PermissionError(f"{where.name} isn't a document that can be opened this way")
        return where

    @staticmethod
    def open_file(where: Path) -> None:
        if WINDOWS:
            os.startfile(where)

    def open_url(self, url: str, apart: bool = False, browser: str = "") -> None:
        """apart: in a new window. browser: the program that has to open it, else the one you are using."""
        if not re.match(r"https?://", url, re.I):
            url = "https://" + url if re.match(r"[\w.-]+\.[a-z]{2,}(/|$)", url, re.I) else ""
        if not url:
            raise ValueError("only web addresses can be opened")
        import webbrowser

        if browser and not (named := self._path_of(browser)):
            raise LookupError(f"{browser.removesuffix('.exe')} isn't installed")
        if browser := browser and named or self._browser_in_use() or apart and self._browser():
            subprocess.Popen([browser, *["--new-window"] * apart, url])
        else:
            webbrowser.open(url)

    def browser_here(self) -> str:
        """The program of the browser that you have in front of you, or right behind my own window."""
        if not WINDOWS:
            return ""
        front = self.window()
        if front.title == self.own_title:
            front = next((Window(h, t, self._program(h)) for h, t in self.windows() if t != self.own_title), front)
        return front.process if front.process in BROWSERS and front.title != self.own_title else ""

    def _path_of(self, program: str) -> str:
        open_ = next((h for h, t in self.windows() if t != self.own_title and self._program(h) == program), 0)
        return open_ and self._path(open_) or self._installed(program)

    def _browser_in_use(self) -> str:
        """The browser you have open, the front one first. If none is and Edge is only there because it came with Windows, then Chrome. Empty: Windows decides."""
        if not WINDOWS:
            return ""
        for handle, title in self.windows():
            if title != self.own_title and self._program(handle) in BROWSERS:
                return self._path(handle) if self._program(handle) in BROWSERS - {"firefox.exe", "arc.exe"} else ""
        return self._installed("chrome.exe") if not self._browser() or Path(self._browser()).name.lower() == "msedge.exe" else ""

    @staticmethod
    def _path(handle: int) -> str:
        import psutil

        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(handle), ctypes.byref(pid))
        try:
            return psutil.Process(pid.value).exe()
        except psutil.Error:
            return ""

    @staticmethod
    def _installed(program: str) -> str:
        import winreg

        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{program}").strip('"')
            except OSError:
                continue
            if Path(path).is_file():
                return path
        return ""

    def asks_to_save(self, handle: int, discard: bool = False) -> bool:
        """Does this window ask whether to save? discard: answer that it needn't be saved."""
        U, client, *_ = self._uia()
        popup = ctypes.windll.user32.GetLastActivePopup
        popup.restype = ctypes.c_void_p
        for place in dict.fromkeys([popup(ctypes.c_void_p(handle)) or handle, handle]):
            buttons = client.ElementFromHandle(place).FindAll(U.TreeScope_Descendants, client.CreatePropertyCondition(U.UIA_ControlTypePropertyId, U.UIA_ButtonControlTypeId))
            for button in (buttons.GetElement(i) for i in range(buttons.Length)):
                if DONT_SAVE.fullmatch(button.CurrentName or "") and not button.CurrentIsOffscreen:
                    if discard:
                        button.GetCurrentPattern(U.UIA_InvokePatternId).QueryInterface(U.IUIAutomationInvokePattern).Invoke()
                    return True
        return False

    @staticmethod
    def _browser() -> str:
        """The program that opens web pages, if it is Chrome or one of its relatives."""
        if not WINDOWS:
            return ""
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as key:
                kind = winreg.QueryValueEx(key, "ProgId")[0]
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, kind + r"\shell\open\command") as key:
                program = re.match(r'"([^"]+\.exe)"|(\S+\.exe)', winreg.QueryValueEx(key, "")[0], re.I)
        except OSError:
            return ""
        path = program and (program[1] or program[2]) or ""
        return path if Path(path).name.lower() in BROWSERS - {"firefox.exe", "arc.exe"} else ""

    @staticmethod
    def keep_awake(on: bool) -> None:
        """Stop the laptop from sleeping while a phone is connected."""
        if WINDOWS:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 if on else 0))
