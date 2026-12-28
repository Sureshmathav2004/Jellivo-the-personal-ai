"""Jellivo's hands in a window that lies behind yours, so that a job goes on there while you do something else.

Chrome, and the many apps that are made with it, listen to clicks and letters that are left for their window, whatever lies on
top. Nothing of that reaches the window in which you work, and your mouse stays where it is.
"""

from __future__ import annotations

import sys
import time

from PIL import Image

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import ctypes

IN_FRONT_ONLY = ("that needs their mouse or keyboard, and they are working in another window now, so nothing was done. Find another way. If there is none, never take over by yourself: stop here, "
                 "say in one sentence what is done and what is left, and ask whether you may come to the front for it. Only after their yes, use switch_window with show and go on")
FAR = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E}  # keys that a keyboard has twice: Page Up and Down, End, Home, the arrows, Insert, Delete
HELD = {"ctrl": (0x11, 0xA2), "shift": (0x10, 0xA0)}
NOTCH = 100  # how far a page goes with one notch of the wheel


def key_code(char: str) -> int:
    """The key that writes this. pynput tells the shared user32 to take only text here, so this asks through one of its own."""
    scan = ctypes.WinDLL("user32").VkKeyScanW
    scan.argtypes, scan.restype = [ctypes.c_wchar], ctypes.c_short
    return scan(char) & 0xFF


