"""How Jellivo starts and ends on a Mac, its own window, and your keys and mouse."""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

import objc
import Quartz
from AppKit import NSApplication, NSEvent, NSRunningApplication
from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt
from Foundation import NSProcessInfo
from PyObjCTools import AppHelper

from . import hands
from .desktop import ACTIVE, corners, listed

BROWSERS = ["Google Chrome.app/Contents/MacOS/Google Chrome", "Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
HIDE_SECONDS, LOOK_SECONDS = 20, 2
_hidden: list[tuple[int, threading.Event]] = []  # Chrome without a window that you see, and what is set once you may see it


def _browser(name: str) -> str | None:
    return next((str(p) for folder in (Path("/Applications"), Path.home() / "Applications") if (p := folder / name).exists()), None)


def chrome() -> str | None:
    return _browser(BROWSERS[0])


def _has_window(pid: int) -> bool:
    """Also one that is hidden."""
    return any(w["kCGWindowOwnerPID"] == pid and not w.get("kCGWindowLayer") and corners(w)[2] - corners(w)[0] > 100 and corners(w)[3] - corners(w)[1] > 100 for w in listed(Quartz.kCGWindowListOptionAll))


def open_window(url: str, data: Path, hidden: bool, before: list, options: list[str]) -> subprocess.Popen | None:
    """A small app window of its own. hidden: you see nothing of it, and it only listens. before: Chrome from the last time."""
    for old in before:  # on a Mac, Chrome stays when its last window is closed
        if not _has_window(old.pid):
            old.terminate()
            old.wait(5)
    if not (browser := chrome() or (None if hidden else _browser(BROWSERS[1]))):
        None if hidden else webbrowser.open(url)
        return None
    process = subprocess.Popen([browser, f"--app={url}", f"--user-data-dir={data / 'window'}", "--window-size=420,760", *(["--disable-sync"] if browser == chrome() else ["--inprivate"]), *options],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    seen = threading.Event()
    if hidden:
        _hidden[:] = [(process.pid, seen)]
        threading.Thread(target=_keep_hidden, args=(process.pid, seen), daemon=True).start()
    threading.Thread(target=_end_with_its_window, args=(process,), daemon=True).start()
    return process


def _keep_hidden(pid: int, seen: threading.Event) -> None:
    end = time.monotonic() + HIDE_SECONDS
    while time.monotonic() < end and not seen.wait(0.05):
        with objc.autorelease_pool():
            if (one := NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)) and not one.isHidden():
                one.hide()


def _end_with_its_window(process: subprocess.Popen) -> None:
    """Closing the window gives its memory back, as on Windows."""
    had = gone = 0
    while process.poll() is None:
        time.sleep(LOOK_SECONDS)
        with objc.autorelease_pool():
            there = _has_window(process.pid)
        had, gone = had or there, 0 if there else gone + 1
        if had and gone > 1:
            process.terminate()


def reveal(_title: str) -> bool:
    """Show the hidden window, in front."""
    for pid, seen in _hidden:
        seen.set()
        if one := NSRunningApplication.runningApplicationWithProcessIdentifier_(pid):
            one.unhide()
            return bool(one.activateWithOptions_(ACTIVE))
    return False


# ---- your keys and your mouse -----------------------------------------------------------
def listen_for_keys(server, loop: asyncio.AbstractEventLoop) -> None:
    """Hears the shortcut, Esc twice, and when you take the mouse back. macOS wants you to allow that, so it tries until you have."""
    *held, last = server.config["hotkey"].replace("<", "").replace(">", "").split("+")
    code, flags = hands.CODES.get(last), sum(hands.HELD[h.partition("_")[0]][0] for h in held)
    every = sum(flag for flag, _ in hands.HELD.values())
    last_esc, start, me = [0.0], [None], os.getpid()
    server.shortcut_free = code is not None

    def key(event) -> None:
        pressed, now_held = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode), Quartz.CGEventGetFlags(event)
        command = now_held & Quartz.kCGEventFlagMaskCommand
        server.desktop.you_did(leaving=bool(command) and pressed in (hands.CODES["tab"], hands.CODES["space"]))
        if pressed == hands.CODES["esc"]:
            now = time.monotonic()
            if now - last_esc[0] < 0.6:
                loop.call_soon_threadsafe(server.brain.stop)
            last_esc[0] = now
        if pressed == code and now_held & every == flags and not Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventAutorepeat):
            loop.call_soon_threadsafe(server.talk)

    def moved(x: float, y: float) -> None:
        if creature := server.desktop.creature:
            creature.mouse_at(x, y)
        if not ((server.brain.working or getattr(server.brain, "lending", 0)) and server.desktop.in_your_way):
            start[0] = None
            return
        start[0] = start[0] or (x, y)
        if abs(x - start[0][0]) + abs(y - start[0][1]) > 60:  # you grabbed the mouse while the AI was using it: it lets go
            start[0] = None
            loop.call_soon_threadsafe(server.brain.stop)

    def heard(_proxy, kind, event, _):
        try:
            if kind in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
                Quartz.CGEventTapEnable(tap[0], True)
            elif Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUnixProcessID) == me:
                start[0] = None
            elif kind == Quartz.kCGEventKeyDown:
                key(event)
            else:
                at = Quartz.CGEventGetLocation(event)
                moved(at.x, at.y) if kind == Quartz.kCGEventMouseMoved else server.desktop.you_did((int(at.x), int(at.y)))
        except Exception as error:
            print("keys:", type(error).__name__, error)
        return event

    tap = [None]

    def wait() -> None:
        what = sum(1 << k for k in (Quartz.kCGEventKeyDown, Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown))
        while not tap[0]:
            tap[0] = Quartz.CGEventTapCreate(Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap, Quartz.kCGEventTapOptionListenOnly, what, heard, None)
            time.sleep(0 if tap[0] else 3)
        here = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(here, Quartz.CFMachPortCreateRunLoopSource(None, tap[0], 0), Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(tap[0], True)
        Quartz.CFRunLoopRun()

    threading.Thread(target=wait, name="keys", daemon=True).start()


# ---- the program itself --------------------------------------------------------------------
def permissions() -> list[str]:
    """What you still have to allow. macOS shows its own question for each, once."""
    missing = []
    if not AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True}):
        missing.append("Accessibility")
    if not Quartz.CGPreflightScreenCaptureAccess():
        Quartz.CGRequestScreenCaptureAccess()
        missing.append("Screen & System Audio Recording")
    if not Quartz.CGPreflightListenEventAccess():
        Quartz.CGRequestListenEventAccess()
        missing.append("Input Monitoring")
    return missing


def run(main) -> None:
    """macOS wants windows and clicks in the main thread, so Jellivo itself runs in another."""
    app, trouble = NSApplication.sharedApplication(), []
    app.setActivationPolicy_(1)  # not in the Dock
    awake = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(0x00FFFFFF & ~(1 << 20), "listens for its name")  # else macOS slows it down
    hands.learn_keys()
    if missing := permissions():
        print(f"In System Settings, Privacy & Security, switch me on under: {', '.join(missing)}. Then start me again.")

    def stop() -> None:
        app.stop_(None)
        app.postEvent_atStart_(NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(15, (0, 0), 0, 0, 0, None, 0, 0, 0), True)  # it only stops after an event

    def work() -> None:
        try:
            asyncio.run(main())
        except BaseException as error:
            trouble.append(error)
        finally:
            AppHelper.callAfter(stop)

    threading.Thread(target=work, name="jellivo").start()
    app.run()
    del awake
    if trouble:
        raise trouble[0]
