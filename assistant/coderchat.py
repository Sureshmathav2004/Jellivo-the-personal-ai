"""Writes to Claude Code or Codex in VS Code for you, and says what they answered.

The box to write in is that of the panel in VS Code. The answers come from the files that both keep on this laptop (see coders.py), so nothing has to be read off the screen."""

from __future__ import annotations

import asyncio
import re
import time

from .behind import Behind
from .claudeapp import SEND, STOP, flat
from .coders import one_sentence
from .desktop import Element, Node
from .projects import in_window

NAMES = {"claude": "Claude Code", "codex": "Codex"}
BOXES = {"claude": re.compile(r"message input|(?:message|ask|reply to) claude\b.*", re.I),
         "codex": re.compile(r"(?:ask|message|tell) codex\b.*|codex\b.*(?:input|prompt|message).*|ask for follow.?up.*|describe (?:a|your|the) (?:task|next).*", re.I)}
EMPTY = re.compile(r"(?:(?:ctrl|⌘|cmd)?[ +]*esc to (?:focus|unfocus).*|queue (?:another|a) message.*|(?:ask|message|tell|reply to) (?:claude|codex)\b.*|ask for follow.?up.*|describe (?:a|your|the) (?:task|next).*|type .{0,40}(?:command|file).*)", re.I)
EDITOR = {"code.exe", "code - insiders.exe", "cursor.exe", "windsurf.exe", "vscodium.exe"}
READS_SECONDS = 6


def panel(root: Node, whom: str) -> tuple[Node | None, str, Node | None, bool]:
    """The box of this helper, what is written in it, its Send button, and whether it is at work."""
    shown = [n for n in root.walk() if not n.hidden and n.box[2] > n.box[0]]
    box = max((n for n in shown if n.kind in ("Edit", "Document") and BOXES[whom].fullmatch(n.name)), key=lambda n: n.box[1], default=None)
    if not box:
        return None, "", None, False
    left, right = box.box[0] - 60, box.box[2] + 60  # another panel can be beside it
    beside = [n for n in shown if n.kind == "Button" and left <= n.center[0] <= right]
    written = " ".join(n.name.strip() for n in box.walk() if n is not box and n.kind == "Text" and not any(c.kind == "Text" for c in n.children) and not EMPTY.fullmatch(n.name.strip())).strip()
    return box, written, next((n for n in beside if SEND.fullmatch(n.name)), None), any(STOP.fullmatch(n.name) for n in beside)


