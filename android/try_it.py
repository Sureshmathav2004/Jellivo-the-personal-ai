"""Does the Android app work? Taps and types in it like you would, in an emulator, with the real Jellivo at the other end.
GitHub runs this on Linux after every change, see .github/workflows/android.yml:

    xvfb-run -s "-screen 0 1600x900x24" uv run python android/try_it.py TEST.apk REAL.apk PICTURES
"""

import asyncio
import io
import json
import math
import re
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402
from Xlib.display import Display  # noqa: E402

from assistant import voice  # noqa: E402
from assistant.config import Config  # noqa: E402
from assistant.desktop import Desktop  # noqa: E402
from assistant.memory import Memory  # noqa: E402
from assistant.server import Server  # noqa: E402

APP = "com.personalai"
passed = []


def adb(*what, raw=False):
    done = subprocess.run(["adb", *what], capture_output=True, timeout=120)
    return done.stdout if raw else (done.stdout + done.stderr).decode(errors="replace")


async def shell(command, **how):
    return await asyncio.to_thread(adb, "shell", command, **how)


async def until(what, test, seconds=20):
    """Waits for something, and says so if it doesn't come."""
    end = asyncio.get_running_loop().time() + seconds
    while True:
        found = test()
        if asyncio.iscoroutine(found):
            found = await found
        if found:
            return found
        if asyncio.get_running_loop().time() > end:
            raise AssertionError(f"not seen: {what}")
        await asyncio.sleep(0.3)


async def seen():
    """Everything on the phone's screen that has words, and where it is."""
    await shell("uiautomator dump /sdcard/ui.xml")
    try:
        nodes = ET.fromstring(await shell("cat /sdcard/ui.xml", raw=True)).iter("node")
    except ET.ParseError:
        return []
    return [(f"{n.get('text')}\n{n.get('content-desc')}\n{n.get('hint') or ''}", [int(x) for x in re.findall(r"-?\d+", n.get("bounds"))], n.get("class")) for n in nodes]


async def find(words, seconds=30, kind=""):
    async def look():
        return next(((text, box) for text, box, sort in await seen() if re.search(words, text, re.I) and kind in sort), None)
    try:
        return await until(words, look, seconds)
    except AssertionError as error:
        raise AssertionError(f"{error}. On the screen: {[t.strip() for t, *_ in await seen() if t.strip()][:25]}") from None


async def tap(words, **how):
    _, (left, top, right, bottom) = await find(words, **how)
    await shell(f"input tap {(left + right) // 2} {(top + bottom) // 2}")


async def green():
    red, green_, blue = np.moveaxis(np.asarray(Image.open(io.BytesIO(await asyncio.to_thread(adb, "exec-out", "screencap", "-p", raw=True))).convert("RGB")).astype(int), 2, 0)
    down, across = np.nonzero((red < 70) & (green_ > 150) & (blue < 70))
    return (across.min(), down.min(), across.max(), down.max()) if len(down) > 10000 else None


async def fill(text):
    """Into the field for the link, instead of what is there."""
    await tap("", kind="EditText")
    await shell("input keyevent KEYCODE_MOVE_END " + "KEYCODE_DEL " * 90)
    await shell(f"input text '{text}' && input keyevent KEYCODE_ENTER")


