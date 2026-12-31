"""Which apps take how much memory, and closing the ones you choose. An app is asked to close, as with its own X, so it can still offer to save."""

from __future__ import annotations

import ctypes
import os
import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Callable

from .desktop import BROWSERS, TERMINALS, Desktop, plain

SMALL_MB, WORTH_MB = 30, 150  # below that an app isn't worth closing, with a window and without
CLOSING_SECONDS = 8  # how long an app may take to go
AGAIN_SECONDS = 2  # after so long without a question, an app that should close without saving is told once more
GOES_ON_SECONDS = 1.5  # an app without a window that is still there after this goes on in the background, such as Chrome
ASKS_SECONDS = 0.4  # how often to look whether it asks to save
NAMES = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "code.exe": "VS Code", "devenv.exe": "Visual Studio", "claude.exe": "Claude",
         "whatsapp.exe": "WhatsApp", "whatsapp.root.exe": "WhatsApp", "winword.exe": "Word", "excel.exe": "Excel", "powerpnt.exe": "PowerPoint",
         "outlook.exe": "Outlook", "olk.exe": "Outlook", "ms-teams.exe": "Teams", "spotify.exe": "Spotify", "discord.exe": "Discord", "slack.exe": "Slack",
         "steam.exe": "Steam", "onedrive.exe": "OneDrive", "notepad.exe": "Notepad", "mspaint.exe": "Paint", "calculatorapp.exe": "Calculator", "photos.exe": "Photos", "snippingtool.exe": "Snipping Tool", "taskmgr.exe": "Task Manager", "windowsterminal.exe": "the terminal", "cursor.exe": "Cursor", "zoom.exe": "Zoom"}
# Windows itself, and what protects it. None of these is an app that you could close.
WINDOWS_OWN = re.compile(r"(?:system|registry|secure system|memory compression|memcompression|smss|csrss|wininit|winlogon|services|lsass|lsaiso|svchost|dwm|fontdrvhost|explorer|"
                         r"sihost|taskhostw|ctfmon|conhost|runtimebroker|applicationframehost|searchhost|searchindexer|startmenuexperiencehost|shellexperiencehost|"
                         r"shellhost|textinputhost|securityhealth\w*|msmpeng|mpdefendercoreservice|nissrv|smartscreen|spoolsv|audiodg|wmiprvse|dllhost|wudfhost|lockapp|"
                         r"systemsettings|widgets|widgetservice|useroobebroker|aggregatorhost|backgroundtaskhost|userinit|phoneexperiencehost|crossdeviceservice)(?:\.exe)?|", re.I)


@dataclass
class Process:
    id: int
    parent: int
    began: int
    name: str
    mb: float


@dataclass
class App:
    name: str
    program: str
    mb: float
    ids: set[int]
    windows: list[tuple[int, str]] = field(default_factory=list)


