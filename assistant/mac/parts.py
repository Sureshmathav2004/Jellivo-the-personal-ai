"""What the rest of Jellivo asks Windows for, answered by a Mac: sound, voice, text in pictures, the clipboard, files, apps and the laptop's own switches."""

from __future__ import annotations

import ctypes
import functools
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import psutil
import Quartz
from AppKit import NSPasteboard, NSRunningApplication, NSScreen, NSWorkspace
from Foundation import NSURL, NSFileManager, NSLocale
from PIL import Image

from .. import desks, files, room
from ..config import ROOT
from ..reading import Box
from . import ax, hands
from .desktop import info_of, pid_of, program_of, window_of


def script(text: str, *given: str, seconds: float = 20) -> str:
    """Asks an app through AppleScript. given: what it gets as item 1, 2 … of argv, so that no text of yours can become a part of the script."""
    try:
        done = subprocess.run(["osascript", "-e", f"on run argv\n{text}\nend run", *given], capture_output=True, text=True, timeout=seconds)
    except subprocess.TimeoutExpired as error:
        raise TimeoutError("macOS may be asking whether I may use that app. Allow it there, then ask me again") from error
    if done.returncode:
        if "-1743" in done.stderr:
            raise PermissionError("macOS doesn’t let me ask that app yet. Open System Settings, Privacy & Security, Automation, and switch it on for Jellivo")
        raise OSError(done.stderr.strip()[-200:] or "no answer")
    return done.stdout.rstrip("\n")


# ---- sound -------------------------------------------------------------------------
class Speakers:
    """The volume, asked for as Windows' own volume control is."""

    def _settings(self) -> str:
        return script("get volume settings")

    def GetMasterVolumeLevelScalar(self) -> float:
        if not (found := re.search(r"output volume:(\d+)", self._settings())):
            raise OSError("the volume of this screen or these speakers can only be changed on them")
        return int(found[1]) / 100

    def GetMute(self) -> bool:
        return "output muted:true" in self._settings()

    def SetMute(self, on: bool, _) -> None:
        script(f"set volume output muted {'true' if on else 'false'}")

    def SetMasterVolumeLevelScalar(self, level: float, _) -> None:
        script(f"set volume output volume {round(100 * level)}")


def sounds_now() -> bool:
    """Does any app play something?"""
    audio = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")

    def ask(thing: int, what: bytes) -> int:
        where, value, size = (ctypes.c_uint32 * 3)(int.from_bytes(what, "big"), int.from_bytes(b"glob", "big"), 0), ctypes.c_uint32(), ctypes.c_uint32(4)
        failed = audio.AudioObjectGetPropertyData(ctypes.c_uint32(thing), where, ctypes.c_uint32(0), None, ctypes.byref(size), ctypes.byref(value))
        return 0 if failed else value.value
    return bool((speakers := ask(1, b"dOut")) and ask(speakers, b"gone"))


def media(action: str, _: int | None) -> str:
    """With the keys for it. macOS tells no app what is playing, only that something is."""
    playing = sounds_now()
    if action == "pause" and not playing:
        raise RuntimeError("nothing is playing")
    if action == "play" and playing:
        raise RuntimeError("something is playing already")
    hands.media(hands.MEDIA[{"next": "media_next", "previous": "media_previous"}.get(action, "media_play_pause")])
    return {"play": "playing", "pause": "paused", "next": "skipped to the next one", "previous": "went back to the one before"}[action]


# ---- its voice and notices ------------------------------------------------------------
@functools.cache
def voices() -> list[dict]:
    listed = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=20).stdout
    found = [{"id": m[1], "name": m[1], "language": m[2].replace("_", "-")} for m in re.finditer(r"^(.+?)\s+([a-z]{2}_[A-Z]{2})\s+#", listed, re.M)]
    funny = {"Albert", "Bad News", "Bahh", "Bells", "Boing", "Bubbles", "Cellos", "Good News", "Jester", "Junior", "Organ", "Superstar", "Trinoids", "Whisper", "Wobble", "Zarvox", "Fred", "Ralph", "Kathy"}
    return sorted((v for v in found if v["language"].startswith("en") and v["name"] not in funny), key=lambda v: ("(Premium)" not in v["name"], "(Enhanced)" not in v["name"], v["name"] != "Samantha"))