async def main(debug, real, pictures):
    pictures.mkdir(exist_ok=True)

    async def picture(name):
        (pictures / f"{name}.png").write_bytes(await asyncio.to_thread(adb, "exec-out", "screencap", "-p", raw=True))

    def ok(what):
        passed.append(what)
        print("ok:", what, flush=True)

    # ---- the laptop: the real server. Only its Windows voice, its Chrome that listens, and Claude are stand-ins
    voice.voices = lambda: [{"id": "v", "name": "Test", "language": "en-GB"}]
    voice.sound = lambda text, which: (16000, b"".join(struct.pack("<h", int(9000 * math.sin(i / 6))) for i in range(24000)))
    data = Path(tempfile.mkdtemp())
    (data / "settings.json").write_text(json.dumps({"creature": "off", "hey": False}))
    server, got, heard = Server(Config(data), Desktop(), Memory(data / "memory.db")), [], []
    server.brain.wake = lambda: None
    ears = SimpleNamespace(push=lambda item: isinstance(item, bytes) and heard.append(item))
    server.ears.windows = lambda: [ears]
    handle = server.handle

    async def note(client, message, straight=False):
        got.append(message)
        await handle(client, message, straight)

    server.handle = note
    runner = web.AppRunner(server.app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 8787).start()
    told = lambda **what: next((m for m in got if what.items() <= m.items()), None)
    phone = lambda: next((c for c in server.clients if c.role == "phone"), None)
    adb("reverse", "tcp:8787", "tcp:8787")
    link = f"http://127.0.0.1:8787/#{server.config['phone_token']}"

    # ---- pairing
    await shell("settings put global hide_error_dialogs 1")  # a slow emulator's own home screen says that it isn't responding, on top of the app
    print(adb("install", "-r", debug))
    await shell(f"am start -W -n {APP}/.MainActivity")
    await find("Connect to your laptop", 60)
    await picture("1-pairing")
    await fill("https://example.com/")
    await find("isn.t a pairing code")
    ok("a wrong code is refused")
    await fill(link)
    await until("the phone at the laptop", phone, 60)
    await find(r"^Ready")
    assert phone().app == "android"  # what the choice between the phone apps goes by
    ok("pairs, and the page starts")

    # ---- the laptop's screen
    await until("a picture that the phone has drawn", lambda: told(t="seen"))
    display = Display()  # the laptop's empty desktop becomes green, to find it on the phone
    display.screen().root.change_attributes(background_pixel=0x00C800)
    display.screen().root.clear_area()
    display.sync()
    left, top, right, bottom = await until("the laptop's green desktop on the phone", green)
    await picture("2-screen")
    for x, y in ((0.2, 0.3), (0.8, 0.7)):
        await shell(f"input tap {round(left + (right - left) * x)} {round(top + (bottom - top) * y)}")
        await until(f"the laptop's mouse at {x}, {y}", lambda: math.dist(server.desktop.cursor(), (x, y)) < 0.03)
    ok("shows the laptop's screen, and a tap clicks at the same place there")

    await tap("Type a request", kind="Button")
    await asyncio.sleep(1)
    await shell("input text 'hello'")
    await picture("3-typing")
    await shell("input keyevent KEYCODE_ENTER")
    await until("what was typed", lambda: told(t="say", text="hello"))
    ok("sends what you type")
    await shell("input keyevent KEYCODE_ESCAPE")

    # ---- talking
    await tap("Start talking")
    await tap("While using the app")
    await until("sound from the phone", lambda: len(heard) > 25)
    ok("asks for the microphone, and sends its sound")
    await picture("4-talking")
    await until("the service that lets it talk behind the lock screen", lambda: is_talking())

    await shell("input keyevent KEYCODE_SLEEP")
    await until("a dark screen", lambda: is_asleep())
    await asyncio.sleep(6)
    heard.clear()
    await asyncio.sleep(5)
    states = [line.strip() for line in (await shell("dumpsys audio")).splitlines() if APP in line and "silenced" in line]
    print("microphone, locked:", len(heard), "packets.", states[-3:], flush=True)
    assert len(heard) > 75, f"only {len(heard)} packets in five seconds while locked"
    assert not states or "not silenced" in states[-1], states[-1]
    got.clear()
    server.speak("Hello.")
    await until("that the phone reads it out while it is locked", lambda: told(t="aloud", on=True))
    await until("the end of that", lambda: told(t="aloud", on=False))
    ok("goes on listening and speaking while the phone is locked")

    await shell("input keyevent KEYCODE_WAKEUP")
    await shell("wm dismiss-keyguard")
    await tap("Stop talking")
    await until("the end of the service", lambda: not_talking())
    ok("lets go of the microphone when you stop")

    await tap("^\\n?Settings")
    await find("Reminders on this phone")
    await picture("5-settings")

    # ---- starting again, and losing the laptop
    await shell(f"am force-stop {APP}")
    await until("the phone gone", lambda: not phone())
    await shell(f"am start -W -n {APP}/.MainActivity")
    await until("the phone back", phone)
    await find(r"^Ready")
    ok("stays paired")
    laptop = SimpleNamespace(role="laptop", aside=False, push=lambda item: None)
    await handle(laptop, {"t": "unpair"})
    await find("disconnected this phone")
    ok("goes back to pairing when the laptop disconnects it")

    # ---- the real app
    print(adb("install", "-r", real))
    await shell(f"am start -W -n {APP}/.MainActivity")
    await find("Connect to your laptop")
    await fill(link)
    await find("isn.t a pairing code")
    await fill("https://127.0.0.1:9/#abcdefghijklmnopqrstuvwxyz")
    await find("Can.t reach your laptop")
    await find("Try again")
    await picture("6-unreachable")
    ok("the real app starts, refuses a connection without encryption, and says when the laptop can't be reached")
    await tap("Scan the code")
    await asyncio.sleep(6)
    top = re.findall(r"topResumedActivity=.*", await shell("dumpsys activity activities"))
    print("after “Scan the code”:", top[:1], [t.strip() for t, *_ in await seen() if t.strip()][:6])
    await picture("7-scanner")
    await runner.cleanup()


async def is_talking():
    return "isForeground=true" in await shell(f"dumpsys activity services {APP}/.Talking")


async def not_talking():
    return not await is_talking()


async def is_asleep():
    return bool(re.search(r"mWakefulness=(Asleep|Dozing)", await shell("dumpsys power")))


async def outcome():
    try:
        await main(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
    except BaseException as error:
        Path(sys.argv[3], "at-the-end.png").write_bytes(await asyncio.to_thread(adb, "exec-out", "screencap", "-p", raw=True))
        crash = [line for line in adb("logcat", "-d", "-s", "AndroidRuntime:E", "chromium:E").splitlines() if "E " in line][-12:]
        print("::error::" + "%0A".join([f"{type(error).__name__}: {error}", *crash]).replace("\n", "%0A")[:3500])
        raise
    finally:
        print("::notice::" + "%0A".join(f"ok: {p}" for p in passed))


asyncio.run(outcome())
