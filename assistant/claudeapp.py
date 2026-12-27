"""Asking something in the Claude app, waiting for its answer and handing that back."""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field

from .behind import Behind
from .desktop import Element, Node

COMPOSER = re.compile(r"(?:write|type|enter) (?:your |a )?(?:prompt|message|reply).*|(?:reply|message|prompt|chat)\b.*(?:claude|\.\.\.|…).*|how can .*help.*|what.*(?:help|know|today).*", re.I)
NEW = re.compile(r"(?:start )?(?:a )?new (?:chat|conversation)\b.*", re.I)
SEND = re.compile(r"send(?: message)?|submit", re.I)
STOP = re.compile(r"stop(?: (?:response|generating|claude|answering))?|interrupt.*", re.I)
SIGN_IN = re.compile(r"(?:log ?in|sign ?in|continue with (?:google|email|apple|sso)|get started)\b.*", re.I)
LIMIT = re.compile(r".*(?:(?:usage|message|5-hour|weekly|session) limit (?:reached|hit)|you.ve (?:reached|hit) (?:your|the) .*limit|out of (?:free )?messages|limit (?:will )?resets?).*", re.I)
TROUBLE = re.compile(r".*(?:something went wrong|couldn.t (?:connect|send)|can.t reach claude|failed to (?:send|fetch)|overloaded|you.re offline|no internet|connection (?:lost|error)).*", re.I)
SMALL_TALK = re.compile(r"copy|retry|edit|share|good response|bad response|give (?:positive|negative) feedback|read aloud|show (?:more|less)|claude (?:is ai and )?can make mistakes.*|"
                        r"please double.check.*|thought (?:for|process).*|thinking.*|claude responded:?|you said:?|\d{1,2}:\d\d(?: ?[ap]m)?|(?:opus|sonnet|haiku|fable) [\d.]+.*", re.I)
STARTS_SECONDS, ANSWER_SECONDS, QUIET_SECONDS = 25, 240, 1.2


@dataclass
class Page:
    composer: Node | None = None
    written: str = ""
    new: Node | None = None
    send: Node | None = None
    busy: bool = False
    texts: list[Node] = field(default_factory=list)  # what is said in the chat, from top to bottom
    sign_in: bool = False
    limit: str = ""
    trouble: str = ""


def look(root: Node) -> Page:
    page, everything = Page(), []

    def visit(node: Node, skip: bool) -> None:
        skip = skip or node.kind in ("Edit", "Button", "TabItem", "MenuItem", "Hyperlink") and node is not root
        everything.append((node, skip))
        for child in node.children:
            visit(child, skip)

    visit(root, False)
    shown = [n for n, _ in everything if not n.hidden and n.box[2] > n.box[0]]
    fields = [n for n in shown if n.kind == "Edit"]
    page.composer = max((n for n in fields if COMPOSER.fullmatch(n.name)), key=lambda n: n.box[1], default=None)
    page.new = next((n for n in shown if n.kind in ("Hyperlink", "Button", "ListItem", "MenuItem") and NEW.fullmatch(n.name)), None)
    page.busy = any(n.kind == "Button" and STOP.fullmatch(n.name) for n in shown)
    page.send = next((n for n in shown if n.kind == "Button" and SEND.fullmatch(n.name)), None)
    words = [n for n, skip in everything if n.kind == "Text" and n.name.strip() and not any(c.kind == "Text" for c in n.children) and not skip]
    page.limit = next((n.name.strip() for n in words if len(n.name) < 200 and LIMIT.fullmatch(n.name.strip())), "")
    page.trouble = next((n.name.strip() for n in words if len(n.name) < 200 and TROUBLE.fullmatch(n.name.strip())), "")
    if not page.composer:
        page.sign_in = any(SIGN_IN.fullmatch(n.name) for n in shown if n.kind in ("Button", "Hyperlink"))
        return page
    page.written = " ".join(n.name.strip() for n in page.composer.walk() if n.kind == "Text" and not any(c.kind == "Text" for c in n.children) and not COMPOSER.fullmatch(n.name.strip())).strip()
    left, top, right, _ = page.composer.box
    page.texts = [n for n in words if left - 80 <= n.box[0] <= right + 40 and n.box[1] < top]  # the list of older chats is at the side
    return page


def flat(text: str) -> str:
    return "".join(re.findall(r"\w", text.casefold()))


def answer(page: Page, question: str) -> str | None:
    """What stands below the last time that this was asked. None: the question isn't there yet."""
    want, texts = flat(question), [n for n in page.texts if not SMALL_TALK.fullmatch(n.name.strip())]
    at = None
    for i, node in enumerate(texts):  # a long question comes in several pieces
        piece = flat(node.name)
        if piece and (piece == want or len(piece) > 11 and piece in want):
            at = i
    if at is None:
        return None
    while at + 1 < len(texts) and flat(texts[at + 1].name) in want and texts[at + 1].name.strip() in question:  # the short lines at its end
        at += 1
    lines, last = [], None
    for node in texts[at + 1:]:
        if last and abs(node.box[1] - last.box[1]) < 6:
            lines[-1] += ("" if lines[-1].endswith(" ") or node.name[:1] in " .,;:!?)" else " ") + node.name
        else:
            lines.append(node.name)
        last = node
    return "\n".join(line.strip() for line in lines).strip()


