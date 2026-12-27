"""“Tell me when it’s done”: keeps an eye on a download, a window or a command, on the laptop itself and without the AI."""

from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .desktop import TERMINALS, WINDOWS, Desktop, plain

HOW = ("download", "words_appear", "words_go", "progress", "window_closes", "command_ends")
UNFINISHED = (".crdownload", ".part", ".partial", ".download", ".opdownload")  # what browsers call a file while it is still coming
LOOK_SECONDS = 3
LONGEST_SECONDS = 86400
SHELLS = {"cmd.exe", "powershell.exe", "pwsh.exe", "bash.exe", "wsl.exe", "conhost.exe", "openconsole.exe", "windowsterminal.exe", "sh", "bash"}
WINDOWS_OF_SHELLS = {"conhost.exe", "openconsole.exe", "windowsterminal.exe"}


class Lost(RuntimeError):
    """It can’t be told any more whether it is done."""


def downloads() -> Path:
    if WINDOWS:
        import ctypes
        from ctypes import wintypes

        class Guid(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

        folder, found = Guid(0x374DE290, 0x123F, 0x4565, (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B)), ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(found)) == 0:  # you may have moved it
            path = Path(found.value)
            ctypes.windll.ole32.CoTaskMemFree(found)
            return path
    return Path.home() / "Downloads"


def files(folder: Path) -> dict[int, str]:
    """By the number that a file keeps when it gets another name."""
    found = {}
    for entry in os.scandir(folder):
        try:
            if entry.is_file():
                found[os.stat(entry.path).st_ino] = entry.name
        except OSError:
            continue  # it was renamed just now
    return found


def coming(name: str) -> bool:
    return name.lower().endswith(UNFINISHED)


def real_name(name: str) -> str:
    return name if not coming(name) else name.rpartition(".")[0]