class Backstage:
    behind = 0  # the window in which WhatsApp or the Claude app is used while yours stays in front
    at_work = 0  # the window of a job that goes on behind yours
    moved_on = 0.0  # when you last went to another window yourself
    moved_to = 0  # and which one, if you clicked it
    _said = (0, 0.0)  # which window was called "being moved", and when

    # ---- which windows can do it ---------------------------------------------
    def works_behind(self, window: int) -> bool:
        return bool(WINDOWS and window and (self._is_browser(window) or self._page_apart(window)))

    def comes_forward(self, window: int) -> bool:
        """Chrome's own windows come to the front when Windows presses something in them. When a click is left for them, they don't."""
        return self._is_browser(window)

    def raise_behind(self, window: int) -> bool:
        """A window that is minimised can't be read. Put it behind all others instead. False if it wasn't minimised."""
        if not WINDOWS or not ctypes.windll.user32.IsIconic(ctypes.c_void_p(window)):
            return False
        user32, handle, yours = ctypes.windll.user32, ctypes.c_void_p(window), self.in_front()
        user32.ShowWindow(handle, 4)  # SW_SHOWNOACTIVATE
        user32.SetWindowPos(handle, ctypes.c_void_p(1), 0, 0, 0, 0, 0x13)  # HWND_BOTTOM, not moved, not activated
        for _ in range(30):
            if self._is_browser(window) or self._page_inside(window):
                break
            time.sleep(0.05)
        self._keep(yours, window, 0.3)  # and it draws itself again
        return True

    def _keep(self, yours, window: int, seconds: float) -> None:
        """Should this window come to the front by itself now, yours goes back there."""
        began = time.monotonic()
        while time.monotonic() < began + seconds:
            if yours.handle not in (0, window) and self.in_front().handle == window:
                self._to_front(yours.handle, yours.title)
                self._right_behind(window, yours.handle)
                print(f"{self._title(window)} came to the front by itself and went back after {time.monotonic() - began:.2f} s")
            time.sleep(0.02)

    def _right_behind(self, window: int, front: int) -> None:
        ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(window), ctypes.c_void_p(front), 0, 0, 0, 0, 0x13)

    def lower_again(self, window: int) -> None:
        """Minimised as it was, unless you are using it now."""
        if self.in_front().handle != window:
            ctypes.windll.user32.ShowWindow(ctypes.c_void_p(window), 7)  # SW_SHOWMINNOACTIVE

    def uncover(self, window: int, afresh: bool = True) -> None:
        """Chrome stops drawing a page, and drops clicks on it, once other windows cover it completely. A window that is just being
        moved doesn't count. So this says that yours is, which changes nothing about it. It holds until the next click."""
        front = self.in_front().handle
        if not window or front in (0, window) or not self._is_browser(window):
            return
        if not afresh and self._said[0] == front and time.monotonic() - self._said[1] < 0.3:
            return
        new = self._said[0] != front or time.monotonic() - self._said[1] > 1
        if new:
            self._right_behind(window, front)
        ctypes.windll.user32.NotifyWinEvent(0x000A, ctypes.c_void_p(front), 0, 0)  # EVENT_SYSTEM_MOVESIZESTART
        self._said = front, time.monotonic()
        if new or afresh:
            time.sleep(0.12)  # Chrome looks again, and draws the page

    # ---- a job that goes on behind your windows ------------------------------
    def go_behind(self, window: int) -> None:
        """From now on, everything that looks, clicks and types does so in this window."""
        self.at_work = window
        self.stay_behind()

    def stay_behind(self) -> None:
        if self.in_front().handle == self.at_work:  # you have opened it yourself
            return self.come_out()
        self.raise_behind(self.at_work)
        self.uncover(self.at_work, False)

    def come_out(self) -> None:
        """Everything goes to the window in front again."""
        self.at_work = 0
        if self._said[0]:
            ctypes.windll.user32.NotifyWinEvent(0x000B, ctypes.c_void_p(self._said[0]), 0, 0)  # EVENT_SYSTEM_MOVESIZEEND
            self._said = 0, 0.0

    def belongs_to(self, window: int, other: int) -> bool:
        """Is it a question or a menu of that window?"""
        return ctypes.windll.user32.GetAncestor(ctypes.c_void_p(window), 3) == other  # GA_ROOTOWNER

    def _menus(self, window: int) -> list[int]:
        """Its open menus and lists, which are windows of their own that belong to it."""
        return [w for w in self._popups(window) if self.belongs_to(w, window)]

    def _portrait(self, window: int) -> tuple[Image.Image, int, int]:
        """How a window looks, whatever lies on top of it, and where it is."""
        from ctypes import wintypes

        user32, gdi, r = ctypes.windll.user32, ctypes.windll.gdi32, wintypes.RECT()
        for function in (user32.GetDC, gdi.CreateCompatibleDC, gdi.CreateCompatibleBitmap, gdi.SelectObject):
            function.restype = ctypes.c_void_p
        user32.GetWindowRect(ctypes.c_void_p(window), ctypes.byref(r))
        wide, high = r.right - r.left, r.bottom - r.top
        screen = ctypes.c_void_p(user32.GetDC(None))
        paper = ctypes.c_void_p(gdi.CreateCompatibleDC(screen))
        sheet = ctypes.c_void_p(gdi.CreateCompatibleBitmap(screen, wide, high))
        try:
            gdi.SelectObject(paper, sheet)
            if not user32.PrintWindow(ctypes.c_void_p(window), paper, 2):  # PW_RENDERFULLCONTENT
                raise RuntimeError("Windows gave no picture of the window behind")
            head = (ctypes.c_uint32 * 10)(40, wide, 2**32 - high, 1 | 32 << 16)
            data = ctypes.create_string_buffer(wide * high * 4)
            gdi.GetDIBits(paper, sheet, 0, high, data, head, 0)
        finally:
            gdi.DeleteDC(paper)
            gdi.DeleteObject(sheet)
            user32.ReleaseDC(None, screen)
        left, top, right, bottom = self._box(window)  # without the invisible edge
        image = Image.frombuffer("RGB", (wide, high), data, "raw", "BGRX", 0, 1)
        return image.crop((left - r.left, top - r.top, right - r.left, bottom - r.top)), left, top

    def _as_if_in_front(self, image: Image.Image) -> None:
        """Put the job's window into a picture of the screen, on top of yours."""
        self.uncover(self.at_work, False)
        for window in (self.at_work, *reversed(self._menus(self.at_work))):
            portrait, left, top = self._portrait(window)
            if self._secret(window, self._title(window)):
                portrait = Image.new("RGB", portrait.size)
            image.paste(portrait, (left - self.bounds["left"], top - self.bounds["top"]))

    def _backstage_print(self) -> bytes:
        self.uncover(self.at_work, False)
        return self._portrait(self.at_work)[0].reduce(6).tobytes() + bytes(len(self._menus(self.at_work)))

    # ---- hands ---------------------------------------------------------------
    def _leave(self, window: int, message: int, first: int, second: int = 0) -> None:
        page = window if self._is_browser(window) else self._page_inside(window)
        if not page or not ctypes.windll.user32.PostMessageW(ctypes.c_void_p(page), message, ctypes.c_size_t(first), ctypes.c_ssize_t(second)):
            raise RuntimeError("the window doesn't take anything from behind")

    def _aim_behind(self, target, x: int, y: int) -> tuple[int, int]:
        """A page that lies behind tells late that something on it has moved. So it has to draw first, and then say the same place twice."""
        self.uncover(self.at_work)
        for _ in range(6):
            time.sleep(0.06)
            self._read_at = 0.0  # not what it said before
            target, point = self.locate(target)
            if point == (x, y):
                return point
            x, y = point
        raise RuntimeError(f"{target.name!r} keeps moving, so it was not clicked")

    def click_behind(self, window: int, x: int, y: int, button: str = "left", count: int = 1) -> None:
        from ctypes import wintypes

        user32, place, yours = ctypes.windll.user32, wintypes.POINT(x, y), self.in_front()
        self.uncover(window)
        user32.ScreenToClient(ctypes.c_void_p(window if self._is_browser(window) else self._page_inside(window)), ctypes.byref(place))
        where = (place.y & 0xFFFF) << 16 | place.x & 0xFFFF
        down, held = {"left": (0x0201, 1), "right": (0x0204, 2), "middle": (0x0207, 16)}[button]  # WM_LBUTTONDOWN and so on. Up is one more, twice is two more
        self._leave(window, 0x0200, 0, where)  # WM_MOUSEMOVE
        for i in range(count):
            self._leave(window, down + 2 * (i % 2), held, where)
            self._leave(window, down + 1, 0, where)
        self.pressed += 1
        if self._is_browser(window):  # Windows lets it come to the front if you have done nothing for minutes
            self._keep(yours, window, 0.15)
            self.uncover(window)

    def type_behind(self, window: int, text: str, still_ok=lambda: True) -> None:
        for i in range(0, len(text), 16):
            if not still_ok():
                raise InterruptedError("stopped")
            for char in text[i:i + 16]:
                if char in "\n\t\b":
                    self.key_behind(window, {"\n": 0x0D, "\t": 0x09, "\b": 0x08}[char])
                    continue
                units = char.encode("utf-16-le")
                for k in range(0, len(units), 2):
                    self._leave(window, 0x0102, int.from_bytes(units[k:k + 2], "little"), 1)  # WM_CHAR
            time.sleep(0.015)

    def key_behind(self, window: int, code: int) -> None:
        """One key by itself."""
        scan = ctypes.windll.user32.MapVirtualKeyW(code, 0) << 16 | (code in FAR) << 24 | 1
        self._leave(window, 0x0100, code, scan)  # WM_KEYDOWN
        self._leave(window, 0x0101, code, (scan | 0xC0000000) - (1 << 32))

    def keys_behind(self, window: int, combo: str) -> None:
        """A key, also together with Ctrl or Shift."""
        *held, last = self.parse_keys(combo)
        names = [getattr(k, "name", "").split("_")[0] for k in held]
        code = getattr(getattr(last, "value", last), "vk", None) or key_code(getattr(last, "char", None) or "\0")
        if not set(names) <= set(HELD) or not code or code == 0xFF or getattr(last, "name", "").split("_")[0] in ("cmd", "alt", "ctrl", "shift"):
            raise RuntimeError(f"{combo}: {IN_FRONT_ONLY}")
        if not names:
            return self.key_behind(window, code)
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        theirs, mine = user32.GetWindowThreadProcessId(ctypes.c_void_p(window), None), kernel32.GetCurrentThreadId()
        if theirs == user32.GetWindowThreadProcessId(ctypes.c_void_p(self.in_front().handle), None):
            raise RuntimeError(f"{combo}: {IN_FRONT_ONLY}")  # your window would take Ctrl for held down as well
        if not user32.AttachThreadInput(mine, theirs, True):
            raise RuntimeError(f"{combo}: {IN_FRONT_ONLY}")
        before, state = (ctypes.c_ubyte * 256)(), (ctypes.c_ubyte * 256)()
        try:
            user32.GetKeyboardState(before)
            user32.GetKeyboardState(state)
            for key in (k for name in names for k in HELD[name]):
                state[key] = 0x80
            user32.SetKeyboardState(state)
            self.key_behind(window, code)
            done = ctypes.c_size_t()  # wait until the window has taken them
            user32.SendMessageTimeoutW(ctypes.c_void_p(window), 0, None, None, 2, 1000, ctypes.byref(done))
            time.sleep(0.03)
        finally:
            user32.SetKeyboardState(before)
            user32.AttachThreadInput(mine, theirs, False)

    def new_tab_behind(self, window: int, url: str) -> None:
        """Nothing happens if this window has no tabs."""
        U, client, *_ = self._uia()
        named = lambda how, what: client.CreatePropertyCondition(how, what)
        root = client.ElementFromHandle(window)
        plus = root.FindFirst(U.TreeScope_Descendants, client.CreateAndCondition(named(U.UIA_ControlTypePropertyId, U.UIA_ButtonControlTypeId), client.CreateOrCondition(
            named(U.UIA_ClassNamePropertyId, "NewTabButton"), named(U.UIA_NamePropertyId, "New Tab"))))
        if not plus:
            return
        middle = lambda r: ((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        self.click_behind(window, *middle(plus.CurrentBoundingRectangle))
        time.sleep(0.4)
        bar = root.FindFirst(U.TreeScope_Descendants, named(U.UIA_ClassNamePropertyId, "OmniboxViewViews"))
        if not bar:
            return
        self.click_behind(window, *middle(bar.CurrentBoundingRectangle))
        self.type_behind(window, url)
        time.sleep(0.15)
        self.key_behind(window, 0x2E)  # Delete: without what Chrome has put after it by itself
        self.key_behind(window, 0x0D)

    def mark(self, target, all: bool = True) -> None:
        """Select everything in a field, or put the cursor at its end."""
        U = self._uia()[0]
        text = target.ref.GetCurrentPattern(U.UIA_TextPatternId).QueryInterface(U.IUIAutomationTextPattern).DocumentRange
        if not all:
            text.MoveEndpointByRange(U.TextPatternRangeEndpoint_Start, text, U.TextPatternRangeEndpoint_End)
        text.Select()

    def scroll_behind(self, window: int, dx: int, dy: int, x: int | None = None, y: int | None = None) -> None:
        """Chrome gives the wheel to whatever window lies under it, which is yours. So the page itself is told how far to go."""
        U, client, *_ = self._uia()
        left, top, right, bottom = self._box(window)
        x, y = (left + right) // 2 if x is None else x, (top + bottom) // 2 if y is None else y
        found = client.ElementFromHandle(window).FindAll(U.TreeScope_Descendants, client.CreatePropertyCondition(U.UIA_IsScrollPatternAvailablePropertyId, True))
        fits = []
        for item in (found.GetElement(i) for i in range(found.Length)):
            r, pattern = item.CurrentBoundingRectangle, item.GetCurrentPattern(U.UIA_ScrollPatternId).QueryInterface(U.IUIAutomationScrollPattern)
            if (pattern.CurrentVerticallyScrollable if dy else pattern.CurrentHorizontallyScrollable) and r.left <= x < r.right and r.top <= y < r.bottom:
                fits.append(((r.right - r.left) * (r.bottom - r.top), len(fits), pattern, r))
        self.uncover(window)
        yours = self.in_front()
        if not fits:
            return self.key_behind(window, {(0, 1): 0x21, (0, -1): 0x22, (-1, 0): 0x25, (1, 0): 0x27}[(dx > 0) - (dx < 0), (dy > 0) - (dy < 0)])
        _, _, pattern, r = min(fits)
        seen, at = (pattern.CurrentVerticalViewSize, pattern.CurrentVerticalScrollPercent) if dy else (pattern.CurrentHorizontalViewSize, pattern.CurrentHorizontalScrollPercent)
        shown = (r.bottom - r.top if dy else r.right - r.left) / self.enlarged
        hidden = shown * (100 / max(seen, 0.1) - 1)
        to = min(max(at + 100 * NOTCH * (-dy or dx) / max(hidden, 1), 0), 100)
        pattern.SetScrollPercent(*((-1, to) if dy else (to, -1)))
        self._keep(yours, window, 0.15)
        self.uncover(window)