class Asking(Behind):
    """The part of the tools that talks to the Claude app."""

    def _claude_window(self) -> int:
        d = self.desktop
        return next((h for h, t in d.windows() if t != d.own_title and d._program(h) == "claude.exe"), 0)

    async def _claude_page(self, right=lambda p: True, seconds: float = 3) -> Page:
        end = time.monotonic() + seconds
        while True:
            self.check()
            page = look(await self.hands(self.desktop.tree, self._claude))
            if right(page) or time.monotonic() > end:
                return page
            await asyncio.sleep(0.15)

    async def _claude_press(self, node: Node) -> None:
        """Whoever presses looks afterwards whether it worked: the page may just have changed, and then this button is gone."""
        d, target = self.desktop, Element(0, node.kind, node.name, node.box, node.ref, self._claude)
        if self._claude_behind:
            return await self.hands(d.click_behind, self._claude, *target.center)
        try:
            if not await self.hands(d.enter_field if node.kind == "Edit" else d.press_control, target, *target.center):
                await self.hands(d.click, *target.center)
        except TimeoutError as error:
            print("claude app, press:", node.name[:40], error)

    async def do_ask_claude_app(self, text: str, same_chat: bool = False) -> dict:
        d, text = self.desktop, text.strip()
        if not text:
            raise ValueError("say what to ask")
        self._claude, yours = await self.hands(self._claude_window), await self.hands(d.in_front)
        if not self._claude:
            await self.act(d.open_app, "Claude", patience=6, here=False)
            end = time.monotonic() + STARTS_SECONDS
            while not (found := await self.hands(self._claude_window)):
                if time.monotonic() > end:
                    raise RuntimeError("the Claude app doesn’t open. Tell them so, and offer to answer yourself")
                await asyncio.sleep(0.3)
            self._claude = found
        # A new line takes Shift, and that can't be held for a window behind yours.
        self._claude_behind, _ = await self._reach(self._claude, "the Claude app") if d.own_pointer and "\n" not in text else (False, False)
        if self._claude_behind:
            await self._back_to(yours, self._claude)
        elif (await self.hands(d.in_front)).handle != self._claude:
            await self.hands(d._to_front, self._claude, "Claude")
        page = await self._claude_page(lambda p: p.composer or p.sign_in, STARTS_SECONDS)
        if not page.composer:
            raise RuntimeError("the Claude app isn’t signed in. They have to do that themselves" if page.sign_in else
                               "the Claude app is open, but I don’t find the box to write in. Look at the screen, and do it by hand")
        if not same_chat and (len(page.texts) > 2 or page.written):  # never into a conversation that they are having
            if not page.new:
                raise RuntimeError("I don’t find New chat in the Claude app. Look at the screen, open a new chat there, and call this again with same_chat")
            old = [n.name for n in page.texts]
            for seconds in (3, 6):
                await self._claude_press(page.new)
                page = await self._claude_page(lambda p: p.composer and not p.written and [n.name for n in p.texts] != old and len(p.texts) <= 2, seconds)
                if not page.new or [n.name for n in page.texts] != old:
                    break
            if len(page.texts) > 2 and [n.name for n in page.texts] == old:
                raise RuntimeError("the new chat didn’t open in the Claude app, so nothing was asked. Look at the screen")
        if page.written:
            raise RuntimeError(f"something half-written is in the box of the Claude app: “{page.written[:200]}”. Nothing was asked. Ask them what to do with it")
        for _ in range(2):  # a page that has just come may put another box there
            if self._claude_behind:
                node = page.composer
                await self._put_behind(self._claude, Element(0, node.kind, node.name, node.box, node.ref, self._claude), text)
            else:
                await self._claude_press(page.composer)
                await self.hands(self._write, text, True)
            page = await self._claude_page(lambda p: flat(p.written) == flat(text), 2)
            if page.written or not page.composer:
                break
        if flat(page.written) != flat(text):
            raise RuntimeError(f"the box says “{page.written[:200]}” now, which isn’t right. Look at the screen")
        before = answer(page, text)  # it may have been asked before in this chat
        await (self.hands(d.key_behind, self._claude, 0x0D) if self._claude_behind else self.hands(d.press, "enter"))
        page = await self._claude_page(lambda p: not p.written, 2)
        if page.written and page.send:  # there, Enter only begins a new line
            await self._claude_press(page.send)
            page = await self._claude_page(lambda p: not p.written, 3)
        if page.written:
            raise RuntimeError("it is written there but didn’t go. " + (page.limit or page.trouble or "Look at the screen"))
        self.did(f"asked the Claude app: {text[:80]}")
        if d.own_pointer:
            await self._back_to(yours, self._claude)  # you go on where you were while it answers
        end, last, since = time.monotonic() + ANSWER_SECONDS, "", time.monotonic()
        while True:
            page = await self._claude_page()
            now = answer(page, text) or ""
            if now != last or page.busy:
                last, since = now, time.monotonic()
            if last and last != before and time.monotonic() - since > QUIET_SECONDS:
                return {"result": "the Claude app has answered. Tell them the answer in a few sentences, in your own words. It stays there in full", "answer": last[:6000]}
            if not last and (page.limit or page.trouble) and time.monotonic() - since > 2:
                raise RuntimeError(f"it was asked, but the Claude app says: “{page.limit or page.trouble}”. Tell them, and offer to answer yourself")
            if time.monotonic() > end:
                return {"result": "it is still answering. Offer to tell them when it is done", "answer": last[:3000]}
            await asyncio.sleep(0.3)
