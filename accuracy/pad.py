"""Does Notepad take words while another window is in front? A Notepad of its own comes up for a few seconds, gets three lines, and is emptied and closed again.
Notepads that are open already are only looked at. No mouse, no keyboard, no sound.

python -m accuracy.pad"""

from __future__ import annotations

import ctypes
import subprocess
import time

from assistant.pad import GET_LENGTH, REPLACE, SELECT, Pad, _send, boxes

LINES = ["The first line. ", "The second line, with a £ and தமிழ். ", "The third line. " * 20]


def main() -> bool:
    user32, before = ctypes.windll.user32, set(boxes())
    front = user32.GetForegroundWindow()
    print("text fields that were open:", len(before))
    subprocess.Popen(["notepad.exe"])
    pad, until = Pad(), time.monotonic() + 10
    while not pad.box and time.monotonic() < until:
        time.sleep(0.3)
        pad.box = next((b for b in boxes() if b not in before and _send(b, GET_LENGTH) == 0), 0)
    if not pad.box:
        print("NO: no empty page came up")
        return False
    user32.SetForegroundWindow(ctypes.c_void_p(front))
    time.sleep(0.5)
    print("behind another window:", user32.GetForegroundWindow() != user32.GetAncestor(ctypes.c_void_p(pad.box), 2))
    took = [pad.add(line + "\n") for line in LINES]
    length = _send(pad.box, GET_LENGTH)
    text = ctypes.create_unicode_buffer(length + 1)
    _send(pad.box, 0x000D, length + 1, ctypes.addressof(text))  # WM_GETTEXT
    lines = [line.strip() for line in text.value.replace("\r", "\n").split("\n") if line.strip()]
    right = lines == [line.strip() for line in LINES]
    print("taken:", took, "| read back right:", right)
    _send(pad.box, SELECT, 0, length)
    empty = ctypes.create_unicode_buffer("")
    _send(pad.box, REPLACE, 1, ctypes.addressof(empty))
    if _send(pad.box, GET_LENGTH) == 0 and len([b for b in boxes() if b not in before]) == 1:
        window = user32.GetAncestor(ctypes.c_void_p(pad.box), 2)
        if not any(user32.GetAncestor(ctypes.c_void_p(b), 2) == window for b in before if user32.IsWindow(ctypes.c_void_p(b))):
            user32.PostMessageW(ctypes.c_void_p(window), 0x0010, None, None)  # WM_CLOSE, only a window that came with this test
    return all(took) and right


if __name__ == "__main__":
    print("RIGHT" if main() else "WRONG")
