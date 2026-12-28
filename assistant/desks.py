"""Windows side by side, and Windows' own desktops ("Desktop 2").

A window is put in its place directly. Pressing the Windows key with an arrow opens a picture of all other windows there, which waits for a click and gets in the way.
"""

from __future__ import annotations

import ctypes
import re
import sys
import time

from .desktop import WINDOWS, Desktop

MARGIN = 4  # so many pixels off still counts as in its place
PLACES = {"left": (0, 0, 1 / 2, 1), "right": (1 / 2, 0, 1, 1), "top": (0, 0, 1, 1 / 2), "bottom": (0, 1 / 2, 1, 1), "full": (0, 0, 1, 1),
          "top left": (0, 0, 1 / 2, 1 / 2), "top right": (1 / 2, 0, 1, 1 / 2), "bottom left": (0, 1 / 2, 1 / 2, 1), "bottom right": (1 / 2, 1 / 2, 1, 1),
          "left third": (0, 0, 1 / 3, 1), "middle third": (1 / 3, 0, 2 / 3, 1), "right third": (2 / 3, 0, 1, 1)}
OTHER_SIDE = {"left": "right", "right": "left", "top": "bottom", "bottom": "top", "top left": "top right", "top right": "top left", "bottom left": "bottom right", "bottom right": "bottom left",
              "left third": "right third", "right third": "left third", "middle third": "middle third", "full": "full"}
SHELL, DESKTOPS = "{C2F03A33-21F5-47FA-B4BB-156362A2F239}", "{C5E0CDCA-7B6E-41B2-9FC4-D93975CC467B}"
# What Windows 11 (24H2, 23H2, 22H2) and Windows 10 call the thing that moves windows. In all of these, what is used here is at the same place.
MOVERS = ["{53F5CA0B-158F-4124-900C-057158060B27}", "{4970BA3D-FD4E-4647-BEA3-D89076EF4B9C}", "{A3175F2D-239C-4BD2-8AA0-EEBA8B0B138E}", "{F31574D6-B682-4CDC-BD56-1827860ABEC6}"]
KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer"


