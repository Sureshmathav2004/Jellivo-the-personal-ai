"""Uses a real Mac: opens apps, reads, clicks, types and looks what came of it. GitHub runs it, see .github/workflows/mac.yml. It clicks around on the screen, so don't run it on a Mac that you work on."""

import asyncio
import faulthandler
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())
OUT.mkdir(parents=True, exist_ok=True)
faulthandler.enable()

from assistant import mac  # noqa: E402

mac.install()

from assistant import copied, desks, desktop, files, meetings, notice, pad, pc, reading, room, sound, voice  # noqa: E402
from assistant.mac import hands, parts, start  # noqa: E402

PAGE = """<title>A page</title><h1>Fruit</h1><input aria-label="Your name"><input type=checkbox id=c onchange="document.title='A page '+(this.checked?'on':'off')"><label for=c>I agree</label><input type=password aria-label="Secret">
<button onclick="document.title='Pressed'">Press me</button><a href="#there">A link</a><h3><a href="#video">Paris at night 4 minutes</a></h3><div style="height:3000px"></div><button onclick="document.title='Far away'">Far down</button>"""
checks, failed, worked = [], [], []


def check(job):
    checks.append(job)
    return job


def until(what, seconds: float = 8):
    end = time.monotonic() + seconds
    while not (found := what()) and time.monotonic() < end:
        time.sleep(0.1)
    return found


def shot(name: str) -> None:
    subprocess.run(["screencapture", "-x", str(OUT / f"{name}.png")])


def named(d, name: str, words: bool = False):
    return next((e for e in d.read_controls(words) if e.name == name), None)


@check
def opens_an_app_and_types(d):
    d.open_app("Notepad")
    assert until(lambda: d.in_front().process == "notepad.exe"), d.in_front()
    d.press("ctrl+n")
    assert until(lambda: d.focused().get("text_field")), d.focused()
    d.type("Hello world 😀 €\nThe second line")
    assert until(lambda: d.focused()["value"] == "Hello world 😀 €\nThe second line"), d.focused()
    assert d.before_cursor() == "Hello world 😀 €\nThe second line", d.before_cursor()
    shot("typed")


@check
def reads_controls_and_words(d):
    there = d.read_controls()
    print("   ", [(e.kind, e.name) for e in there][:40])
    assert any(e.kind == "MenuItem" and e.name == "File" for e in there) and any(e.kind == "Button" and e.name == "Close" for e in there)
    said = " ".join(text for text, _ in reading.read_words(d.picture()))
    assert "second line" in said, said[:300]


@check
def copies_and_pastes(d):
    before = copied.number()
    d.press("ctrl+a")
    d.press("ctrl+c")
    assert until(lambda: copied.number() != before)
    assert copied.read() == "Hello world 😀 €\nThe second line", copied.read()
    copied.put("Pasted €")
    d.press("ctrl+v")
    assert until(lambda: d.focused()["value"] == "Pasted €"), d.focused()
    d.press("ctrl+z")


@check
def opens_a_menu(d):
    item = named(d, "Format")
    d.click(*item.center, target=item)
    found = until(lambda: named(d, "Font"))
    shot("menu")
    assert found, [(e.kind, e.name) for e in d.elements.values()][:40]
    d.press("esc")
    assert until(lambda: not named(d, "Font"))


