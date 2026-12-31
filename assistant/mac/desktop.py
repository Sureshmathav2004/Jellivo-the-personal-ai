"""Eyes and hands on a Mac: what assistant/desktop.py does through Windows, done here through macOS. Everything that is not here is the same code for both."""

from __future__ import annotations

import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import objc
import Quartz
from AppKit import NSBundle, NSRunningApplication, NSURL, NSWorkspace
from PIL import Image, ImageDraw

from ..desktop import BROWSERS, DONT_SAVE, PICTURE, SECRET_APPS, Desktop, Element, Node, Window, plain
from . import ax, hands

# The shared code knows the apps by their programs on Windows.
PROGRAMS = {"com.google.Chrome": "chrome", "com.microsoft.edgemac": "msedge", "org.mozilla.firefox": "firefox", "com.brave.Browser": "brave", "com.operasoftware.Opera": "opera", "com.vivaldi.Vivaldi": "vivaldi",
            "company.thebrowser.Browser": "arc", "com.apple.Safari": "safari", "com.apple.Terminal": "windowsterminal", "com.googlecode.iterm2": "windowsterminal", "com.mitchellh.ghostty": "windowsterminal",
            "dev.warp.Warp-Stable": "windowsterminal", "net.kovidgoyal.kitty": "windowsterminal", "org.alacritty": "windowsterminal", "net.whatsapp.WhatsApp": "whatsapp", "com.tinyspeck.slackmacgap": "slack",
            "com.microsoft.teams2": "ms-teams", "com.hnc.Discord": "discord", "ru.keepcoder.Telegram": "telegram", "org.whispersystems.signal-desktop": "signal", "com.microsoft.Word": "winword",
            "com.microsoft.Excel": "excel", "com.microsoft.Powerpoint": "powerpnt", "com.microsoft.Outlook": "outlook", "com.microsoft.VSCode": "code", "com.todesktop.230313mzl4w4u92": "cursor",
            "com.anthropic.claudefordesktop": "claude", "com.openai.chat": "chatgpt", "com.apple.finder": "explorer", "com.apple.TextEdit": "notepad", "com.spotify.client": "spotify", "com.apple.Preview": "photos",
            "com.apple.Passwords": "passwords", "com.apple.keychainaccess": "keychainaccess", "com.apple.SecurityAgent": "securityagent", "com.apple.LocalAuthentication.UIAgent": "securityagent"}