def spoken(text: str, voice: str) -> tuple[int, bytes]:
    from ..voice import FASTER, as_sound

    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "said.wav"
        subprocess.run(["say", "-v", voice, "-r", str(round(175 * FASTER)), "-o", file, "--file-format=WAVE", "--data-format=LEI16@22050"], input=text, text=True, check=True, timeout=60)
        return as_sound(file.read_bytes())


def show(sender: str, title: str, text: str, quiet: bool = False) -> None:
    script(f"display notification (item 2 of argv) with title (item 1 of argv){'' if quiet else ' sound name "Glass"'}", title or sender, text)


def chime() -> None:
    subprocess.run(["afplay", "/System/Library/Sounds/Glass.aiff"], timeout=20)


def say(text: str) -> None:
    subprocess.run(["say"], input=text, text=True, timeout=300)


# ---- the words in a picture --------------------------------------------------------------
def recognise(image: Image.Image) -> list[list[tuple[str, Box]]]:
    """With macOS' own text recognition. Nothing leaves the laptop."""
    import Vision

    wide, high = image.size
    raw = image.convert("RGBX").tobytes()
    picture = Quartz.CGImageCreate(wide, high, 8, 32, wide * 4, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaNoneSkipLast, Quartz.CGDataProviderCreateWithData(None, raw, len(raw), None), None, False, 0)
    ask = Vision.VNRecognizeTextRequest.alloc().init()
    ask.setRecognitionLevel_(0)  # accurate
    ask.setUsesLanguageCorrection_(False)  # what is on buttons are no sentences
    if hasattr(ask, "setAutomaticallyDetectsLanguage_"):
        ask.setAutomaticallyDetectsLanguage_(True)
    done, error = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(picture, None).performRequests_error_([ask], None)
    if not done:
        raise RuntimeError(f"macOS couldn't read the picture: {error}")
    lines = []
    for line in ask.results() or []:
        best, words = line.topCandidates_(1)[0], []
        said = best.string()
        for word in re.finditer(r"\S+", said):
            start = len(said[:word.start()].encode("utf-16-le")) // 2
            found, _ = best.boundingBoxForRange_error_((start, len(word[0].encode("utf-16-le")) // 2), None)
            r = (found or line).boundingBox()
            words.append((word[0], (round(r.origin.x * wide), round((1 - r.origin.y - r.size.height) * high), round((r.origin.x + r.size.width) * wide), round((1 - r.origin.y) * high))))
        lines.append(words)
    return sorted(lines, key=lambda words: words[0][1][1] if words else 0)


# ---- the clipboard ---------------------------------------------------------------------------
TEXT, PRIVATE = "public.utf8-plain-text", {"org.nspasteboard.ConcealedType", "org.nspasteboard.TransientType", "org.nspasteboard.AutoGeneratedType", "com.agilebits.onepassword"}


def copied_number() -> int:
    return NSPasteboard.generalPasteboard().changeCount()


def copied_text() -> str:
    board = NSPasteboard.generalPasteboard()
    return "" if PRIVATE & set(board.types() or []) else (board.stringForType_(TEXT) or "")[:20_004]


def copy(text: str) -> None:
    board = NSPasteboard.generalPasteboard()
    board.clearContents()
    if not board.setString_forType_(text, TEXT):
        raise RuntimeError("macOS didn’t take it")


# ---- notes that are written live -----------------------------------------------------------------
class Pad:
    """One page in TextEdit, written as Notepad's on Windows: also while you work in another window, and without your clipboard. It only ever writes into an empty page."""

    def __init__(self) -> None:
        self.box = 0  # the number of its window

    def _page(self):
        """Where the text is."""
        window = window_of(self.box) if self.box else None
        area = next((a for a in ax.get(window, "AXChildren") or [] if ax.get(a, "AXRole") == "AXScrollArea"), None) if window is not None else None
        return next((t for t in ax.get(area, "AXChildren") or [] if ax.get(t, "AXRole") == "AXTextArea"), None) if area is not None else None

    def there(self) -> bool:
        return self._page() is not None

    def open(self) -> bool:
        if self.there():
            return True
        running = lambda: next((one for one in NSWorkspace.sharedWorkspace().runningApplications() if one.bundleIdentifier() == "com.apple.TextEdit"), None)
        if not running():
            subprocess.run(["open", "-a", "TextEdit"], check=True, timeout=20)
        until, asked = time.monotonic() + 10, 0.0
        while time.monotonic() < until:
            if one := running():
                app = ax.app(one.processIdentifier())
                for window in ax.get(app, "AXWindows") or []:
                    self.box = ax.window_id(window)
                    if (page := self._page()) is not None and not ax.get(page, "AXValue"):
                        return True
                if time.monotonic() - asked > 3 and self._new(app):
                    asked = time.monotonic()
            time.sleep(0.2)
        self.box = 0
        return False

    @staticmethod
    def _new(app) -> bool:
        """File, New: the menu's item for Command+N, whatever it is called in your language."""
        for title in ax.get(ax.get(app, "AXMenuBar"), "AXChildren") or []:
            for menu in ax.get(title, "AXChildren") or []:
                for item in ax.get(menu, "AXChildren") or []:
                    if ax.get(item, "AXMenuItemCmdChar") == "N" and ax.get(item, "AXMenuItemCmdModifiers") == 0:
                        return ax.do(item, "AXPress")
        return False

    def add(self, text: str) -> bool:
        """At the end. Where your cursor is, or what you have marked, stays as it is."""
        if (page := self._page()) is None:
            return False
        length = lambda: len(str(ax.get(page, "AXValue") or "").encode("utf-16-le")) // 2
        before, marked = length(), ax.chosen(page)
        ax.choose(page, before, 0)
        ax.put(page, "AXSelectedText", text)
        if marked and marked[0] < before:
            ax.choose(page, *marked)
        return length() > before


# ---- files --------------------------------------------------------------------------------------
def places() -> dict[str, Path]:
    home = Path.home()
    return {name: home / {"videos": "Movies"}.get(name, name.capitalize()) for name in files.FOLDERS}


def to_bin(paths: list[Path]) -> None:
    for path in paths:
        done, _, error = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(NSURL.fileURLWithPath_(str(path)), None, None)
        if not done:
            raise OSError(f"macOS didn't take it into the Trash: {error.localizedDescription() if error else 'no reason given'}")


def remove(made: list[Path], folders: list[Path] = ()) -> bool:
    to_bin([p for p in made if p.exists()])
    return files._empty(folders)


def in_finder(window: int) -> tuple[str, list[str], int]:
    """The folder that a Finder window shows, what is selected in it, and how many things are there."""
    try:
        found = script('''tell application "Finder"
            set itsWindow to Finder window id (item 1 of argv as integer)
            set said to POSIX path of (target of itsWindow as alias)
            if index of itsWindow is 1 then
                repeat with one in (get selection)
                    set said to said & linefeed & POSIX path of (one as alias)
                end repeat
            end if
            return said
        end tell''', str(window)).splitlines()
    except PermissionError:
        raise
    except OSError as error:
        raise LookupError("that isn't a Finder window with a folder") from error
    folder = Path(found[0])
    return str(folder), [p.rstrip("/") for p in found[1:201]], sum(not e.name.startswith(".") for e in os.scandir(folder))


# ---- which apps are open --------------------------------------------------------------------------
def running(desktop) -> list[room.App]:
    """The apps that are open, the largest first, each with all the programs that it has started."""
    above, size = {}, {}
    for p in psutil.process_iter(["pid", "ppid", "memory_info"]):
        above[p.info["pid"]], size[p.info["pid"]] = p.info["ppid"], p.info["memory_info"].rss / 1e6 if p.info["memory_info"] else 0
    apps = {}
    for one in NSWorkspace.sharedWorkspace().runningApplications():
        pid = one.processIdentifier()
        if one.activationPolicy() != 0 or pid == os.getpid() or one.bundleIdentifier() in ("com.apple.finder", "com.apple.loginwindow") or above.get(pid) == os.getpid() and "--user-data-dir" in _line(pid):
            continue
        apps[pid] = room.App(room.NAMES.get(program := program_of(pid)) or one.localizedName() or program, program, 0, set())
    for pid in above:
        up, steps = pid, 0
        while up and up not in apps and steps < 20:
            up, steps = above.get(up, 0), steps + 1
        if up in apps:
            apps[up].mb += size[pid]
            apps[up].ids.add(pid)
    for handle, title in desktop.windows():
        if title != desktop.own_title and (app := apps.get(desktop._pid(handle))):
            app.windows.append((handle, title))
    return sorted(apps.values(), key=lambda a: -a.mb)


def _line(pid: int) -> str:
    try:
        return " ".join(psutil.Process(pid).cmdline())
    except psutil.Error:
        return ""


def close(desktop, app: room.App, discard: bool = False) -> str:
    """Ask the app to quit, as Command+Q does. closed, asks (whether to save) or frozen."""
    if frozen(app):
        return "frozen"
    those = [one for pid in app.ids if (one := NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)) and one.activationPolicy() == 0]
    windows = lambda: [h for h, _ in desktop.windows() if desktop._pid(h) in app.ids]
    if not any(desktop.asks_to_save(h, discard) for h in windows()):
        for one in those:
            one.terminate()
    end = time.monotonic() + room.CLOSING_SECONDS
    while time.monotonic() < end:
        if not any(psutil.pid_exists(one.processIdentifier()) for one in those):
            return "closed"
        if any(desktop.asks_to_save(h, discard) for h in windows()) and not discard:
            return "asks"
        time.sleep(0.2)
    return "asks" if windows() else "background"


def frozen(app: room.App) -> bool:
    from ApplicationServices import AXUIElementCopyAttributeValue

    return bool(app.windows) and any(AXUIElementCopyAttributeValue(ax.app(pid), "AXRole", None)[0] == ax.NO_ANSWER for pid in app.ids if NSRunningApplication.runningApplicationWithProcessIdentifier_(pid))


SHELLS = {"zsh", "bash", "sh", "fish", "login", "tmux", "screen"}


def commands(handle: int) -> list[list]:
    """The programs that were started in this terminal and still run. shortcut: in all windows of that terminal app, tell them apart by their tty if somebody waits for one of several."""
    pid = pid_of(handle)
    return [[p.pid, p.create_time()] for p in psutil.Process(pid).children(recursive=True) if p.name().lstrip("-").lower() not in SHELLS] if pid else []


def away() -> float:
    return Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateHIDSystemState, 0xFFFFFFFF)


