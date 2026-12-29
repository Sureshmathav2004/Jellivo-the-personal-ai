"""Start the assistant: `python -m assistant`."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Callable

import aiohttp
import psutil
from aiohttp import web

if sys.platform == "darwin":  # before anything takes something from the shared code
    from . import mac

    mac.install()

from .config import Config
from .desktop import WINDOWS, Desktop
from .memory import Memory
from .server import Server
from .steady import hold, tell_crashes


# The first line keeps Chrome small in memory. The second keeps it awake when other windows cover it, else it reacts up to a second late.
LEAN = ["--autoplay-policy=no-user-gesture-required", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-component-update",
        "--disable-background-networking", "--renderer-process-limit=1", "--in-process-gpu", "--disable-gpu",
        "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding"]

TAKEN = ("Another program, or a second copy of {name} from another folder, already uses the number {port} that {name} needs. "
         "Close it or restart the laptop, then start {name} again. Or write another number behind \"port\" in {path}, such as 8791.")

OWN_BROWSERS = {"chrome.exe", "msedge.exe", "chrome"}


def installed(path: str) -> str | None:
    roots = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")]
    return next((str(p) for r in roots if r and (p := Path(r) / path).exists()), None)


def chrome() -> str | None:
    return installed("Google/Chrome/Application/chrome.exe") or shutil.which("google-chrome")


def open_ears(url: str, data: Path, profile: str = "ears") -> subprocess.Popen | None:
    """A Chrome without a window that only listens, for the iPhone or to a video. It opens nothing but this server's own page, so it may always use sound."""
    if not (browser := chrome()):
        return None
    return subprocess.Popen([browser, "--headless=new", "--mute-audio", f"--user-data-dir={data / profile}", "--disable-sync", "--use-fake-ui-for-media-stream", *LEAN, url],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_window(url: str, data: Path, hidden: bool = False) -> subprocess.Popen | None:
    """A small app window of its own. Closing it frees nearly all of its memory. hidden: Windows doesn't show it, see aside.py.

    Chrome comes first: a new Edge profile signs in to your Microsoft account and starts syncing by itself.
    Edge therefore only gets a private window, where Windows doesn't sign it in.
    """
    browser, extra, how = chrome(), ["--disable-sync"], None
    if hidden:
        if not browser or not WINDOWS:
            return None
        how = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=subprocess.SW_HIDE)
    if not browser:
        browser, extra = installed("Microsoft/Edge/Application/msedge.exe"), ["--inprivate"]
    if not browser:
        webbrowser.open(url)
        return None
    return subprocess.Popen([browser, f"--app={url}", f"--user-data-dir={data / 'window'}", "--window-size=420,760", *extra, *LEAN], startupinfo=how)


def own_windows(data: Path) -> list[psutil.Process]:
    """The browser behind Jellivo's window, if it runs. Your own Chrome uses another folder, so it is never meant."""
    folder, found = f"--user-data-dir={data / 'window'}", []
    for process in psutil.process_iter(["name"]):
        try:
            if (process.info["name"] or "").lower() in OWN_BROWSERS and folder in (line := process.cmdline()) and not any(a.startswith("--type=") for a in line):
                found.append(process)
        except psutil.Error:
            pass
    return found


def close_window(data: Path, patience: float = 3) -> None:
    """After "Quit" its page closes itself, but not if it was still loading or had lost its connection. Then it would stay and keep its memory."""
    _, there = psutil.wait_procs(own_windows(data), patience)
    if there and WINDOWS:
        import ctypes
        from ctypes import wintypes

        user32, ids = ctypes.windll.user32, {p.pid for p in there}

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
            if pid.value in ids:
                user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, None, None)  # WM_CLOSE, as the X does
            return True

        user32.EnumWindows(visit, 0)
        _, there = psutil.wait_procs(there, patience)
    for process in there:
        try:
            process.terminate()
        except psutil.Error:
            pass


def reserve(shortcut: str, pressed: Callable[[], None]) -> bool:
    """Reserve the shortcut with Windows: no other app reacts to it then. False if one has it already."""
    import ctypes
    from ctypes import wintypes

    from pynput.keyboard import HotKey, Key

    from .backstage import key_code

    user32, keys = ctypes.windll.user32, HotKey.parse(shortcut)
    held = {Key.alt: 1, Key.ctrl: 2, Key.shift: 4, Key.cmd: 8}
    last = next(k for k in keys if k not in held)
    code = last.vk or key_code(last.char)
    ready, taken = threading.Event(), []

    def wait():  # Windows reports the shortcut to the thread that reserved it
        no_repeat, hotkey_pressed = 0x4000, 0x0312
        if not user32.RegisterHotKey(None, 1, sum(held.get(k, 0) for k in keys) | no_repeat, code):
            taken.append(True)
        ready.set()
        message = wintypes.MSG()
        while not taken and user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == hotkey_pressed:
                pressed()

    threading.Thread(target=wait, daemon=True).start()
    ready.wait()
    return not taken


