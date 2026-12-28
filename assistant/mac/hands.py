"""The mouse and the keyboard of a Mac."""

from __future__ import annotations

import time

import Quartz
from ApplicationServices import AXIsProcessTrusted

CODES = dict(zip("asdfhgzxcv", range(10))) | dict(zip("bqweryt123465=97-80]ou[ip", range(11, 36))) | {"l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50, " ": 49} | {
    "enter": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "caps_lock": 57, "delete": 117, "home": 115, "end": 119, "page_up": 116, "page_down": 121, "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111, "f13": 105, "f14": 107, "f15": 113, "f16": 106, "f17": 64, "f18": 79, "f19": 80, "f20": 90}
SHIFTED = dict(zip("+_)(*&^%$#@!{}|:\"<>?~", "=-0987654321[]\\;',./`"))
HELD = {"cmd": (Quartz.kCGEventFlagMaskCommand, 55), "shift": (Quartz.kCGEventFlagMaskShift, 56), "alt": (Quartz.kCGEventFlagMaskAlternate, 58), "ctrl": (Quartz.kCGEventFlagMaskControl, 59)}
FN, PAD = Quartz.kCGEventFlagMaskSecondaryFn, Quartz.kCGEventFlagMaskNumericPad
MEDIA = {"media_play_pause": 16, "media_next": 17, "media_previous": 18, "media_volume_up": 0, "media_volume_down": 1, "media_volume_mute": 7}
# What Windows' keys are on a Mac. All other keys with Ctrl get Command instead.
SAME = {"alt+f4": "cmd+w", "ctrl+f4": "cmd+w", "f11": "ctrl+cmd+f", "f5": "cmd+r", "ctrl+f5": "cmd+shift+r", "alt+left": "cmd+[", "alt+right": "cmd+]", "ctrl+y": "cmd+shift+z", "ctrl+j": "alt+cmd+l",
        "ctrl+h": "cmd+y", "alt+d": "cmd+l", "f6": "cmd+l", "ctrl+home": "cmd+up", "ctrl+end": "cmd+down", "ctrl+shift+home": "cmd+shift+up", "ctrl+shift+end": "cmd+shift+down", "shift+home": "cmd+shift+left",
        "shift+end": "cmd+shift+right", "ctrl+left": "alt+left", "ctrl+right": "alt+right", "ctrl+shift+left": "alt+shift+left", "ctrl+shift+right": "alt+shift+right", "ctrl+backspace": "alt+backspace",
        "ctrl+delete": "alt+delete", "alt+tab": "cmd+tab", "cmd+m": "f11", "cmd+shift+m": "f11", "cmd+d": "f11", "f12": "cmd+shift+s"}
STAYS = {"tab", "space", "up", "down"}  # with Ctrl, these mean the same on a Mac, or something of the Mac's own


def translated(keys: list[str], terminal: bool = False) -> list[str]:
    """ ["ctrl", "c"] → ["cmd", "c"], as somebody who knows Windows means it. In a terminal, Ctrl+C stops a program on both."""
    *held, last = keys
    order = [h for h in ("ctrl", "alt", "cmd", "shift") if h in held]
    if terminal and "ctrl" in held:
        return keys
    if same := SAME.get("+".join([*order, last])):
        return same.split("+")
    if "ctrl" in held and "cmd" not in held and last not in STAYS:
        return ["cmd" if h == "ctrl" else h for h in order] + [last]
    return [*order, last]


def learn_keys() -> None:
    """Where the letters are on your keyboard. macOS only tells that to the main thread."""
    try:
        from pynput._util.darwin import get_unicode_to_keycode_map

        CODES.update({char: code for char, code in get_unicode_to_keycode_map().items() if len(char) == 1 and char.isalnum() and code < 50})
    except Exception as error:
        print("keyboard:", type(error).__name__, error)


def _send(event) -> None:
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def allowed() -> None:
    if not AXIsProcessTrusted():
        raise PermissionError("macOS doesn’t let me use the mouse and the keyboard yet. Open System Settings, Privacy & Security, Accessibility, switch Jellivo on there, and start me again")


def tap(keys: list[str]) -> None:
    """Names as in CODES, with cmd, shift, alt and ctrl in front."""
    allowed()
    *held, last = keys
    if last in MEDIA:
        return media(MEDIA[last])
    if last in SHIFTED:
        last, held = SHIFTED[last], [*held, "shift"]
    if last in HELD:  # one of them alone
        held, last = [*held, last], ""
    if last and last not in CODES:
        raise ValueError(f"a Mac has no key {last!r}")
    flags, down = 0, []
    for name in dict.fromkeys(held):
        flag, code = HELD[name]
        flags |= flag
        down.append((code, flags, flags & ~flag))
    for code, now, _ in down:
        _key(code, True, now)
    if last:
        code = CODES[last]
        far = FN | PAD if code >= 123 else FN if code >= 114 or last[0] == "f" and len(last) > 1 else 0
        for press in (True, False):
            _key(code, press, flags | far)
            time.sleep(0.01)
    for code, _, after in reversed(down):
        _key(code, False, after)


def _key(code: int, press: bool, flags: int) -> None:
    event = Quartz.CGEventCreateKeyboardEvent(None, code, press)
    Quartz.CGEventSetFlags(event, flags)
    _send(event)


def media(key: int) -> None:
    from AppKit import NSEvent

    for state in (0xA, 0xB):
        event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(14, (0, 0), state << 8, 0, 0, None, 8, key << 16 | state << 8, -1)
        _send(event.CGEvent())


def write(text: str) -> None:
    """Exact characters, in any language and with any keyboard, emoji included."""
    allowed()
    for char in text.replace("\r\n", "\n"):
        if char in "\n\t\b":
            tap([{"\n": "enter", "\t": "tab", "\b": "backspace"}[char]])
            continue
        for press in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(None, 0, press)
            Quartz.CGEventSetFlags(event, 0)
            Quartz.CGEventKeyboardSetUnicodeString(event, len(char.encode("utf-16-le")) // 2, char)
            _send(event)
        time.sleep(0.002)


class Mouse:
    """As pynput's, which can't make a double click out of two."""

    def __init__(self):
        self._down, self._count, self._last = "", 0, (0.0, (0, 0))

    @property
    def position(self) -> tuple[int, int]:
        at = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
        return int(at.x), int(at.y)

    @position.setter
    def position(self, at: tuple[float, float]) -> None:
        self._event("Dragged" if self._down else "Moved", at)

    def _event(self, what: str, at: tuple[float, float]) -> None:
        side = self._down or "left"
        kind = Quartz.kCGEventMouseMoved if what == "Moved" else getattr(Quartz, f"kCGEvent{ {'left': 'Left', 'right': 'Right', 'middle': 'Other'}[side]}Mouse{what}")
        event = Quartz.CGEventCreateMouseEvent(None, kind, at, {"left": 0, "right": 1, "middle": 2}[side])
        if what != "Moved":
            Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, self._count)
        _send(event)

    def press(self, button) -> None:
        allowed()
        at, now, (when, where) = self.position, time.monotonic(), self._last
        self._down = button.name
        self._count = self._count + 1 if now - when < 0.4 and abs(at[0] - where[0]) + abs(at[1] - where[1]) < 4 and self._count < 3 else 1
        self._last = now, at
        self._event("Down", at)

    def release(self, _button) -> None:
        self._event("Up", self.position)
        self._down = ""

    def scroll(self, dx: int, dy: int) -> None:
        """One is as far as a notch of a mouse's wheel goes on Windows."""
        allowed()
        _send(Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitPixel, 2, int(dy * 100), int(-dx * 100)))