CHROMIUM = {"chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
ALSO_CALLED = {"File Explorer": "/System/Library/CoreServices/Finder.app", "Finder": "/System/Library/CoreServices/Finder.app", "Notepad": "/System/Applications/TextEdit.app",
               "Settings": "/System/Applications/System Settings.app", "Task Manager": "/System/Applications/Utilities/Activity Monitor.app", "Command Prompt": "/System/Applications/Utilities/Terminal.app"}
NOT_WINDOWS = {"Dock", "Window Server", "Notification Center", "Control Center", "WindowManager", "SystemUIServer", "Spotlight", "TextInputMenuAgent", "Screenshot", "Wallpaper"}
MENU_LAYER = 101
READ_SECONDS, TREE_SECONDS, MOST_LOOKS = 3.0, 6.0, 6000
ACTIVE = 2  # also over other apps
ASK_AGAIN = 4.0  # Chrome describes a page fully 2 seconds after it was last asked to, so asking all the time would put that off for good

BROWSERS.add("safari.exe")
SECRET_APPS |= {"passwords.exe", "keychainaccess.exe", "securityagent.exe"}


class Tidy(ThreadPoolExecutor):
    """One thread that gives back what macOS lends it after each job. Without that, it would take more and more memory."""

    def submit(self, job, /, *args, **kwargs):
        def tidily():
            with objc.autorelease_pool():
                return job(*args, **kwargs)
        return super().submit(tidily)


def listed(what: int = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, window: int = 0) -> list[dict]:
    return list(Quartz.CGWindowListCopyWindowInfo(what, window) or [])


def corners(info: dict) -> tuple[int, int, int, int]:
    b = info["kCGWindowBounds"]
    return round(b["X"]), round(b["Y"]), round(b["X"] + b["Width"]), round(b["Y"] + b["Height"])


def program_of(pid: int) -> str:
    one = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if not one:
        return ""
    return (PROGRAMS.get(one.bundleIdentifier() or "") or (one.localizedName() or "").lower()) + ".exe"


def app_for(program: str) -> str:
    """Where the app is that Windows would call chrome.exe. Empty if it isn't on this Mac."""
    for bundle, name in PROGRAMS.items():
        if f"{name}.exe" == program and (found := NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(bundle)):
            return found.path()
    return ""


def info_of(handle: int) -> dict:
    if not handle:
        return {}
    there = listed(Quartz.kCGWindowListOptionIncludingWindow, handle) or [w for w in listed(Quartz.kCGWindowListOptionAll) if w["kCGWindowNumber"] == handle]  # the second also knows minimised ones
    return next(iter(there), {})


def pid_of(handle: int) -> int:
    return info_of(handle).get("kCGWindowOwnerPID", 0)


def window_of(handle: int, pid: int = 0):
    """The window as screen readers get it."""
    if not (pid := pid or pid_of(handle)):
        return None
    return next((w for w in ax.get(ax.app(pid), "AXWindows") or [] if ax.window_id(w) == handle), None)


class MacDesktop(Desktop):
    _info, _pid, _window_of = staticmethod(info_of), staticmethod(pid_of), staticmethod(window_of)

    def __init__(self):
        super().__init__()
        self.mouse = hands.Mouse()
        for old in (self.eyes, self.hands):
            old.shutdown(wait=False)
        self.eyes, self.hands = Tidy(1, "eyes"), Tidy(1, "hands")
        self._awake: subprocess.Popen | None = None
        self._small: tuple[float, list[tuple[int, str]]] = (0.0, [])  # when it was asked which windows are in the Dock, and which are
        self._electron: dict[int, bool] = {}
        self._asked: dict[int, float] = {}  # when each browser was asked to describe its pages

    # ---- eyes -------------------------------------------------------------
    @staticmethod
    def _locked() -> bool:
        return bool((Quartz.CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked"))

    def picture(self) -> Image.Image:
        """The screen as the AI may see it: password managers are blacked out."""
        image, windows, b = self.grab(), self.windows(), self.bounds
        if any(self._secret(*w) for w in windows):
            hidden = Image.new("L", image.size)
            for handle, title in reversed(windows):  # back to front, because what lies on top of it may be seen
                if not self.minimised(handle):
                    left, top, right, bottom = self._box(handle)
                    ImageDraw.Draw(hidden).rectangle((left - b["left"], top - b["top"], right - b["left"] - 1, bottom - b["top"] - 1), fill=255 * self._secret(handle, title))
            image.paste((0, 0, 0), mask=hidden)
        return image

    @property
    def enlarged(self) -> float:
        return 1.0  # places and pictures are counted in points here, whatever the screen is set to

    # ---- windows -----------------------------------------------------------
    def _title(self, handle: int) -> str:
        return self._called(self._info(handle))

    def _called(self, info: dict) -> str:
        if not info:
            return ""
        title = info.get("kCGWindowName") or ""  # macOS only tells it to those who may see the screen
        if not title and (window := self._window_of(info["kCGWindowNumber"], info["kCGWindowOwnerPID"])):
            title = ax.get(window, "AXTitle") or ""
        if self.own_title and title.split(" - ")[0] == self.own_title and program_of(info["kCGWindowOwnerPID"]) in ("chrome.exe", "msedge.exe"):
            return self.own_title  # Chrome puts its own name behind it
        return title or info.get("kCGWindowOwnerName") or ""

    def _program(self, handle: int) -> str:
        return program_of(pid) if (pid := self._pid(handle)) else ""

    def _box(self, handle: int) -> tuple[int, int, int, int]:
        return corners(info) if (info := self._info(handle)) else (0, 0, 0, 0)

    def _whole(self, info: dict) -> int:
        """A question that hangs on a window belongs to that window."""
        handle, pid = info["kCGWindowNumber"], info["kCGWindowOwnerPID"]
        if info.get("kCGWindowLayer") or self._window_of(handle, pid):
            return handle
        left, top, right, bottom = corners(info)
        for other in listed():
            if other["kCGWindowOwnerPID"] == pid and not other.get("kCGWindowLayer") and other["kCGWindowNumber"] != handle:
                a, b, c, d = corners(other)
                if a < right and left < c and b < bottom and top < d and self._window_of(other["kCGWindowNumber"], pid):
                    return other["kCGWindowNumber"]
        return handle

    def in_front(self) -> Window:
        there = [w for w in listed() if not w.get("kCGWindowLayer")]
        front = ax.get(ax.ALL, "AXFocusedApplication")
        if front is not None:
            from ApplicationServices import AXUIElementGetPid

            pid = AXUIElementGetPid(front, None)[1]
        else:
            one = NSWorkspace.sharedWorkspace().frontmostApplication()
            pid = one.processIdentifier() if one else 0
        handle = 0
        if (window := ax.get(ax.app(pid), "AXFocusedWindow") if pid else None) is not None:
            handle = ax.window_id(window)
        info = next((w for w in there if w["kCGWindowNumber"] == handle), None) or next((w for w in there if w["kCGWindowOwnerPID"] == pid), None)
        if not info:
            return Window(0, "", "")
        handle = self._whole(info)
        return Window(handle, self._title(handle), program_of(pid))

    def windows(self) -> list[tuple[int, str]]:
        found = []
        for info in listed():
            left, top, right, bottom = corners(info)
            if not info.get("kCGWindowLayer") and info.get("kCGWindowOwnerName") not in NOT_WINDOWS and right - left > 60 and bottom - top > 40 and info["kCGWindowOwnerPID"] != os.getpid():
                if title := self._called(info):
                    found.append((info["kCGWindowNumber"], title))
        seen = {h for h, _ in found}
        return found + [w for w in self._in_the_dock() if w[0] not in seen]

    def _in_the_dock(self) -> list[tuple[int, str]]:
        """The windows that are minimised. Asking every app takes a moment, so it is kept for two seconds."""
        if time.monotonic() - self._small[0] > 2:
            found = []
            for one in NSWorkspace.sharedWorkspace().runningApplications():
                if one.activationPolicy() == 0:
                    for window in ax.get(ax.app(one.processIdentifier()), "AXWindows") or []:
                        if ax.get(window, "AXMinimized") and (handle := ax.window_id(window)):
                            found.append((handle, ax.get(window, "AXTitle") or one.localizedName() or ""))
            self._small = time.monotonic(), found
        return self._small[1]

    def minimised(self, handle: int) -> bool:
        window = self._window_of(handle)
        return window is not None and bool(ax.get(window, "AXMinimized"))

    def still_open(self, handle: int) -> bool:
        info = self._info(handle)
        return bool(info) and (bool(info.get("kCGWindowIsOnscreen")) or self._window_of(handle) is not None)  # an app may keep a closed one for later

    def _window_at(self, x: int, y: int) -> int:
        for info in listed():
            if info["kCGWindowOwnerPID"] == os.getpid() or info.get("kCGWindowOwnerName") in NOT_WINDOWS or not info.get("kCGWindowAlpha", 1) or info.get("kCGWindowLayer", 0) not in range(MENU_LAYER + 1):
                continue
            left, top, right, bottom = corners(info)
            if left <= x < right and top <= y < bottom:
                return self._whole(info)
        return 0

    def _popups(self, handle: int) -> list[int]:
        pid = self._pid(handle)
        return [w["kCGWindowNumber"] for w in listed() if w["kCGWindowOwnerPID"] == pid and 0 < w.get("kCGWindowLayer", 0) <= MENU_LAYER and w["kCGWindowNumber"] != handle]

    _menus = _popups

    def belongs_to(self, window: int, other: int) -> bool:
        return window in self._popups(other)

    def _class(self, handle: int) -> str:
        return ""

    def _is_browser(self, handle: int) -> bool:
        """Chrome and its relatives, and the many apps built on them."""
        pid = self._pid(handle)
        if pid not in self._electron:
            one = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else None
            inside = Path(one.bundleURL().path(), "Contents/Frameworks") if one and one.bundleURL() else None
            self._electron[pid] = program_of(pid) in BROWSERS - {"safari.exe", "firefox.exe"} or bool(inside) and (inside / "Electron Framework.framework").exists()
        return self._electron[pid]

    def _page_inside(self, window: int) -> int:
        return 0

    def _page_apart(self, window: int) -> bool:
        return False

    def _covered(self, element: Element, x: int, y: int) -> bool:
        if not element.window or not (there := self._window_at(x, y)) or there == element.window:
            return False
        if y < self.bounds["top"] + 40 and element.kind == "MenuItem":  # in the menu bar, which belongs to no window
            return False
        self.cover = f"“{self._title(there)}”"
        return True

    def secret_at(self, x: int | None = None, y: int | None = None) -> bool:
        handle = self.window().handle if x is None else self._window_at(x, y)
        return self._secret(handle, self._title(handle))

    def frozen(self, handle: int = 0) -> bool:
        from ApplicationServices import AXUIElementCopyAttributeValue

        pid = self._pid(handle or self.window().handle)
        return bool(pid) and AXUIElementCopyAttributeValue(ax.app(pid), "AXRole", None)[0] == ax.NO_ANSWER

    def _own(self, window: int) -> bool:
        return self._pid(window) == os.getpid() or self._title(window) == self.own_title

    def you_did(self, place: tuple[int, int] | None = None, leaving: bool = False) -> None:
        """This is called for each of your keys, so what takes longer happens elsewhere."""
        self.touched = time.monotonic()

        def look():
            self.touched_in = self.in_front().handle
            there = self._window_at(*place) if place else 0
            if leaving or there not in (0, self.touched_in) and not self._own(there):
                self.moved_on, self.moved_to = self.touched, there
        if place or leaving:
            self.eyes.submit(look)

    # ---- controls ----------------------------------------------------------
    def _wake_page(self, window: int) -> None:
        """Chrome and its relatives only describe a page once somebody says that they want to read it."""
        pid = self._pid(window)
        if time.monotonic() - self._asked.get(pid, -ASK_AGAIN) < ASK_AGAIN:
            return
        self._asked[pid], one = time.monotonic(), ax.app(pid)
        if not ax.put(one, "AXManualAccessibility", True):
            ax.put(one, "AXEnhancedUserInterface", True)

    def _notices(self) -> list[int]:
        return []  # shortcut: the Mac's notifications aren't in the list, until somebody needs to close one by voice

    def closes_window(self, x: int, y: int) -> bool:
        """The red button is at the top left here."""
        left, top, _, _ = self._box(self.window().handle)
        return left <= x <= left + 30 and top <= y <= top + 40

    def has_cursor(self, element: Element) -> bool:
        return element.ref is not None and bool(ax.get(element.ref, "AXFocused"))

    def read_controls(self, words: bool = False) -> list[Element]:
        window = self.window()
        if window.handle and window.handle not in self._woken and self._is_browser(window.handle):
            self._wake_page(window.handle)
        return super().read_controls(words)

    def _read_window(self, handle: int, page: list[Element], frame: list[Element], menus: list, limit: int = 500) -> None:
        edge, popup = self._box(handle), self._info(handle).get("kCGWindowLayer", 0) > 0
        root = self._window_of(handle)
        if popup:  # an open menu: from any place in it up to the menu itself
            root = ax.at((edge[0] + edge[2]) / 2, (edge[1] + edge[3]) / 2)
            while root is not None and ax.get(root, "AXRole") not in ("AXMenu", "AXWindow") and (above := ax.get(root, "AXParent")) is not None and ax.get(above, "AXRole") != "AXApplication":
                root = above
        if root is None:
            return
        self._gather(root, handle, edge, page, frame, limit)
        if not popup and (bar := ax.get(ax.app(self._pid(handle)), "AXMenuBar")) is not None:
            for item in map(ax.Seen, ax.get(bar, "AXChildren") or []):
                if item.name and item.box[2] > item.box[0]:
                    frame.append(Element(0, "MenuItem", item.name, item.box, item.item, handle))

    def _gather(self, root, handle: int, edge: tuple[int, int, int, int], page: list[Element], frame: list[Element], limit: int) -> None:
        end, stack = time.monotonic() + READ_SECONDS, [(root, False, "", None)]  # and the heading that it is in
        while stack and len(page) + len(frame) < limit and time.monotonic() < end:
            item, in_page, parent, heading = stack.pop()
            seen = ax.Seen(item)
            r, kind = seen.box, seen.kind
            box = max(r[0], edge[0]), max(r[1], edge[1]), min(r[2], edge[2]), min(r[3], edge[3])
            shows = box[2] - box[0] > 2 and box[3] - box[1] > 2
            if not shows and r[2] - r[0] > 2 and r[3] - r[1] > 2:
                continue  # scrolled away, and all that is in it too
            name = " ".join(seen.name.split())
            if shows and not name and kind in ("ListItem", "TreeItem", "DataItem", "Button", "Hyperlink", "TabItem", "Heading"):
                name = " ".join(seen.words().split())[:120]
            if kind and shows and name and not seen.enabled:
                self._greyed.add(plain(name))
            wanted = kind and shows and seen.enabled and kind not in ("Document", "Text", "Image", "Group") and (kind != "DataItem" or ax.can(item, "AXPress"))
            if wanted and heading and kind in ("Hyperlink", "Button") and self._is_its_link(heading, name):
                heading.kind, heading.box, heading.ref, heading = kind, box, item, None  # a title that can be clicked, as on Windows
            elif wanted and (name or kind in ("Edit", "ComboBox", "Button")) and name != parent:
                (page if in_page else frame).append(made := Element(0, kind, name, box, item, handle))
                parent, heading = name or parent, made if kind == "Heading" else heading
            below = in_page or kind == "Document"
            stack += [(child, below, parent, heading) for child in reversed(seen.children)]

    def _read_words(self, front: int, known: list[Element]) -> list[Element]:
        """The words in the front window and its pop-ups, except those on controls that are listed already."""
        from ..reading import read_words

        windows, b = [*self._popups(front), front], self.bounds
        try:
            picture = self.picture()
            boxes = [self._box(w) for w in windows]
            area = (max(min(x[0] for x in boxes) - b["left"], 0), max(min(x[1] for x in boxes) - b["top"], 0),
                    min(max(x[2] for x in boxes) - b["left"], b["width"]), min(max(x[3] for x in boxes) - b["top"], b["height"]))
            if area[2] - area[0] < 9 or area[3] - area[1] < 9:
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
            if len(name) < 2 or name in self._greyed or any(name in plain(e.name) and e.box[0] <= x < e.box[2] and e.box[1] <= y < e.box[3] for e in known):
                continue
            words.window = self._window_at(x, y)
            if words.window in windows:
                found.append(words)
        return found

    def tree(self, window: int = 0) -> Node:
        window = self.tree_window = window or self.window().handle
        root, edge, end, left = self._window_of(window), self._box(window), time.monotonic() + TREE_SECONDS, [MOST_LOOKS]
        if self._is_browser(window) and window not in self._woken:
            self._woken.add(window)
            self._wake_page(window)
            time.sleep(1)

        def node(item, inside: str) -> Node:
            seen, name = ax.Seen(item), ""
            name = re.sub(r"\s+", " ", seen.name)
            left[0] -= 1
            r = seen.box
            hidden = not (r[0] < edge[2] and edge[0] < r[2] and r[1] < edge[3] and edge[1] < r[3])
            role = ax.ROLES.get(seen.sub) or ax.ROLES.get(seen.role) or ("listitem" if inside == "AXList" else "")
            made = Node(seen.kind, name if seen.kind == "Text" else name.strip(), r, role, item, hidden)
            if left[0] > 0 and time.monotonic() < end:
                made.children = [node(child, seen.role) for child in seen.children]
            return made
        return node(root, "") if root is not None else Node("", "", (0, 0, 0, 0))

    def _every(self, window: int, most: int = MOST_LOOKS, seconds: float = READ_SECONDS):
        """All controls of a window, also those further down."""
        root, end = self._window_of(window), time.monotonic() + seconds
        stack = [root] if root is not None else []
        while stack and most > 0 and time.monotonic() < end:
            seen, most = ax.Seen(stack.pop()), most - 1
            yield seen
            stack += reversed(seen.children)

    def _clickable_point(self, element: Element) -> tuple[int, int]:
        return element.center  # shortcut: the middle, use the pieces of a link if links over two lines turn out to be missed

    def _scroll_to(self, name: str) -> bool:
        found = next((s for s in self._every(self.elements_window) if name and " ".join(s.name.split()).lower() == name.lower()), None)
        return bool(found) and ax.do(found.item, "AXScrollToVisible")

    def name_at(self, x: int, y: int) -> str:
        self.read_controls()
        words = (e for e in self.elements.values() if e.kind == "Words")
        if on_it := next((e for e in words if e.box[0] <= x < e.box[2] and e.box[1] <= y < e.box[3]), None):
            return on_it.name
        if self.secret_at(x, y) or (item := ax.at(x, y)) is None:
            return ""
        seen = ax.Seen(item)
        return (seen.name or seen.words()).strip()

    def _with_cursor(self):
        front = self.in_front().handle
        return ax.get(ax.app(self._pid(front)), "AXFocusedUIElement") if front else None

    def focused(self) -> dict:
        if self.secret_at():
            return {"password": True}
        if (item := self._with_cursor()) is None:
            return {}
        seen = ax.Seen(item)
        password = seen.sub == "AXSecureTextField"
        return {"name": seen.name, "password": password, "text_field": seen.kind == "Edit" or seen.role in ("AXWebArea", "AXComboBox"), "whole_page": seen.role == "AXWebArea",
                "box": seen.kind in ("Edit", "ComboBox", "Spinner"), "value": None if password or not isinstance(seen.value, str) else seen.value}

    def all_boxes(self) -> list[Element]:
        return [Element(0, s.kind, s.name, (0, 0, 0, 0)) for s in self._every(self.elements_window) if s.kind in ("Edit", "ComboBox", "Spinner", "CheckBox", "RadioButton")][:1000]

    def value_of(self, element: Element) -> str | None:
        if element.ref is None or (seen := ax.Seen(element.ref)).sub == "AXSecureTextField":
            return None
        return seen.value if isinstance(seen.value, str) else None if seen.value is None else str(seen.value)

    def ticked(self, element: Element) -> bool | None:
        end = time.monotonic() + ASK_AGAIN
        while (value := ax.get(element.ref, "AXValue") if element.ref is not None else None) == "" and time.monotonic() < end:
            time.sleep(0.1)  # Chrome doesn't say it yet, and a box that is ticked already must not be clicked
        return None if value is None or isinstance(value, str) else value == 1

    def before_cursor(self, most: int = 300) -> str | None:
        if self.secret_at() or (item := self._with_cursor()) is None or (seen := ax.Seen(item)).sub == "AXSecureTextField" or not isinstance(seen.value, str) or not (at := ax.chosen(item)):
            return None
        return seen.value.encode("utf-16-le")[:2 * at[0]].decode("utf-16-le", "ignore")[-most:].replace("\xa0", " ").replace("\ufffc", "")

    def mark(self, target, all: bool = True) -> None:
        length = len(str(ax.get(target.ref, "AXValue") or "").encode("utf-16-le")) // 2
        ax.choose(target.ref, *((0, length) if all else (length, 0)))

    def address(self) -> str:
        front = self.window()
        if front.process not in BROWSERS:
            return ""
        page = next((s for s in self._every(front.handle, 400) if s.role == "AXWebArea"), None)
        address = page and ax.get(page.item, "AXURL")
        return str(address.absoluteString() if hasattr(address, "absoluteString") else address or "")

    def thing_at(self, x: int, y: int) -> dict:
        if not (handle := self._window_at(x, y)) or self._own(handle):
            return {}
        title = self._title(handle)
        found = {"window": title, "app": self._program(handle), "kind": "", "name": ""}
        if self._secret(handle, title):
            return found | {"window": "a password manager", "password": True}
        item = ax.at(x, y)
        for _ in range(5):  # the words or the picture on a button, then the button itself
            if item is None:
                break
            seen = ax.Seen(item)
            name = " ".join((seen.name or (seen.words() if seen.kind == "ListItem" else "")).split())
            if seen.sub == "AXSecureTextField":
                return found | {"kind": "Edit", "name": name, "password": True}
            if name and not found["name"]:
                found |= {"kind": seen.kind, "name": name}
            if name and seen.kind not in ("Text", "Image", "Group", "Document", ""):
                return found | {"kind": seen.kind, "name": name}
            item = ax.get(item, "AXParent")
        return found

    def look_into(self, handle: int, most: int = 3000) -> tuple[str, list[tuple[float, float]]]:
        title = self._title(handle)
        if self._secret(handle, title):
            return "", []
        written, bars = [title], []
        for seen in self._every(handle, most):
            if said := seen.name or seen.value if isinstance(seen.value, str) else seen.name:
                written.append(said)
            if seen.role == "AXProgressIndicator":
                bars.append((float(seen.value or 0), float(ax.get(seen.item, "AXMaxValue") or 0)))
        return "\n".join(written), bars

    def pictures(self, window: int) -> list[Element]:
        edge, found = self._box(window), []
        if self._is_browser(window):
            self._wake_page(window)
        for seen in self._every(window):
            if seen.role == "AXWebArea" and seen.box[2] > seen.box[0]:
                edge = max(edge[0], seen.box[0]), max(edge[1], seen.box[1]), min(edge[2], seen.box[2]), min(edge[3], seen.box[3])
            box = max(seen.box[0], edge[0]), max(seen.box[1], edge[1]), min(seen.box[2], edge[2]), min(seen.box[3], edge[3])
            if seen.role == "AXImage" and box[2] - box[0] >= PICTURE[0] and box[3] - box[1] >= PICTURE[1]:
                found.append(Element(0, "Image", " ".join(seen.name.split()), box, seen.item, window))
        return sorted(found, key=lambda e: (e.box[0] - e.box[2]) * (e.box[3] - e.box[1]))

    # ---- moving windows ------------------------------------------------------
    def close_window(self, handle: int) -> bool:
        window = self._window_of(handle)
        if window is None or (button := ax.get(window, "AXCloseButton")) is None or not ax.do(button, "AXPress"):
            return window is None
        for _ in range(30):
            if not self.still_open(handle):
                return True
            time.sleep(0.05)
        return False

    def to_minimize(self, title: str = "") -> tuple[int, str]:
        there, front = [(h, t) for h, t in self.windows() if not self.minimised(h)], self.window().handle
        fits = [w for w in there if title.lower() in w[1].lower()] if title else [w for w in there if w[1] != self.own_title]
        if not fits:
            raise LookupError((f"no window called {title!r} is showing. Showing: " + "; ".join(t for _, t in there[:12])) if title else "no window is showing")
        return next((w for w in fits if w[0] == front), fits[0])

    def minimize(self, handle: int, title: str) -> None:
        window = self._window_of(handle)
        if window is not None and ax.put(window, "AXMinimized", True):
            for _ in range(20):
                if ax.get(window, "AXMinimized"):
                    self._small = 0.0, []
                    return
                time.sleep(0.05)
        raise RuntimeError(f"{title!r} doesn't let itself be minimised")

    def fills_screen(self, handle: int = 0) -> bool:
        left, top, right, bottom = self._box(handle or self.window().handle)
        b = self.bounds
        return left <= b["left"] and top <= b["top"] and right >= b["left"] + b["width"] and bottom >= b["top"] + b["height"]

    def step_aside(self) -> None:
        if self.in_front().title != self.own_title:
            return
        if other := next(((h, t) for h, t in self.windows() if t != self.own_title and not self.minimised(h)), None):
            self._to_front(*other)

    def _to_front(self, number: int, title: str) -> None:
        window, pid = self._window_of(number), self._pid(number)
        if ax.get(window, "AXMinimized") if window is not None else False:
            ax.put(window, "AXMinimized", False)
            self._small = 0.0, []
        for _ in range(30):
            if one := NSRunningApplication.runningApplicationWithProcessIdentifier_(pid):
                one.unhide() if one.isHidden() else None
                one.activateWithOptions_(ACTIVE)
            ax.put(ax.app(pid), "AXFrontmost", True)
            if window is not None:
                ax.put(window, "AXMain", True)
                ax.do(window, "AXRaise")
            time.sleep(0.05)
            if self.in_front().handle == number:
                return
        raise RuntimeError(f"macOS kept {title!r} in the background. Click it in the Dock")

    # ---- hands ---------------------------------------------------------------
    def press_control(self, target: Element, x: int, y: int) -> bool:
        if not self.own_pointer or target.ref is None:
            return False
        if self._covered(target, x, y):
            raise RuntimeError(f"{self.cover} covers {target.name!r}, so it was not clicked. Look at the screen again")
        if target.kind == "Edit":
            return self.enter_field(target, x, y)
        if not ax.can(target.ref, "AXPress"):
            return False
        self.show_click(target, x, y)
        if not ax.do(target.ref, "AXPress"):
            return False
        self.pressed += 1
        return True

    def enter_field(self, target: Element, x: int, y: int) -> bool:
        if not self.own_pointer or target.ref is None or target.window != self.in_front().handle or self._covered(target, x, y) or not ax.put(target.ref, "AXFocused", True):
            return False
        for _ in range(10):
            if ax.get(target.ref, "AXFocused"):
                self.show_click(target, x, y, "typing")
                self.pressed += 1
                return True
            time.sleep(0.02)
        return False

    def _practice_type(self, text: str) -> None:
        hands.write(text)

    _send_text = _practice_type

    def press(self, combo: str) -> None:
        if combo in ("ctrl+g", "ctrl+`", "ctrl+shift+`") and self.in_front().process in {"code.exe", "cursor.exe"}:  # VS Code has the same ones on a Mac
            self.last_action = self.last_keys = time.monotonic()
            return hands.tap(combo.split("+"))
        names = [getattr(k, "name", None) or k.char for k in self.parse_keys(combo)]
        self.last_action = self.last_keys = time.monotonic()
        hands.tap(hands.translated([n.partition("_")[0] if n.startswith(("cmd", "ctrl", "alt", "shift")) else n for n in names], self.in_terminal()))

    # A job can't go on behind your windows here: macOS gives clicks and keys only to what is in front.
    def uncover(self, window: int, afresh: bool = True) -> None:
        pass

    def lower_again(self, window: int) -> None:
        pass

    def come_out(self) -> None:
        self.at_work = 0

    # ---- apps ------------------------------------------------------------------
    def apps(self, afresh: bool = False) -> list[tuple[str, str]]:
        if afresh or not self._apps:
            folders = ["/Applications", "/System/Applications", "/System/Applications/Utilities", str(Path.home() / "Applications")]
            found = {p.stem: str(p) for folder in map(Path, folders) if folder.is_dir() for p in [*folder.glob("*.app"), *folder.glob("*/*.app")]}
            self._apps = list((found | {name: path for name, path in ALSO_CALLED.items() if Path(path).exists() and name not in found}).items())
        return self._apps

    def open_app(self, name: str) -> str:
        want = name.lower().strip()
        rank = lambda app: (app[0].lower() != want, not app[0].lower().startswith(want), len(app[0]))
        for afresh in (False, True):  # it may have been installed a moment ago
            if hits := sorted((a for a in self.apps(afresh) if want in a[0].lower()), key=rank):
                subprocess.run(["open", "-a", hits[0][1]], check=True, timeout=20)
                return hits[0][0]
        raise LookupError(f"no installed app called {name!r}")

    @staticmethod
    def known_file(path: str) -> Path:
        where = Desktop.known_file(path)
        if where.is_dir() and NSWorkspace.sharedWorkspace().isFilePackageAtPath_(str(where)):  # an app is a folder too, on a Mac
            raise PermissionError(f"{where.name} isn't a document that can be opened this way")
        return where

    @staticmethod
    def open_file(where: Path) -> None:
        subprocess.run(["open", "--", str(where)], check=True, timeout=20)

    def open_url(self, url: str, apart: bool = False, browser: str = "") -> None:
        if not re.match(r"https?://", url, re.I):
            url = "https://" + url if re.match(r"[\w.-]+\.[a-z]{2,}(/|$)", url, re.I) else ""
        if not url:
            raise ValueError("only web addresses can be opened")
        if browser and not app_for(browser):
            raise LookupError(f"{browser.removesuffix('.exe')} isn't installed")
        program = browser or self._used()
        app = app_for(program) if program else ""
        if not app and (found := NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("https://example.com"))):
            app, program = found.path(), next((f"{PROGRAMS.get(b.bundleIdentifier() or '', '')}.exe" for b in [NSBundle.bundleWithURL_(found)] if b), "")
        new = apart and program in CHROMIUM
        subprocess.run(["open", *["-n"] * new, *(["-a", app] if app else []), *(["--args", "--new-window", url] if new else [url])], check=True, timeout=20)

    def _used(self) -> str:
        """The browser you have open, the front one first."""
        return next((p for h, t in self.windows() if t != self.own_title and (p := self._program(h)) in BROWSERS), "")

    def _path(self, handle: int) -> str:
        one = NSRunningApplication.runningApplicationWithProcessIdentifier_(self._pid(handle))
        return one.executableURL().path() if one and one.executableURL() else ""

    @staticmethod
    def _installed(program: str) -> str:
        bundle = NSBundle.bundleWithPath_(app_for(program)) if app_for(program) else None
        return bundle.executablePath() if bundle else ""

    def asks_to_save(self, handle: int, discard: bool = False) -> bool:
        buttons = [s for s in self._every(handle, 1500) if s.kind == "Button" and s.name]
        saves = any(re.match(r"save\b", s.name, re.I) for s in buttons)
        for seen in buttons:
            if DONT_SAVE.fullmatch(seen.name) or saves and seen.name == "Delete":  # what TextEdit calls it for a page that was never saved
                if discard:
                    ax.do(seen.item, "AXPress")
                return True
        return False

    def keep_awake(self, on: bool) -> None:
        if on and not self._awake:
            self._awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
        elif not on and self._awake:
            self._awake.terminate()
            self._awake = None

    @property
    def overlay(self):
        if not self._overlay:
            from .creature import Overlay

            self._overlay = Overlay()
        return self._overlay