def box_of(place: str, area: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    left, top, right, bottom = area
    a, b, c, d = PLACES[place]
    return round(left + a * (right - left)), round(top + b * (bottom - top)), round(left + c * (right - left)), round(top + d * (bottom - top))


def free_area(window: int) -> tuple[int, int, int, int]:
    """The screen that this window is on, without the taskbar."""
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("screen", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
    user32 = ctypes.windll.user32
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    info = Info(ctypes.sizeof(Info))
    user32.GetMonitorInfoW(ctypes.c_void_p(user32.MonitorFromWindow(ctypes.c_void_p(window), 1)), ctypes.byref(info))
    return info.work.left, info.work.top, info.work.right, info.work.bottom


def where_it_was(window: int) -> bytes:
    kept = (ctypes.c_uint32 * 11)(44)
    ctypes.windll.user32.GetWindowPlacement(ctypes.c_void_p(window), kept)
    return bytes(kept)


def put_back(window: int, kept: bytes) -> None:
    ctypes.windll.user32.SetWindowPlacement(ctypes.c_void_p(window), (ctypes.c_uint32 * 11).from_buffer_copy(kept))


def put(d: Desktop, window: int, place: str, area: tuple[int, int, int, int]) -> str:
    """Move it there. Says what isn't as it was asked for, or nothing."""
    from ctypes import wintypes

    user32, handle = ctypes.windll.user32, ctypes.c_void_p(window)
    if place == "full":
        user32.ShowWindowAsync(handle, 3)
        return "" if _until(lambda: user32.IsZoomed(handle)) else "doesn’t let itself be made larger"
    user32.ShowWindowAsync(handle, 9) if user32.IsIconic(handle) or user32.IsZoomed(handle) else None
    if not _until(lambda: not user32.IsIconic(handle) and not user32.IsZoomed(handle), 0.4):
        user32.ShowWindowAsync(handle, 9)  # one that was full before it was minimised is full again now
        _until(lambda: not user32.IsIconic(handle) and not user32.IsZoomed(handle))
    want = box_of(place, area)
    fits = lambda: all(abs(a - b) <= MARGIN for a, b in zip(d._box(window), want))
    for _ in range(3):
        outer, seen = wintypes.RECT(), d._box(window)
        user32.GetWindowRect(handle, ctypes.byref(outer))
        edge = seen[0] - outer.left, seen[1] - outer.top, outer.right - seen[2], outer.bottom - seen[3]  # Windows adds an edge that nobody sees
        left, top, right, bottom = want[0] - edge[0], want[1] - edge[1], want[2] + edge[2], want[3] + edge[3]
        if not user32.SetWindowPos(handle, None, left, top, right - left, bottom - top, 0x4 | 0x10 | 0x4000):  # not in front, not at the cost of waiting for a slow app
            raise PermissionError("Windows doesn’t let me move it. It may be running as administrator")
        if _until(fits, 0.5):
            return ""
    now = d._box(window)
    return "can’t be made that small" if now[2] - now[0] > want[2] - want[0] + MARGIN or now[3] - now[1] > want[3] - want[1] + MARGIN else "isn’t quite where it should be"


def _until(what, seconds: float = 1.2) -> bool:
    end = time.monotonic() + seconds
    while not what():
        if time.monotonic() > end:
            return False
        time.sleep(0.01)
    return True


# ---- Windows' own desktops ---------------------------------------------------------
def desktops() -> tuple[list[bytes], int]:
    """All of them, in their order, and which one you are on, counted from 0."""
    import winreg

    def value(path: str, name: str) -> bytes:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                return winreg.QueryValueEx(key, name)[0] or b""
        except OSError:
            return b""
    together = value(rf"{KEY}\VirtualDesktops", "VirtualDesktopIDs")
    session = ctypes.c_uint32()
    ctypes.windll.kernel32.ProcessIdToSessionId(ctypes.windll.kernel32.GetCurrentProcessId(), ctypes.byref(session))
    now = value(rf"{KEY}\VirtualDesktops", "CurrentVirtualDesktop") or value(rf"{KEY}\SessionInfo\{session.value}\VirtualDesktops", "CurrentVirtualDesktop")
    each = [together[i:i + 16] for i in range(0, len(together), 16)] or [now]  # nothing is written there while there has only ever been one
    return each, each.index(now) if now in each else 0


def new_desktop(d: Desktop) -> int:
    before = len(desktops()[0])
    d.press("ctrl+cmd+d")
    if not _until(lambda: len(desktops()[0]) > before, 3):
        raise RuntimeError("Windows didn’t make a new desktop")
    _until(lambda: desktops()[1] == before, 2)
    return before


def go_to(d: Desktop, number: int) -> None:
    """number: counted from 0."""
    for _ in range(40):
        now = desktops()[1]
        if now == number:
            time.sleep(0.25)  # until it has slid in
            return
        d.press("ctrl+cmd+right" if now < number else "ctrl+cmd+left")
        if not _until(lambda: desktops()[1] != now, 2):
            break
    raise RuntimeError("Windows didn’t change the desktop")


def move_here(d: Desktop, window: int) -> None:
    """Bring a window from another desktop to the one that you are on now. Windows has no official way for that."""
    d._uia()  # makes this thread ready for such questions
    from comtypes import CLSCTX_LOCAL_SERVER, COMMETHOD, GUID, HRESULT, STDMETHOD, COMError, CoCreateInstance, IServiceProvider, IUnknown
    from ctypes import POINTER, wintypes

    class Views(IUnknown):
        _iid_ = GUID("{1841C6D7-4F9D-42C0-AF41-8747538F10E5}")
        _methods_ = [*[STDMETHOD(HRESULT, f"_{n}", ()) for n in range(3)], COMMETHOD([], HRESULT, "of", (["in"], wintypes.HWND), (["out"], POINTER(POINTER(IUnknown))))]
    failed = "this Windows doesn’t let me move windows to another desktop. Win + Tab shows them all, and there you can drag it"
    try:
        shell = CoCreateInstance(GUID(SHELL), IServiceProvider, CLSCTX_LOCAL_SERVER)
        view = shell.QueryService(Views._iid_, Views).of(window)
    except COMError as error:
        raise RuntimeError(failed) from error
    for name in MOVERS:
        class Mover(IUnknown):
            _iid_ = GUID(name)
            _methods_ = [STDMETHOD(HRESULT, "_count", ()), COMMETHOD([], HRESULT, "move", (["in"], POINTER(IUnknown)), (["in"], POINTER(IUnknown))), STDMETHOD(HRESULT, "_can", ()),
                         COMMETHOD([], HRESULT, "here", (["out"], POINTER(POINTER(IUnknown))))]
        try:
            mover = shell.QueryService(GUID(DESKTOPS), Mover)
        except COMError:
            continue
        try:
            return mover.move(view, mover.here())
        except COMError as error:
            raise RuntimeError(failed) from error
    raise RuntimeError(failed)


def elsewhere(d: Desktop) -> list[tuple[int, str]]:
    """The windows on your other desktops."""
    if not WINDOWS or len(desktops()[0]) < 2:
        return []
    d._uia()
    from comtypes import COMMETHOD, GUID, HRESULT, COMError, CoCreateInstance, IUnknown
    from ctypes import POINTER, wintypes

    class Which(IUnknown):  # this one is official
        _iid_ = GUID("{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}")
        _methods_ = [COMMETHOD([], HRESULT, "is_here", (["in"], wintypes.HWND), (["out"], POINTER(wintypes.BOOL))), COMMETHOD([], HRESULT, "whose", (["in"], wintypes.HWND), (["out"], POINTER(GUID)))]
    which, (each, now), found, user32 = CoCreateInstance(GUID("{AA509086-5CA9-4C25-8F95-589D3C07B48A}"), Which), desktops(), [], ctypes.windll.user32

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(window, _):
        title, cloaked = ctypes.create_unicode_buffer(300), wintypes.DWORD()
        user32.GetWindowTextW(window, title, 300)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(window, 14, ctypes.byref(cloaked), 4)
        if title.value and cloaked.value == 2 and user32.IsWindowVisible(window):
            try:
                if (its := bytes(which.whose(window))) in each and its != each[now]:
                    found.append((window, title.value))
            except COMError:
                pass
        return True
    user32.EnumWindows(visit, 0)
    return found


def build() -> int:
    return sys.getwindowsversion().build if WINDOWS else 0


# ---- what you say ------------------------------------------------------------------
_verb = r"(?:(?:please|now|just|and|then|also) )*(?:open|put|move|keep|make|set|snap|place|show|have|bring|arrange|pin|drag|send|shift|get|launch|start)(?: me)?(?: up)?(?: both)? "
_side = re.compile(r"(?:(?:on|to|in|at|into|onto|for|towards?) )*(?:the |my |your )?\b(top left|top right|bottom left|bottom right|left|right|top|bottom)\b(?: hand)?(?: (?:side|half|corner|part))?"
                   r"(?:(?: of| on)? (?:the |my )?(?:screen|laptop|display|monitor))?")
_clean = re.compile(r"^(?:(?:as|is|be|the|my|a|with|goes|should be|and|then|also|have|put|open|keep|make|move|show) )+|(?: (?:window|app|browser|one|is|as|and|then|also|goes))+$")
_name = r"(?:the |my )?(\w[\w .+-]{0,30}?)(?: window| app| browser)?"
BESIDE = [re.compile(p) for p in (rf"(?:{_verb})?{_name} (?:and|with|next to|beside) {_name} (?:side by side|next to each other|beside each other|together on (?:the |one )?screen)",
                                  rf"{_verb}{_name} (?:next to|beside|side by side with) {_name}", rf"split (?:the |my )?screen (?:between|with|for|into) {_name} and {_name}",
                                  rf"side by side {_name} and {_name}")]
SWAP = r"(?:no |now |please )*(?:(?:switch|swap|flip|change)(?: (?:it|them|those|these|both|two|the two|the sides|the windows|the places|the positions|windows|sides|places))+(?: (?:around|over|round|sides|places))?|(?:put (?:it|them) |do it )?the other way (?:round|around))"
NOT_APPS = re.compile(r"\b(?:it|that|this|them|these|those|page|tab|mouse|cursor|pointer|text|image|picture|photo|line|arrow|file|folder|message|button|menu|slide|shape|box|column|row|volume|brightness|next|first|last|second)\b")


def sides(said: str) -> list[dict] | None:
    """ "open chrome on the left and brave on the right": which window goes where, if every one has a name and a place."""
    for pattern in BESIDE:
        if found := pattern.fullmatch(said):
            names = [_clean.sub("", n) for n in found.groups()]
            return None if any(NOT_APPS.search(n) for n in names) or names[0] == names[1] else [{"app": names[0], "place": "left"}, {"app": names[1], "place": "right"}]
    bare = re.sub(rf"^{_verb}", "", said)
    if len(_side.findall(bare)) == 1 and bare == said:  # one window needs a verb: "chrome left" could mean anything
        return None
    pairs = []
    parts = re.split(r" (?:and then|and|then|while|with) ", bare)
    if any(len(_side.findall(p)) != 1 for p in parts):  # "chrome left brave right"
        pieces = [p.strip() for p in _side.split(re.sub(r"\b(?:and|then)\b", " ", bare))]
        pieces = pieces[:-1] if not pieces[-1] else pieces[1:] if not pieces[0] else []
        if len(pieces) % 2:
            return None
        first_name = pieces and pieces[0] not in PLACES
        pairs = [(pieces[i], pieces[i + 1]) if first_name else (pieces[i + 1], pieces[i]) for i in range(0, len(pieces), 2)]
    else:
        for part in parts:
            found = _side.search(part)
            before, after = part[:found.start()].strip(), part[found.end():].strip()
            if bool(before) == bool(after) and _clean.sub("", before + " ").strip():
                return None
            pairs.append((after or before, found[1]))
    named = [(re.sub(rf"^{_verb}", "", name + " ").strip(), place) for name, place in pairs]
    named = [("this" if re.fullmatch(r"(?:this|the)(?: (?:window|app|one))|this", name) else _clean.sub("", name).strip(), place) for name, place in named]
    if not named or any(place not in PLACES or not name or len(name.split()) > 4 for name, place in named) or len({p for _, p in named}) < len(named) or len({n for n, _ in named}) < len(named):
        return None
    if any(name != "this" and NOT_APPS.search(name) for name, _ in named) or len(named) == 1 and named[0][0] == "this" and "window" not in said:
        return None
    return [{"app": name, "place": place} for name, place in named]


_number = {"first": 1, "main": 1, "one": 1, "second": 2, "two": 2, "to": 2, "too": 2, "third": 3, "three": 3, "fourth": 4, "four": 4, "for": 4, "fifth": 5, "five": 5, "six": 6}
_which = r"(?:(?:the |my |a |another )*(first|main|second|third|fourth|fifth|next|previous|last|other|new)(?: virtual)? desktop|(?:the |my )?(?:virtual )?desktop (?:number )?(\d|one|two|to|too|three|four|for|five|six))"
_there = r"(?: and (?:then )?(?:go|move|switch|take me|jump|change)(?: over)?(?: (?:there|to (?:it|that|that one|there|the new one|(?:the )?(?:virtual )?(?:desktop )?(?:number )?(?:\d|two|second|new)(?: desktop| one)?)))?)?"
NEW = re.compile(rf"(?:please |now )*(?:create|make|open|add|start|give me|set up)(?: me)? (?:(?:a|an|the|one|another|more|new|second|extra|virtual) )*desktop(?: (?:number )?(\d|two|to|too|three))?{_there}"
                 rf"|(?:a )?new (?:virtual )?desktop(?: please)?|(?:create|make) (2|two|to) (?:desktops? )?and (?:move|go|switch) to (?:2|two|to|it|second)(?: desktop)?")
GO = re.compile(rf"(?:(?:please|now|then) )*(?:(?:go|move|switch|change|jump|slide|take me|bring me|get me|open|show)(?: me)?(?: back| over)?(?: to| on)? )?{_which}")
TAKE = re.compile(rf"(?:(?:please|now|then) )*(?:move|send|put|take|shift|bring|open|throw) (.+?) (?:to|into|in|on|onto|over to) {_which}")
CLOSE = re.compile(r"(?:close|remove|delete|get rid of) (?:(?:this|the current) (?:virtual )?desktop|(?:the )?(?:virtual )?desktop (?:number )?(\d|two|three|four)|(?:the )?(second|third|fourth|last) desktop)")
ALL = re.compile(r"(?:show|list|see)(?: me)?(?: all)?(?: of)?(?: my| the)* (?:virtual )?desktops|show(?: me)? all (?:the |my )?(?:open )?windows|(?:open )?task view")


def wanted(said: str) -> dict | None:
    """What to do with Windows' desktops. "Show the desktop" is something else."""
    which = lambda word: _number.get(word) or int(word) if word.isdigit() or word in _number else word
    if ALL.fullmatch(said):
        return {"action": "show"}
    if found := NEW.fullmatch(said):
        number = found[1] or found[2]
        return {"action": "new", **({"number": which(number)} if number else {})}
    if found := CLOSE.fullmatch(said):
        return {"action": "close", **({"number": which(n)} if (n := found[1] or found[2]) and n != "last" else {})}
    if (found := TAKE.fullmatch(said)) and len(found[1].split()) <= 5:
        name = re.sub(r"^(?:the|my) | (?:window|app|browser)$", "", found[1])
        name = "" if name in ("this", "it", "that", "window", "current", "this window", "that window") else name
        if name and NOT_APPS.search(name):
            return None
        target = which(found[2] or found[3])
        return {"action": "move_window", "window": name, **({"number": target} if isinstance(target, int) else {"to": target})}
    if found := GO.fullmatch(said):
        target = which(found[1] or found[2])
        return {"action": "new"} if target == "new" and said.startswith(("open", "a new")) else {"action": "go", **({"number": target} if isinstance(target, int) else {"to": target})}
    return None