class Prompting(Behind):
    """The part of the tools that speaks with the helpers in VS Code."""

    async def _editors(self, project: str = "") -> list[tuple[int, str]]:
        """The windows of VS Code, the one that was in front last first. With a project: only those that show it."""
        d = self.desktop
        found = await self.hands(lambda: [(h, t) for h, t in d.windows() if d._program(h) in EDITOR])
        want = flat(project)
        return [(h, t) for h, t in found if not want or want in flat(in_window(t)) or want in flat(t)]

    async def do_tell_coder(self, text: str, whom: str = "claude", project: str = "") -> dict:
        d, text, whom = self.desktop, text.strip(), "codex" if "codex" in whom.lower() else "claude"
        who = NAMES[whom]
        if not text:
            raise ValueError(f"say what {who} is to do")
        windows = await self._editors(project)
        if not windows:
            raise LookupError(f"no window of VS Code shows {project!r}. open_project opens it" if project else "VS Code isn't open. open_project opens their project")
        found, end = None, time.monotonic() + READS_SECONDS
        while not found:
            for handle, title in windows[:4]:
                self.check()
                box, written, send, busy = panel(await self.hands(d.tree, handle), whom)
                if box:
                    found = handle, title
                    break
            else:
                if time.monotonic() > end:
                    raise LookupError(f"the panel of {who} isn't open in VS Code, so nothing was written. Look at the screen and open it, its button is at the top right of the editor or in the bar at the side. Then call this again")
                await asyncio.sleep(0.4)
        handle, title = found
        if written:
            raise RuntimeError(f"something half-written is in the box of {who}: “{written[:200]}”. Nothing was sent. Ask them what to do with it")
        if (await self.hands(d.in_front)).handle != handle:
            await self.hands(d._to_front, handle, title)
        for _ in range(2):  # right after it came to the front, the first click may be lost
            await self._press_node(handle, box)
            await self.hands(self._write, text, True)
            box, written, send, busy = await self._panel_until(handle, whom, lambda w: flat(w) == flat(text), 2)
            if written or not box:
                break
        if flat(written) != flat(text):
            raise RuntimeError(f"the box of {who} says “{written[:200]}” now, which isn't right, so it wasn't sent. Look at the screen")
        self.check()
        await self.hands(d.press, "enter")
        box, written, send, _ = await self._panel_until(handle, whom, lambda w: not w, 2)
        if written and send:  # there, Enter only begins a new line
            await self._press_node(handle, send)
            box, written, send, _ = await self._panel_until(handle, whom, lambda w: not w, 3)
        if written:
            raise RuntimeError(f"it is written in the box of {who} but didn't go. Look at the screen")
        where = in_window(title)
        self.did(f"told {who}{f' in {where}' if where else ''}: {text[:80]}")
        return {"result": f"{who} has it{f' in {where}' if where else ''}" + (", and takes it up after what it is doing now" if busy else "")}

    async def _press_node(self, handle: int, node: Node) -> None:
        d, target = self.desktop, Element(0, node.kind, node.name, node.box, node.ref, handle)
        try:
            if await self.hands(d.enter_field if node.kind != "Button" else d.press_control, target, *target.center):
                return
        except TimeoutError as error:
            print("coder, press:", node.kind, error)
        await self.hands(d.click, *target.center)

    async def _panel_until(self, handle: int, whom: str, right, seconds: float) -> tuple[Node | None, str, Node | None, bool]:
        end = time.monotonic() + seconds
        while True:
            self.check()
            now = panel(await self.hands(self.desktop.tree, handle), whom)
            if now[0] and right(now[1]) or time.monotonic() > end:
                return now
            await asyncio.sleep(0.12)

    async def do_coder_says(self, whom: str = "", project: str = "") -> dict:
        """How far they are, and the last thing they said."""
        await asyncio.get_running_loop().run_in_executor(self.watcher.thread, lambda: self.coders.read(long_ago=True))
        want, some = flat(project), list(self.coders.sessions.values())
        some = [s for s in some if (not whom or s.who == ("codex" if "codex" in whom.lower() else "claude")) and (not want or want in flat(s.project)) and (s.said or s.began)]
        if not some:
            raise LookupError("nothing has been going on there today, as far as their files on this laptop tell. If they mean another window, look at the screen")
        shown = [flat(in_window(t)) for _, t in await self._editors()]
        s = max(some, key=lambda s: (bool(s.began and not s.ended), not want and flat(s.project) in shown[:1], s.last))
        who, asks = NAMES[s.who], next((q for _, _, q in s.waits.values() if q), "")
        state = "asks something" if asks else "is still at work" if s.began and not s.ended else "has finished"
        short = asks or one_sentence(s.said)
        out = {"result": f"{who} {state}{f' in {s.project}' if s.project else ''}. {short}".strip(), "who": who, "project": s.project, "state": state}
        if s.said:
            out["last_words"] = s.said[-4000:]
        return out

    async def do_in_editor(self, what: str, words: str) -> dict:
        """Not for the AI: to a line, a file, or whatever is written somewhere in the project, with the keys of VS Code."""
        d, (keys, kind) = self.desktop, {"line": ("ctrl+g", "line"), "file": ("ctrl+p", "file"), "everywhere": ("ctrl+shift+f", "search")}[what]
        before = await self.hands(d.focused)
        await self.hands(d.press, keys)
        end = time.monotonic() + 2
        while not (now := await self.hands(d.focused)).get("text_field") or now == before:  # its box has to be there first, or the words land in the code
            self.check()
            if time.monotonic() > end:
                raise LookupError(f"the box for the {kind} didn't open in VS Code, so nothing was typed. Look at the screen")
            await asyncio.sleep(0.05)
        await self.hands(d.press, "ctrl+a")
        await self.hands(self._write, words)
        if what == "file":
            await asyncio.sleep(0.35)  # it looks for it while you type
        await self.hands(d.press, "enter")
        self.did(f"went to {kind} {words}", minor=True)
        return await self.seen(f"typed {words!r} there and pressed Enter")