class Watcher:
    def __init__(self, desktop: Desktop):
        self.desktop = desktop
        self.thread = ThreadPoolExecutor(1, "watch")  # reading a window must not hold up the hands
        self.folder = downloads
        self._missing: dict[int, int] = {}  # how often in a row something wasn't there

    # ---- beginning -----------------------------------------------------------
    def begin(self, how: str, words: str = "", window: str = "") -> tuple[dict, str]:
        """What to keep an eye on, and how to call it. Raises when there is nothing to watch."""
        import psutil

        boot = psutil.boot_time()
        if how == "download":
            folder = self.folder()
            now = {n: name for n, name in files(folder).items() if coming(name)}
            if not now:
                raise LookupError(f"no download is running in {folder}")
            names = [real_name(name) for name in now.values()]
            known = [n for n in names if not n.lower().startswith("unconfirmed")]
            return {"folder": str(folder), "files": {str(n): name for n, name in now.items()}}, f"“{known[0]}”" if len(now) == 1 and known else "the download" if len(now) == 1 else f"all {len(now)} downloads"
        handle, title, program = self._window(window)
        if how == "command_ends":
            if program not in TERMINALS:
                raise LookupError("that window is no terminal")
            running = self._commands(handle)
            if not running:
                raise LookupError("I can’t tell which command is running in that window. Use words_appear or words_go instead, with words that will show "
                                  "that it is done")
            return {"boot": boot, "running": running}, title
        if how != "window_closes":
            written, bars = self.desktop.look_into(handle)
            there = plain(words) in plain(written)
            if how in ("words_appear", "words_go") and not plain(words):
                raise ValueError("give the words to look for")
            if how == "words_appear" and there:
                raise ValueError(f"“{words}” is there already. Choose words that only show up when it is done")
            if how == "words_go" and not there:
                raise ValueError(f"“{words}” isn’t written in that window. Choose words that are there now and go away when it is done")
            if how == "progress" and not [b for b in bars if b[1] and b[0] < b[1]]:
                raise ValueError("that window shows no progress bar that Windows can read. Choose words instead")
        return {"boot": boot, "handle": handle, "words": words}, title

    def _window(self, part: str) -> tuple[int, str, str]:
        d = self.desktop
        if not part:
            front = d.in_front()
            return front.handle, front.title, front.process
        hit = next(((h, t) for h, t in d.windows() if part.lower() in t.lower()), None)
        if not hit:
            raise LookupError(f"no open window called {part!r}. Open: " + "; ".join(t for _, t in d.windows()[:12]))
        return *hit, d._program(hit[0])

    @staticmethod
    def _commands(handle: int) -> list[list]:
        """The programs that were started in this terminal and still run."""
        import ctypes

        import psutil

        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(handle), ctypes.byref(pid))
        def running(shell) -> list[list]:
            return [[p.pid, p.create_time()] for p in shell.children(recursive=True) if p.name().lower() not in SHELLS]

        owner = psutil.Process(pid.value)
        if found := running(owner):
            return found
        # Windows Terminal also shows shells that were started elsewhere. Those have a console of their own.
        title, shells = ctypes.create_unicode_buffer(300), []
        ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(handle), title, 300)
        for shell in psutil.process_iter(["name"]):
            if shell.info["name"].lower() in SHELLS - WINDOWS_OF_SHELLS:
                try:
                    if any(c.name().lower() == "conhost.exe" for c in shell.children()) and running(shell):
                        shells.append(shell)
                except psutil.Error:
                    continue  # it has just ended
        named = [s for s in shells if any(c.name().lower().removesuffix(".exe") in title.value.lower() for c in s.children() if c.name().lower() not in SHELLS)]
        return running((named or shells)[0]) if len(named or shells) == 1 else []

    # ---- looking again -------------------------------------------------------
    def check(self, watch: dict) -> str | None:
        """What to say, once it is done. Raises Lost when that can't be told any more."""
        import psutil

        how, args, about = watch["how"], watch["args"], watch["what"]
        if time.time() - watch["since"] > LONGEST_SECONDS:
            raise Lost(f"I’ve waited a whole day for this, so I stopped: {about}")
        if how == "download":
            return self._download(args)
        if abs(psutil.boot_time() - args["boot"]) > 60:
            raise Lost(f"The laptop was restarted, so I can’t tell you about this any more: {about}")
        if how == "command_ends":
            running = [p for p in args["running"] if psutil.pid_exists(p[0]) and self._same(p)]
            return None if running else about
        if not self.desktop.still_open(args["handle"]):
            if how == "window_closes":
                return about
            raise Lost(f"The window was closed, so I can’t tell you about this any more: {about}")
        if how == "window_closes":
            return None
        written, bars = self.desktop.look_into(args["handle"])
        there = plain(args["words"]) in plain(written)
        done = there if how == "words_appear" else not there if how == "words_go" else not [b for b in bars if b[1] and b[0] < b[1]]
        if how == "words_appear" and done:
            return about
        # Something can be away for a moment, while a page draws itself anew.
        self._missing[watch["id"]] = self._missing.get(watch["id"], 0) + 1 if done and written.count("\n") > 1 else 0
        return about if self._missing[watch["id"]] >= 2 else None

    @staticmethod
    def _same(process: list) -> bool:
        import psutil

        try:
            return abs(psutil.Process(process[0]).create_time() - process[1]) < 1
        except psutil.Error:
            return False

    @staticmethod
    def _download(args: dict) -> str | None:
        folder, now = Path(args["folder"]), files(Path(args["folder"]))
        still = [now[int(n)] for n in args["files"] if coming(now.get(int(n), ""))]
        if still:
            for n in args["files"]:  # its real name is often only known later
                args["files"][n] = now.get(int(n), args["files"][n])
            return None
        came, failed = [], []
        for number, name in args["files"].items():
            end = now.get(int(number)) or (real_name(name) if (folder / real_name(name)).exists() else "")
            (came if end else failed).append(end or real_name(name))
        if not came:
            raise Lost(f"The download “{failed[0]}” stopped before it was complete." if len(failed) == 1 else "The downloads stopped before they were complete.")
        listed = " and ".join(f"“{n}”" for n in came) if len(came) < 3 else f"All {len(came)} files"
        return f"{listed} {'has' if len(came) == 1 else 'have'} finished downloading." + (f" “{failed[0]}” didn’t." if failed else "")


ASKED = (r"(?:(?:tell|let|notify|ping|alert|inform|message) me(?: know)?|give me a (?:shout|ping)|say (?:it|so)) (?:when|once|as soon as) "
         r"(?:(?:the|this|that|my|these|all|those) )*(?:file )?downloads?(?:'s)?(?: (?:is|are|has|have))?(?: (?:finish(?:es|ed)?|done|completed?|ready|over|through|finish(?:ed)? downloading))+")


def sentence(what: str) -> str:
    text = " ".join(what.split()).strip(" .")
    return re.sub(r"^\w", lambda m: m[0].upper(), text)