# ---- the laptop's own switches -------------------------------------------------------------------------
BRIGHT, RADIO = "brightness {to}", "{kind} {to}"  # what the shared code sends to ask() instead of a script for Windows
PAGES = {"bluetooth": "com.apple.BluetoothSettings", "wifi": "com.apple.wifi-settings-extension", "network": "com.apple.Network-Settings.extension", "vpn": "com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension",
         "display": "com.apple.Displays-Settings.extension", "battery": "com.apple.Battery-Settings.extension", "printer": "com.apple.Print-Scan-Settings.extension", "sound": "com.apple.Sound-Settings.extension",
         "update": "com.apple.Software-Update-Settings.extension", "background": "com.apple.Wallpaper-Settings.extension", "colour": "com.apple.Appearance-Settings.extension", "startup": "com.apple.LoginItems-Settings.extension",
         "date": "com.apple.Date-Time-Settings.extension", "language": "com.apple.Localization-Settings.extension", "keyboard": "com.apple.Keyboard-Settings.extension", "mouse": "com.apple.Mouse-Settings.extension",
         "touchpad": "com.apple.Trackpad-Settings.extension", "notification": "com.apple.Notifications-Settings.extension", "storage": "com.apple.settings.Storage", "hotspot": "com.apple.Sharing-Settings.extension",
         "account": "com.apple.systempreferences.AppleIDSettings", "microphone": "com.apple.settings.PrivacySecurity.extension?Privacy_Microphone", "about": "com.apple.SystemProfiler.AboutExtension",
         "taskbar": "com.apple.Desktop-Settings.extension", "default apps": "com.apple.Desktop-Settings.extension"}