def listen_for_keys(server: Server, loop: asyncio.AbstractEventLoop) -> None:
    from pynput import keyboard, mouse

    last_esc, start, alt = [0.0], [None], [False]

    def toggle_voice():
        if time.monotonic() - server.desktop.last_keys < 0.3:
            return  # the AI pressed these keys, not you
        loop.call_soon_threadsafe(server.talk)

    if WINDOWS:
        server.shortcut_free = reserve(server.config["hotkey"], toggle_voice)
        hotkey = None
    else:
        hotkey = keyboard.HotKey(keyboard.HotKey.parse(server.config["hotkey"]), toggle_voice)

    def on_press(key, injected=False):
        if injected:
            return
        alt[0] = alt[0] or key in (keyboard.Key.alt, keyboard.Key.alt_l)
        server.desktop.you_did(leaving=key in (keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r) or alt[0] and key in (keyboard.Key.tab, keyboard.Key.esc))
        if key == keyboard.Key.esc:
            now = time.monotonic()
            if now - last_esc[0] < 0.6:
                loop.call_soon_threadsafe(server.brain.stop)
            last_esc[0] = now
        if hotkey:
            hotkey.press(listener.canonical(key))

    def on_release(key, injected=False):
        if key in (keyboard.Key.alt, keyboard.Key.alt_l):
            alt[0] = False
        if hotkey and not injected:
            hotkey.release(listener.canonical(key))

    def on_move(x, y, injected=False):
        if not injected and (creature := server.desktop.creature):
            creature.mouse_at(x, y)
        # You grabbed the mouse while the AI was using it: it lets go.
        busy = (server.brain.working or getattr(server.brain, "lending", 0)) and server.desktop.in_your_way
        if injected or not busy:
            start[0] = None
            return
        start[0] = start[0] or (x, y)
        if abs(x - start[0][0]) + abs(y - start[0][1]) > 60:
            start[0] = None
            loop.call_soon_threadsafe(server.brain.stop)

    def on_click(x, y, button, pressed, injected=False):
        if not injected:
            server.desktop.you_did((x, y))

    listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    listener.start()
    if WINDOWS:  # only Windows reports which movements are really yours
        mouse.Listener(on_move=on_move, on_click=on_click).start()


def quiet_goodbyes(loop: asyncio.AbstractEventLoop, context: dict) -> None:
    """A window that closes drops its connection. On Windows that would print a long error."""
    if not isinstance(context.get("exception"), ConnectionResetError):
        loop.default_exception_handler(context)


async def know_the_apps(desktop: Desktop, after: float = 15) -> None:
    """Ask once for the names of the installed apps, when the start is over. Until they are known, "the calculator, quick" sounds like some other talk."""
    await asyncio.sleep(after)
    try:
        await asyncio.to_thread(desktop.apps)
    except Exception as error:  # it asks again when you open one
        print("apps:", type(error).__name__)


async def main() -> None:
    hold()
    tell_crashes()
    asyncio.get_running_loop().set_exception_handler(quiet_goodbyes)
    config = Config()
    memory = Memory(config.data / "memory.db")
    memory.first_modes()
    server = Server(config, Desktop(), memory)
    runner = web.AppRunner(server.app)
    await runner.setup()
    url = f"http://127.0.0.1:{config['port']}/#{config['laptop_token']}"
    try:
        await web.TCPSite(runner, "127.0.0.1", config["port"]).start()
    except OSError:
        print("Already running: opening its window.")
        # Not a second one: the shortcut would then stop one window and start the other.
        if WINDOWS:
            import ctypes

            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # you clicked this one, so only this one may let the other come to the front
        try:
            async with aiohttp.ClientSession() as http, http.post(url.partition("#")[0] + "open", data=config["laptop_token"], timeout=aiohttp.ClientTimeout(5)) as answer:
                somebody_else = answer.status != 204
        except aiohttp.ClientError:
            somebody_else = True  # it doesn't speak like a web page, or Windows keeps this number for itself
        except asyncio.TimeoutError:
            somebody_else = False
            open_window(url, config.data)
        await runner.cleanup()
        if somebody_else:
            raise RuntimeError(TAKEN.format(name=config["name"], port=config["port"], path=config.path))
        return
    url = f"{url.partition('#')[0]}#{config.renew_window_key()}"
    server.ears.open_hidden = lambda: open_ears(f"http://127.0.0.1:{config['port']}/ears.html#{config['laptop_token']}", config.data)
    server.lecture.open_hidden = lambda: open_ears(f"http://127.0.0.1:{config['port']}/ears.html#{config['laptop_token']}&lecture", config.data, "lecture")
    server.aside.open_hidden = lambda: open_window(url + "&talk&aside", config.data, hidden=True)
    server.open_window = lambda talk=False: open_window(url + "&talk" * talk, config.data)
    listen_for_keys(server, asyncio.get_running_loop())
    if "--no-window" not in sys.argv:
        open_window(url, config.data)
    keys = re.sub(r"[<>]", "", config["hotkey"]).replace("+", " + ")
    print(f"{config['name']} is running. “Quit” in its Settings stops it.")
    if server.shortcut_free:
        print(f"You can close the small window to save memory: click the jellyfish or press {keys}, and talk.")
    else:
        print(f"Another app already uses {keys}. Choose other keys under hotkey in {config.path}, then start me again.")
    knowing = asyncio.create_task(know_the_apps(server.brain.desktop))
    await server.quit.wait()
    knowing.cancel()
    await runner.cleanup()
    await asyncio.to_thread(close_window, config.data)


if sys.platform == "darwin":  # a Mac's own way for some of the above
    from .mac import start

    WINDOWS, LEAN = False, [option for option in LEAN if "gpu" not in option]
    OWN_BROWSERS |= {"google chrome", "microsoft edge"}
    chrome, listen_for_keys = start.chrome, start.listen_for_keys

    def open_window(url: str, data: Path, hidden: bool = False) -> subprocess.Popen | None:
        return start.open_window(url, data, hidden, own_windows(data), LEAN)


if __name__ == "__main__":
    try:
        start.run(main) if sys.platform == "darwin" else asyncio.run(main())
    except KeyboardInterrupt:
        pass