@check
def clicks_with_the_mouse(d):
    left, top, right, bottom = d._box(d.window().handle)
    word = until(lambda: next((box for text, box in reading.read_words(d.picture()) if "second" in text), None))
    d.click((word[0] + word[2]) // 2, (word[1] + word[3]) // 2, count=2, mouse=True)
    before = copied.number()
    d.press("ctrl+c")
    assert until(lambda: copied.number() != before) and copied.read().strip() in ("The", "second", "line"), copied.read()


@check
def puts_windows_in_their_place(d):
    window = d.window().handle
    area, was = desks.free_area(window), desks.where_it_was(window)
    for place in ("left", "top right", "full"):
        assert not (said := desks.put(d, window, place, area)), (place, said, d._box(window), desks.box_of(place, area))
    desks.put_back(window, was)
    d.minimize(window, "it")
    assert d.minimised(window) and window in [h for h, _ in d.windows()] and d.still_open(window)
    d._to_front(window, "it")
    assert d.in_front().handle == window and not d.minimised(window)


@check
def closes_without_saving(d):
    window = d.window().handle
    assert not d.close_window(window)
    assert until(lambda: d.asks_to_save(window))
    shot("asks")
    assert d.asks_to_save(window, discard=True) and until(lambda: not d.still_open(window))


@check
def uses_a_web_page(d):
    folder = Path(tempfile.mkdtemp())
    (folder / "page.html").write_text(PAGE)
    browser = subprocess.Popen([start.chrome(), "--no-first-run", "--no-default-browser-check", f"--user-data-dir={folder / 'profile'}", "--new-window", (folder / "page.html").as_uri()], stderr=subprocess.DEVNULL)
    try:
        assert until(lambda: d.in_front().process == "chrome.exe" and "A page" in d.in_front().title, 40), d.windows()
        assert until(lambda: named(d, "Press me"), 20), [(e.kind, e.name) for e in d.elements.values()]
        print("   ", [(e.kind, e.name) for e in d.elements.values()][:30])
        assert d.address().endswith("page.html"), d.address()
        field = named(d, "Your name")
        d.click(*field.center, target=field)
        assert until(lambda: d.has_cursor(named(d, "Your name"))), d.focused()
        left, top, right, _ = d._box(d.window().handle)
        assert d.closes_window(left + 14, top + 14) and not d.closes_window(right - 14, top + 14)
        assert named(d, "Paris at night 4 minutes").kind == "Hyperlink", [(e.kind, e.name) for e in d.elements.values()]
        name = "Héllo wörld, Zoë Ñandú 😀"  # here, because TextEdit corrects the spelling of what is typed
        d.type(name)
        assert until(lambda: d.value_of(named(d, "Your name")) == name), d.focused()
        before = copied.number()
        d.press("ctrl+a")
        d.press("ctrl+c")
        assert until(lambda: copied.number() != before) and copied.read() == name, copied.read()
        before = d.pressed
        assert d.ticked(named(d, "I agree")) is False, "it has to know this before it clicks"
        for turn in range(6):
            d.own_pointer, on = turn > 2, turn % 2 == 0  # with the mouse, then without
            box = named(d, "I agree")
            d.click(*box.center, target=box)
            assert until(lambda: ("A page on" if on else "A page off") in d.window().title), (turn, d.window().title)
            assert until(lambda: d.ticked(named(d, "I agree")) is on), (turn, d.ticked(named(d, "I agree")))
        assert d.pressed == before + 3, d.pressed - before
        d.own_pointer = False
        secret = named(d, "Secret")
        d.click(*secret.center, target=secret)
        assert until(lambda: d.focused().get("password")), d.focused()
        target, point = d.locate(name="Press me")
        d.click(*point, target=target)
        assert until(lambda: "Pressed" in d.window().title), d.window()
        target, point = d.locate(name="Far down")
        d.click(*point, target=target, mouse=True)
        assert until(lambda: "Far away" in d.window().title), d.window()
        d.press("ctrl+home")
        d.over_front()
        d.scroll(0, -5)
        shot("page")
        kinds = {n.kind for n in d.tree().walk()}
        assert {"Document", "Button", "Edit"} <= kinds, kinds
    finally:
        browser.terminate()


@check
def bin_and_finder(d):
    folder = Path(tempfile.mkdtemp()).resolve()
    (folder / "old.txt").write_text("x")
    files.to_bin([folder / "old.txt"])
    assert not (folder / "old.txt").exists()
    (folder / "new.txt").write_text("x")
    d.open_file(folder)
    assert until(lambda: d.in_front().process == "explorer.exe" and d.in_front().handle), d.in_front()
    where, chosen, count = files.in_explorer(d.in_front().handle)
    assert Path(where).resolve() == folder and count == 1, (where, chosen, count)
    d.close_window(d.in_front().handle)


@check
def never_opens_a_program_as_a_file(d):
    try:
        d.known_file("/System/Applications/Calculator.app")
    except PermissionError:
        return
    raise AssertionError("it would have")


@check
def writes_notes_live(d):
    page = pad.Pad()
    assert page.open() and page.add("One.\n") and page.add("Two.")
    from assistant.mac import ax

    assert ax.get(page._page(), "AXValue") == "One.\nTwo.", ax.get(page._page(), "AXValue")
    assert d.asks_to_save(page.box) is False


@check
def closes_apps(d):
    app = room.called("notepad", room.running(d)) or room.called("textedit", room.running(d))
    print("   ", [(a.name, a.program, round(a.mb), len(a.windows)) for a in room.running(d)])
    assert app and room.close(d, app, discard=True) == "closed"


@check
def speaks(d):
    there = voice.voices()
    print("   ", [v["name"] for v in there][:8])
    rate, raw = voice.sound("Hello, this is Jellivo.", there[0]["id"])
    assert rate == 22050 and len(raw) > 20_000, (rate, len(raw))
    notice.show("Jellivo", "A reminder", "Call “mum”", quiet=True)


@check
def changes_settings(d):
    was = pc.dark()
    pc.dark(not was)
    assert until(lambda: pc.dark() == (not was))
    pc.dark(was)
    assert pc.country(), "no country"
    print("    Wi-Fi:", parts.ask("WiFi "))
    assert isinstance(meetings.profiles("chrome.exe"), dict)


@check
def changes_the_volume(d):
    try:
        was, _ = sound.how_loud()
    except OSError as error:
        return print("    this machine has no speakers:", error)
    assert sound.sound("set", 30) == "the volume is 30%" and round(100 * sound.how_loud()[0]) in (29, 30, 31), sound.how_loud()
    sound.put_back(was, False)


@check
def hears_the_shortcut(d):
    heard = []
    server = SimpleNamespace(config={"hotkey": "<ctrl>+<shift>+<space>"}, desktop=d, brain=SimpleNamespace(working=False, stop=lambda: heard.append("stop")), talk=lambda: heard.append("talk"))
    loop = SimpleNamespace(call_soon_threadsafe=lambda do, *given: do(*given))
    start.listen_for_keys(server, loop)
    time.sleep(1)
    hands.tap(["ctrl", "shift", "space"])
    time.sleep(0.5)
    assert not heard, "its own keys count as yours"
    parts.script('tell application "System Events" to keystroke space using {control down, shift down}')
    assert until(lambda: heard == ["talk"]), heard
    parts.script('tell application "System Events"\nkey code 53\nkey code 53\nend tell')
    assert until(lambda: heard == ["talk", "stop"]), heard


@check
def shows_the_jellyfish(d):
    from AppKit import NSApp

    from assistant.mac.creature import on_main
    from assistant.swim import Swimmer

    violet = lambda: sum(n for n, (r, g, b) in d.grab().getcolors(1 << 24) if b > 200 and g < 170 and 80 < r < 210)
    wishes, before = [], violet()
    it = Swimmer("Jellivo", 1.0, told=lambda *wish: wishes.append(wish))
    it.start()
    try:
        assert until(lambda: it.on and it.frames > 5), "it didn't start"
        for window in on_main(lambda: list(NSApp().windows())):
            on_main(window.setSharingType_, 1)  # else it isn't in the picture
        it.note("I’m listening. Say “stop listening” or click me when you’re done.", 20, True)
        time.sleep(1.5)
        shot("jellyfish")
        print("    violet spots:", before, "→", violet())
        assert violet() > before + 1000, "it can't be seen"
        x, y = (round(v) for v in it.body.places.home)
        event_from_outside(x, y)
        assert until(lambda: ("talk",) in wishes), wishes
        it.act("working", (300, 300, 420, 340))
        time.sleep(0.8)
        shot("jellyfish-works")
        d.show_numbers(d.read_controls()[:30])
        time.sleep(0.5)
        shot("numbers")
        d.overlay.clear()
    finally:
        it.stop()


def event_from_outside(x: int, y: int) -> None:
    """Another program's click, which to Jellivo is one of yours."""
    code = ("import Quartz as q, time\nfor k in (5, 5, 1, 2):\n    e = q.CGEventCreateMouseEvent(None, k, ({0}, {1}), 0)\n    q.CGEventSetIntegerValueField(e, 1, 1)\n    q.CGEventPost(0, e)\n    time.sleep(0.4 if k == 5 else 0.05)").format(x, y)
    subprocess.run([sys.executable, "-c", code], check=True)


@check
def hears_what_the_laptop_plays(d):
    from assistant.loopback import Loopback

    got, trouble = [], []
    listening = Loopback(got.append, trouble.append, silence_too=True)
    time.sleep(2)
    subprocess.run(["say", "One two three four five"], timeout=30)
    time.sleep(1)
    listening.close()
    loudest = max((max(memoryview(p).cast("h")) for p in got), default=0)
    print(f"    {len(got)} pieces, the loudest {loudest}, {trouble}")
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::notice title=laptop sound::{len(got)} pieces, the loudest {loudest}, {trouble}, speakers: {sound_works()}")
    if not sound_works():
        return print("    this machine plays no sound, so that can't be tried here")
    assert got and loudest > 500


def sound_works() -> bool:
    try:
        return bool(sound.how_loud())
    except OSError:
        return False


async def main() -> None:
    d = await asyncio.to_thread(desktop.Desktop)
    print("macOS", subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True).stdout.strip(), d.bounds, "missing:", start.permissions())
    for job in checks:
        began = time.monotonic()
        try:
            await asyncio.get_running_loop().run_in_executor(d.hands, job, d)
            print(f"ok   {job.__name__} ({time.monotonic() - began:.1f} s)", flush=True)
            worked.append(job.__name__)
        except Exception:
            failed.append(job.__name__)
            shot(f"failed-{job.__name__}")
            trouble = traceback.format_exc()
            print(f"FAIL {job.__name__}\n{trouble}", flush=True)
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::error title={job.__name__}::" + trouble[-1500:].replace("%", "%25").replace("\n", "%0A"), flush=True)  # it is shown on the run's page
    print(f"{len(worked)} of {len(checks)} work" + (f", not: {', '.join(failed)}" if failed else ""))
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::notice title=worked::{', '.join(worked)}")


start.run(main)
sys.exit(bool(failed))