SAME_PAGE = {"wi-fi": "wifi", "internet": "wifi", "screen": "display", "night light": "display", "battery saver": "battery", "power": "battery", "sleep": "battery", "printers": "printer", "windows update": "update",
             "updates": "update", "wallpaper": "background", "color": "colour", "colours": "colour", "colors": "colour", "startup apps": "startup", "time": "date", "date and time": "date", "notifications": "notification",
             "mobile hotspot": "hotspot", "accounts": "account", "trackpad": "touchpad", "dock": "taskbar", "login items": "startup"}


def _display():
    library = ctypes.CDLL("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
    return library, ctypes.c_uint32(Quartz.CGMainDisplayID())


def _bluetooth():
    return ctypes.CDLL("/System/Library/Frameworks/IOBluetooth.framework/IOBluetooth")


def ask(what: str) -> str:
    """ "brightness $now + 20" or "WiFi Off": how it was, and how it is now."""
    kind, _, to = what.partition(" ")
    if kind == "brightness":
        library, screen = _display()
        level = ctypes.c_float()
        if library.DisplayServicesGetBrightness(screen, ctypes.byref(level)):
            raise OSError("this screen doesn't say how bright it is")
        now = round(100 * level.value)
        if to == "$null":
            return f"{now} {now}"
        step = re.fullmatch(r"\$now ([+-]) (\d+)", to)
        goal = min(100, max(1, now + int(step[1] + step[2]) if step else int(to)))
        if library.DisplayServicesSetBrightness(screen, ctypes.c_float(goal / 100)):
            raise OSError("this screen can't be changed")
        return f"{now} {goal}"
    if kind == "Bluetooth":
        library, state = _bluetooth(), lambda: "on" if _bluetooth().IOBluetoothPreferenceGetControllerPowerState() else "off"
        was = state()
        if to:
            library.IOBluetoothPreferenceSetControllerPowerState(int(to == "On"))
            desks._until(lambda: state() == to.lower(), 4)
        return f"{was} {state()}"
    ports = subprocess.run(["networksetup", "-listallhardwareports"], capture_output=True, text=True, timeout=20).stdout
    if not (port := re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\nDevice: (\w+)", ports)):
        return "none none"
    state = lambda: subprocess.run(["networksetup", "-getairportpower", port[1]], capture_output=True, text=True, timeout=20).stdout.strip().rpartition(" ")[2].lower()
    was = state()
    if to:
        subprocess.run(["networksetup", "-setairportpower", port[1], to.lower()], capture_output=True, timeout=20)
        desks._until(lambda: state() == to.lower(), 4)
    return f"{was} {state()}"


def dark(on: bool | None = None) -> bool:
    was = "Dark" in subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True, text=True, timeout=20).stdout
    if on is not None and on != was:
        script(f'tell application "System Events" to tell appearance preferences to set dark mode to {"true" if on else "false"}')
    return was


def power(what: str) -> None:
    if what == "lock":
        ctypes.CDLL("/System/Library/PrivateFrameworks/login.framework/login").SACLockScreenImmediate()
    elif what == "sleep":
        subprocess.run(["pmset", "sleepnow"], check=True, timeout=20)
    elif what == "empty recycle bin":
        script('tell application "Finder" to empty trash', seconds=120)
    else:  # the apps ask about what isn't saved
        script(f'tell application "System Events" to {"restart" if what == "restart" else "shut down"}')


def settings_page(address: str) -> None:
    subprocess.run(["open", "x-apple.systempreferences:" + address.removeprefix("ms-settings:")], check=True, timeout=20)


def country() -> str:
    found = NSLocale.currentLocale().objectForKey_("kCFLocaleCountryCodeKey") or ""
    return found if re.fullmatch("[A-Z]{2}", found) else ""


# ---- windows side by side --------------------------------------------------------------------------------
def free_area(window: int) -> tuple[int, int, int, int]:
    """The screen that this window is on, without the menu bar and the Dock. macOS counts screens from below."""
    b = info_of(window).get("kCGWindowBounds") or {"X": 0, "Y": 0, "Width": 0, "Height": 0}
    x, y, high = b["X"] + b["Width"] / 2, b["Y"] + b["Height"] / 2, NSScreen.screens()[0].frame().size.height
    areas = []
    for screen in NSScreen.screens():
        whole, free = screen.frame(), screen.visibleFrame()
        top = high - whole.origin.y - whole.size.height
        inside = whole.origin.x <= x < whole.origin.x + whole.size.width and top <= y < top + whole.size.height
        areas.append((not inside, tuple(round(v) for v in (free.origin.x, high - free.origin.y - free.size.height, free.origin.x + free.size.width, high - free.origin.y))))
    return min(areas)[1]


def _live(window: int):
    if (item := window_of(window)) is None:
        raise PermissionError("macOS doesn’t let me move that window")
    ax.put(ax.app(pid_of(window)), "AXEnhancedUserInterface", False)  # with it, windows glide to their place, and stop halfway
    return item


def where_it_was(window: int) -> tuple:
    return ax.box(_live(window))


def put_back(window: int, kept: tuple) -> None:
    ax.move(_live(window), kept)


def put_at(_desktop, window: int, place: str, area: tuple[int, int, int, int]) -> str:
    item, want = _live(window), desks.box_of(place, area)
    if ax.get(item, "AXMinimized"):
        ax.put(item, "AXMinimized", False)
        time.sleep(0.6)
    if ax.get(item, "AXFullScreen"):
        ax.put(item, "AXFullScreen", False)
        time.sleep(1.2)
    fits = lambda: all(abs(a - b) <= desks.MARGIN for a, b in zip(ax.box(item), want))
    for _ in range(3):
        ax.move(item, want)
        if desks._until(fits, 0.5):
            return ""
    now = ax.box(item)
    return "can’t be made that small" if now[2] - now[0] > want[2] - want[0] + desks.MARGIN or now[3] - now[1] > want[3] - want[1] + desks.MARGIN else "isn’t quite where it should be"


async def do_desktops(self, action: str, number: int | None = None, to: str = "", window: str = "") -> dict:
    """macOS calls them Spaces, and lets no app make them or move a window there."""
    self.acted += 1
    if action == "go" and to in ("next", "previous", "other"):
        await self.hands(hands.tap, ["ctrl", "left" if to == "previous" else "right"])
        self.did(f"went to the {to} desktop")
        return {"result": f"You’re on the {to} desktop."}
    if action == "go" and number and 1 <= int(number) <= 9:
        await self.hands(hands.tap, ["ctrl", str(int(number))])
        return {"result": f"I pressed Control and {number}. That only works if “Switch to Desktop {number}” is on in the Keyboard settings, under Mission Control. Look whether it did"}
    await self.hands(hands.tap, ["ctrl", "up"])
    return {"result": "Mission Control is open." if action == "show" else "macOS lets no app do that by itself. Mission Control is open: the plus at its upper right makes a desktop, and windows can be dragged to one. Tell them"}


# ---- projects, the browsers' profiles, starting with the Mac --------------------------------------------------
def busy(process: int) -> bool:
    try:
        return psutil.Process(process).status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def editor() -> list[str]:
    for app, command in (("Visual Studio Code", "code"), ("Cursor", "cursor")):
        for folder in (Path("/Applications"), Path.home() / "Applications"):
            if (path := folder / f"{app}.app/Contents/Resources/app/bin/{command}").exists():
                return [str(path)]
    return [found] if (found := shutil.which("code")) else []


PROFILES = {"chrome.exe": "Google/Chrome", "msedge.exe": "Microsoft Edge", "brave.exe": "BraveSoftware/Brave-Browser", "vivaldi.exe": "Vivaldi"}
SUPPORT = Path.home() / "Library/Application Support"
AGENT = Path.home() / "Library/LaunchAgents/com.jellivo.app.plist"


def starts_itself() -> bool:
    return AGENT.exists()


def start_itself(on: bool) -> None:
    import plistlib

    if not on:
        return AGENT.unlink(missing_ok=True)
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    AGENT.write_bytes(plistlib.dumps({"Label": "com.jellivo.app", "RunAtLoad": True, "ProgramArguments": ["/bin/bash", str(ROOT / "assistant/mac/app.sh"), "at-sign-in"]}))


class Softer:
    """macOS gives no app the volume of another one, so nothing becomes softer here while you talk."""

    before: dict = {}

    def __init__(self, *_):
        pass

    def down(self) -> int:
        return 0

    def up(self) -> None:
        pass


def no_excel():
    raise LookupError("on a Mac I can’t read or change the Excel program directly. Use its window like any other: click a cell and type")


def no_paint(*_):
    raise LookupError("I draw in Paint, and there is no Paint on a Mac. Say so. A drawing program in the browser is a way, by clicking and dragging there")