def processes() -> dict[int, Process]:
    """All of them in one look, with the memory that is theirs alone, as in the Task Manager. Asking each one would take seconds."""
    ask, size = ctypes.windll.ntdll.NtQuerySystemInformation, ctypes.c_ulong(1 << 20)
    ask.restype = ctypes.c_ulong
    while True:
        room = ctypes.create_string_buffer(size.value)
        state = ask(5, room, size, ctypes.byref(size))  # SystemProcessInformation
        if state != 0xC0000004:  # it needs more room
            break
        size.value += 1 << 16
    if state:
        raise OSError(f"Windows didn't list the programs ({state:#x})")
    found, at, start = {}, 0, ctypes.addressof(room)
    number = lambda kind, place: kind.from_address(start + at + place).value
    while True:
        letters, name = number(ctypes.c_ushort, 0x38), number(ctypes.c_void_p, 0x40)
        one = Process(number(ctypes.c_size_t, 0x50), number(ctypes.c_size_t, 0x58), number(ctypes.c_longlong, 0x20),
                      ctypes.wstring_at(name, letters // 2).lower() if name else "", number(ctypes.c_longlong, 0x08) / 1e6)
        found[one.id] = one
        if not (further := number(ctypes.c_ulong, 0)):
            return found
        at += further


def families(all_of_them: dict[int, Process], showing: set[int], ours: Callable[[Process], bool]) -> dict[int, App]:
    """The programs that belong together, by the first of them, without the assistant's own. Chrome alone is dozens.

    showing: those with a window. One that another app has started, such as Chrome for a link in a chat, is an app all the same.
    """
    def above(p: Process) -> Process | None:
        parent = all_of_them.get(p.parent)
        return parent if parent and parent.id != p.id and parent.began <= p.began else None  # numbers are used again

    def head(p: Process) -> Process | None:
        shows = p.id in showing
        while not ours(p):
            parent = above(p)
            if not parent or WINDOWS_OWN.fullmatch(parent.name) or shows and parent.name != p.name:
                return p
            shows, p = shows and parent.name == p.name or parent.id in showing, parent
        return None

    apps: dict[int, App] = {}
    for p in all_of_them.values():
        if not WINDOWS_OWN.fullmatch(p.name) and (first := head(p)):
            app = apps.setdefault(first.id, App("", first.name, 0, set()))
            app.mb += p.mb
            app.ids.add(p.id)
    return apps


def own(p: Process) -> bool:
    """The assistant itself, or its own small Chrome window."""
    import psutil

    me = os.getpid()
    if p.id == me or p.id == os.getppid() and "python" in p.name:
        return True
    try:
        return p.parent == me and "--user-data-dir" in " ".join(psutil.Process(p.id).cmdline())  # it opens your pages without that
    except psutil.Error:
        return False


def owner(handle: int) -> int:
    """The program that a window belongs to. A store app's window is Windows' own, with the app inside."""
    from ctypes import wintypes

    user32, pid, inside = ctypes.windll.user32, wintypes.DWORD(), []
    user32.GetWindowThreadProcessId(ctypes.c_void_p(handle), ctypes.byref(pid))
    frame = pid.value

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(child, _):
        user32.GetWindowThreadProcessId(ctypes.c_void_p(child), ctypes.byref(pid))
        if pid.value != frame:
            inside.append(pid.value)
        return not inside

    kind = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(ctypes.c_void_p(handle), kind, 64)
    if kind.value == "ApplicationFrameWindow":
        user32.EnumChildWindows(ctypes.c_void_p(handle), visit, 0)
    return inside[0] if inside else frame


def described(process: int, program: str) -> str:
    """What an app calls itself."""
    if program in NAMES:
        return NAMES[program]
    try:
        import psutil

        version, path = ctypes.windll.version, psutil.Process(process).exe()
        data = ctypes.create_string_buffer(version.GetFileVersionInfoSizeW(path, None))
        version.GetFileVersionInfoW(path, 0, len(data), data)
        found, size = ctypes.c_void_p(), ctypes.c_uint()
        version.VerQueryValueW(data, r"\VarFileInfo\Translation", ctypes.byref(found), ctypes.byref(size))
        language, letters = (ctypes.c_ushort * 2).from_address(found.value)
        version.VerQueryValueW(data, rf"\StringFileInfo\{language:04x}{letters:04x}\FileDescription", ctypes.byref(found), ctypes.byref(size))
        if name := ctypes.wstring_at(found.value, size.value).strip("\0 ") if size.value else "":
            return name[:40]
    except Exception:
        pass
    return program.removesuffix(".exe").capitalize()


def running(desktop: Desktop) -> list[App]:
    """The apps that are open, the largest first."""
    windows = [(handle, title, owner(handle)) for handle, title in desktop.windows() if title != desktop.own_title]
    apps = families(processes(), {number for *_, number in windows}, own)
    whose = {number: app for app in apps.values() for number in app.ids}
    for handle, title, number in windows:
        if app := whose.get(number):
            app.windows.append((handle, title))
    together: dict[str, App] = {}
    for first, app in apps.items():
        app.name = described(first, app.program)
        if one := together.get(app.name):  # Teams and Office start several of the same
            one.mb, one.ids, one.windows = one.mb + app.mb, one.ids | app.ids, one.windows + app.windows
        else:
            together[app.name] = app
    return sorted(together.values(), key=lambda a: -a.mb)


AROUND = re.compile(r"^(?:google|microsoft|mozilla) (?=chrome|edge|firefox)|(?<=\S) (?:browser|window|windows|app)$")  # "the Google Chrome window" is Chrome


def called(name: str, apps: list[App], strictly: bool = False) -> App | None:
    """The app that somebody means by this name. strictly: only by its own name, not by what is open in it."""
    want = AROUND.sub("", plain(name.removeprefix("the "))) or plain(name)
    fits = [a for a in apps if plain(a.name.removeprefix("the ")) == want or plain(a.program.removesuffix(".exe")) == want]
    fits = fits or [a for a in apps if f" {want} " in f" {plain(a.name)} " or not strictly and f" {plain(a.name)} " in f" {want} "]
    fits = fits or [a for a in apps if a.program not in BROWSERS and any(re.search(rf"[-–—] {re.escape(want)}$", t.lower()) for _, t in a.windows)]  # "Untitled - Paint"
    if strictly:
        return next((a for a in fits if a.windows), None)
    fits = fits or [a for a in apps if any(want in plain(t) for _, t in a.windows)]
    if not fits:
        near = max(apps, key=lambda a: SequenceMatcher(None, want, plain(a.name)).ratio(), default=None)
        fits = [near] if near and SequenceMatcher(None, want, plain(near.name)).ratio() > 0.75 else []
    return next((a for a in fits if a.windows), fits[0] if fits else None)


def close(desktop: Desktop, app: App, discard: bool = False) -> str:
    """Ask its windows to close. Says what became of it: closed, asks (whether to save), background (it goes on without a window) or frozen.
    discard: you have said that nothing has to be saved."""
    user32 = ctypes.windll.user32
    if frozen(app):
        return "frozen"

    def question(handle: int) -> bool:
        try:
            return desktop.asks_to_save(handle, discard)
        except Exception as error:  # it went away while it was looked at
            print("closing:", type(error).__name__)
            return False
    told = {}
    for handle, _ in app.windows:
        if not question(handle):  # Paint takes its question back when it is told to close once more
            user32.PostMessageW(ctypes.c_void_p(handle), 0x0010, None, None)  # WM_CLOSE
        told[handle] = time.monotonic()
    showing = lambda: [h for h, _ in app.windows if user32.IsWindow(ctypes.c_void_p(h)) and user32.IsWindowVisible(ctypes.c_void_p(h))]
    began = time.monotonic()
    end, look = began + CLOSING_SECONDS, began + ASKS_SECONDS
    unseen = 0.0  # since when none of its windows shows
    while time.monotonic() < end:
        if not showing():
            if not any(number in app.ids and p.mb > 5 for number, p in processes().items()):
                return "closed"
            unseen = unseen or time.monotonic()
            if time.monotonic() - unseen > GOES_ON_SECONDS:
                return "background"
        if time.monotonic() > look and (left := showing()):
            for handle in left:
                if question(handle):
                    if not discard:
                        return "asks"
                    told[handle] = time.monotonic()
                elif discard and time.monotonic() - told[handle] > AGAIN_SECONDS:  # the question was taken back
                    user32.PostMessageW(ctypes.c_void_p(handle), 0x0010, None, None)
                    told[handle] = time.monotonic()
            look = time.monotonic() + ASKS_SECONDS
        time.sleep(0.1)
    return "asks" if showing() else "background"


def frozen(app: App) -> bool:
    """None of its windows answers any more. Windows itself says so after five seconds."""
    return bool(app.windows) and all(ctypes.windll.user32.IsHungAppWindow(ctypes.c_void_p(h)) for h, _ in app.windows)


def end(app: App) -> None:
    """Without asking it. What isn't saved is lost, so this takes a tap on Allow."""
    import psutil

    for number in app.ids:
        try:
            psutil.Process(number).terminate()
        except psutil.Error:
            pass


def is_terminal(app: App) -> bool:
    return app.program in TERMINALS
