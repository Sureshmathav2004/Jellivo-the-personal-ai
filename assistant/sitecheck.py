"""Goes through a website the way a tester does first: every page once, on a large screen and on a phone's.

A Chrome without a window and with an empty profile opens the pages. It only looks: it clicks nothing, sends no form and signs in nowhere. Without the AI, so it costs nothing of the Claude plan."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

import aiohttp

from .desktop import WINDOWS

QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
PAGES, PAGE_SECONDS, ALL_SECONDS, NEEDS_MB = 12, 15, 120, 350
SLOW_SECONDS = 3
PHONE, LARGE = (375, 740, True), (1366, 768, False)
CHANGES = re.compile(r"log.?out|sign.?out|delete|remove|unsubscribe|cancel|checkout|/pay\b|download", re.I)  # an address that could do something
FILE = re.compile(r"\.(?:pdf|zip|png|jpe?g|gif|svg|webp|mp4|mp3|docx?|xlsx?|css|js|json|xml|ico|txt)$", re.I)
PORTS = (3000, 5173, 8501, 8000, 8080, 5000, 4200, 4321, 5500)
LOOK = """(() => {
  const seen = e => { const b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && getComputedStyle(e).visibility !== 'hidden' }
  const name = e => (e.getAttribute('aria-label') || e.title || e.innerText || e.value || (e.querySelector('img[alt]') || {}).alt || '').trim()
  const field = e => e.labels && e.labels.length || e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || e.title || e.placeholder
  return JSON.stringify({
    title: document.title, lang: document.documentElement.lang, heads: document.querySelectorAll('h1').length, words: (document.body && document.body.innerText || '').trim().slice(0, 300),
    links: [...document.querySelectorAll('a[href]')].map(a => [a.href, name(a).slice(0, 60)]),
    dead: [...document.querySelectorAll('a')].filter(a => seen(a) && (!a.getAttribute('href') || a.getAttribute('href') === '#') && !a.onclick).map(a => name(a).slice(0, 40)),
    pictures: [...document.images].filter(i => i.complete && !i.naturalWidth && i.src).map(i => i.src), unnamed: [...document.images].filter(i => !i.hasAttribute('alt')).length,
    boxes: [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]),select,textarea')].filter(e => seen(e) && !field(e)).map(e => e.name || e.id || e.type),
    buttons: [...document.querySelectorAll('button,[role=button]')].filter(e => seen(e) && !name(e)).length, forms: document.forms.length,
    wide: document.documentElement.scrollWidth, password: !!document.querySelector('input[type=password]')})
})()"""


@dataclass
class Seen:
    address: str
    took: float = 0
    status: int = 0
    about: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)  # what the page itself complains about
    missing: list[str] = field(default_factory=list)  # what it asked for and didn't get
    wide: int = 0  # how much it is wider than a phone
    trouble: str = ""


def full(address: str) -> str:
    address = re.sub(r"^((?:https?://)?)local ?host(?: port)?[ :]+(?=\d)", r"\1localhost:", address.strip(), flags=re.I)  # as it is said
    if re.match(r"(?!https?:)[a-z]+:/", address, re.I):
        raise ValueError(f"{address!r} is no address of a website")
    if not re.match(r"https?://", address, re.I):
        address = ("http://" if re.match(r"(?:localhost|127\.|\[?::1|192\.168\.|10\.)", address) else "https://") + address
    parts = urlsplit(address)
    if not parts.hostname or parts.username:
        raise ValueError(f"{address!r} is no address of a website")
    return address


def short(address: str) -> str:
    parts = urlsplit(address)
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


class Browser:
    """A Chrome that is told what to do over its own line for testing."""

    def __init__(self, program: str):
        self.program, self.folder = program, Path(tempfile.mkdtemp(prefix="site-"))
        self.process = self.http = self.line = self.listens = None
        self.count, self.waiting, self.heard = 0, {}, lambda method, about: None
        self.page = ""

    async def __aenter__(self) -> Browser:
        try:
            self.process = subprocess.Popen([self.program, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.folder}", "--mute-audio", "--no-first-run", "--no-default-browser-check", "--disable-sync",
                                             "--disable-extensions", "--disable-background-networking", "--disable-component-update", "--disable-gpu", "--renderer-process-limit=1", *(["--no-sandbox"] if sys.platform == "linux" else []), "about:blank"],
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **QUIET)
            port, end = self.folder / "DevToolsActivePort", time.monotonic() + 30
            while not port.exists() or len(port.read_text().split()) < 2:
                if time.monotonic() > end or self.process.poll() is not None:
                    raise RuntimeError("the browser for the test didn't start")
                await asyncio.sleep(0.1)
            number, way = port.read_text().split()[:2]
            self.http = aiohttp.ClientSession(trust_env=False)
            self.line = await self.http.ws_connect(f"ws://127.0.0.1:{number}{way}", max_msg_size=0)
            self.listens = asyncio.create_task(self._listen())
            target = (await self.do("Target.createTarget", {"url": "about:blank"}, page=False))["targetId"]
            self.page = (await self.do("Target.attachToTarget", {"targetId": target, "flatten": True}, page=False))["sessionId"]
            for part in ("Page", "Runtime", "Network", "Log"):
                await self.do(f"{part}.enable")
        except BaseException:
            await self.__aexit__()
            raise
        return self

    async def __aexit__(self, *_) -> None:
        if self.listens:
            self.listens.cancel()
        if self.http:
            await self.http.close()
        if self.process:
            import psutil

            try:
                family = [*psutil.Process(self.process.pid).children(recursive=True), psutil.Process(self.process.pid)]
            except psutil.Error:
                family = []
            for p in family:
                try:
                    p.kill()
                except psutil.Error:
                    pass
            await asyncio.to_thread(psutil.wait_procs, family, 5)
        await asyncio.to_thread(shutil.rmtree, self.folder, True)

    async def _listen(self) -> None:
        async for message in self.line:
            if message.type != aiohttp.WSMsgType.TEXT:
                break
            told = json.loads(message.data)
            if (waits := self.waiting.pop(told.get("id"), None)) and not waits.done():
                waits.set_result(told)
            elif told.get("method") and told.get("sessionId") == self.page:
                self.heard(told["method"], told.get("params") or {})
        for waits in self.waiting.values():
            if not waits.done():
                waits.set_result({"error": {"message": "the browser for the test has ended"}})

    async def do(self, method: str, about: dict | None = None, page: bool = True) -> dict:
        self.count += 1
        waits = self.waiting[self.count] = asyncio.get_running_loop().create_future()
        await self.line.send_json({"id": self.count, "method": method, "params": about or {}, **({"sessionId": self.page} if page else {})})
        told = await asyncio.wait_for(waits, PAGE_SECONDS)
        if "error" in told:
            raise RuntimeError(f"{method}: {told['error'].get('message')}")
        return told.get("result") or {}

    async def screen(self, wide: int, high: int, phone: bool) -> None:
        await self.do("Emulation.setDeviceMetricsOverride", {"width": wide, "height": high, "deviceScaleFactor": 1, "mobile": phone})

    async def look(self) -> dict:
        return json.loads((await self.do("Runtime.evaluate", {"expression": LOOK, "returnByValue": True}))["result"].get("value") or "{}")


async def visit(browser: Browser, address: str) -> Seen:
    seen, loaded, asked, quiet = Seen(address), asyncio.Event(), {}, [time.monotonic()]

    def heard(method: str, about: dict) -> None:
        if method == "Page.loadEventFired":
            loaded.set()
        elif method == "Runtime.exceptionThrown":
            details = about.get("exceptionDetails") or {}
            seen.errors.append(str((details.get("exception") or {}).get("description") or details.get("text") or "error").splitlines()[0][:200])
        elif method == "Runtime.consoleAPICalled" and about.get("type") == "error":
            seen.errors.append(" ".join(str(a.get("value") or a.get("description") or "") for a in about.get("args") or []).strip().splitlines()[0][:200] if about.get("args") else "error")
        elif method == "Network.requestWillBeSent":
            asked[about["requestId"]], quiet[0] = about["request"]["url"], time.monotonic()
        elif method == "Network.responseReceived":
            answer, quiet[0] = about["response"], time.monotonic()
            if about.get("type") == "Document" and not seen.status:
                seen.status = answer["status"]
            elif answer["status"] >= 400:
                seen.missing.append(f"{answer['url'][:160]} ({answer['status']})")
        elif method == "Network.loadingFailed" and not about.get("canceled") and about["requestId"] in asked:
            seen.missing.append(f"{asked[about['requestId']][:160]} ({about.get('errorText', 'failed')})")

    browser.heard = heard
    began = time.monotonic()
    try:
        went = await browser.do("Page.navigate", {"url": address})
        if went.get("errorText"):
            seen.trouble = went["errorText"]
            return seen
        await asyncio.wait_for(loaded.wait(), PAGE_SECONDS)
    except (TimeoutError, asyncio.TimeoutError):
        seen.trouble = f"not loaded after {PAGE_SECONDS} seconds"
    seen.took = time.monotonic() - began
    while time.monotonic() - quiet[0] < 0.5 and time.monotonic() - began < PAGE_SECONDS:  # what it still fetches by itself
        await asyncio.sleep(0.1)
    seen.about = await browser.look()
    await browser.screen(*PHONE)
    await asyncio.sleep(0.2)
    seen.wide = max((await browser.look()).get("wide", 0) - PHONE[0], 0)  # there, the window grows with a page that is too wide
    await browser.screen(*LARGE)
    return seen


class Words(HTMLParser):
    """What a page consists of, without a browser."""

    def __init__(self):
        super().__init__()
        self.about, self.parts, self.within = {"links": [], "dead": [], "words": "", "title": "", "lang": "", "heads": 0, "unnamed": 0}, [], ""

    def handle_starttag(self, tag, attrs):
        given = dict(attrs)
        if tag in ("a", "title", "script", "style"):
            self.within = tag
        if tag == "a":
            self.about["links"].append([given["href"], ""]) if given.get("href") else None
        elif tag == "html":
            self.about["lang"] = given.get("lang") or ""
        elif tag == "h1":
            self.about["heads"] += 1
        elif tag == "img":
            self.about["unnamed"] += "alt" not in given
        if (part := given.get("href") if tag == "link" and "stylesheet" in (given.get("rel") or "") else given.get("src") if tag in ("img", "script") else "") and not part.startswith("data:"):
            self.parts.append(part)

    def handle_endtag(self, tag):
        self.within = "" if tag == self.within else self.within

    def handle_data(self, text):
        if self.within == "title":
            self.about["title"] += text
        elif self.within not in ("script", "style"):
            self.about["words"] = (self.about["words"] + " " + text.strip()).strip()[:300]
        if self.within == "a" and self.about["links"]:
            self.about["links"][-1][1] += text.strip()[:60]


async def fetch(http: aiohttp.ClientSession, address: str, known: dict[str, int]) -> Seen:
    """A page and its parts as they come from the server: needs almost no memory, but sees no scripts and no layout."""
    seen, began = Seen(address), time.monotonic()
    try:
        async with http.get(address) as answer:
            seen.status, kind = answer.status, answer.content_type
            text = (await answer.content.read(3_000_000)).decode(answer.charset or "utf-8", "replace") if kind == "text/html" else ""
        seen.took = time.monotonic() - began
        page = Words()
        page.feed(text)
        seen.about = page.about
        for part in dict.fromkeys(urljoin(address, p) for p in page.parts[:40]):
            if part.startswith("http") and part not in known:
                try:
                    async with http.get(part) as answer:
                        known[part] = answer.status
                except (aiohttp.ClientError, TimeoutError):
                    known[part] = 599
            if known.get(part, 0) >= 400:
                seen.missing.append(f"{part[:160]} ({known[part] if known[part] < 599 else 'no answer'})")
    except (aiohttp.ClientError, TimeoutError, LookupError) as error:
        seen.trouble = type(error).__name__ if not isinstance(error, TimeoutError) else f"not loaded after {PAGE_SECONDS} seconds"
    return seen


def next_ones(seen: Seen, start: str) -> list[tuple[str, str]]:
    """The other pages of the same site that it leads to, and what the link is called."""
    found, home = [], urlsplit(start)
    for address, name in seen.about.get("links") or []:
        address = urldefrag(urljoin(seen.address, address))[0]
        there = urlsplit(address)
        if (there.scheme, there.netloc) == (home.scheme, home.netloc) and not CHANGES.search(f"{address} {name}") and not FILE.search(there.path):
            found.append((address, name))
    return list(dict(found).items())


def report(pages: list[Seen], more: int, came_from: dict[str, str], light: bool = False) -> tuple[list[str], str]:
    """What is wrong, the worst first, and all of it as a text."""
    broken, errors, small = [], [], []
    for p in pages:
        at = short(p.address)
        if p.trouble or p.status >= 400:
            broken.append(f"{at} doesn't open ({p.trouble or p.status})" + (f", linked from {came_from[p.address]}" if p.address in came_from else ""))
            continue
        errors += [f"{at}: the page reports “{text}”" + (f", {n} times" if n > 1 else "") for text, n in list(Counter(p.errors).items())[:5]]
        broken += [f"{at}: missing {what}" for what in dict.fromkeys(p.missing) if not what.split(" (")[0].endswith("/favicon.ico")][:5]
        if p.took > SLOW_SECONDS:
            errors.append(f"{at}: slow, {p.took:.1f} seconds to load")
        if p.wide > 4:
            errors.append(f"{at}: too wide for a phone, by {p.wide} pixels")
        a = p.about
        if not a.get("words"):
            errors.append(f"{at}: the page is empty" + (" before its scripts run" if light else ""))
        for bad, text in ((a.get("dead"), "links that lead nowhere: " + ", ".join(f"“{d or 'without a name'}”" for d in (a.get("dead") or [])[:4])),
                          (a.get("boxes"), "boxes without a label: " + ", ".join((a.get("boxes") or [])[:5])), (a.get("buttons"), f"{a.get('buttons')} buttons without a name"),
                          (a.get("unnamed"), f"{a.get('unnamed')} pictures without a description"), (not a.get("title"), "no title"), (not a.get("heads"), "no main heading"),
                          (not a.get("lang"), "doesn't say its language")):
            if bad:
                small.append(f"{at}: {text}")
    found = broken + errors + small
    opened = [p for p in pages if not p.trouble and p.status < 400]
    text = [f"{len(opened)} of {len(pages)} pages opened" + (f". {more} more were not looked at." if more else ".")]
    for title, some in (("Broken", broken), ("Errors and layout", errors), ("Smaller things", small)):
        text += [f"\n## {title}\n", *([f"- {line}" for line in some] or ["Nothing found."])]
    text += ["\n## Pages\n", "| Page | Title | Seconds |", "|---|---|---|", *(f"| {short(p.address)} | {(p.about.get('title') or '').replace('|', ' ')[:60]} | {p.took:.1f} |" for p in pages)]
    text += ["\n## Not tested\n", "Signing in, sending forms, clicking buttons, links to other websites and other browsers than Chrome."
                                       + (" There was too little memory for a browser, so errors in scripts and the look on a phone were not tested either." if light else "")]
    return found, "\n".join(text)


def _answers(port: int) -> bool:
    with socket.socket() as line:
        line.settimeout(0.2)
        return line.connect_ex(("127.0.0.1", port)) == 0


def running() -> list[str]:
    """Websites that are being served on this laptop, by the ports that are usual for them."""
    import psutil

    try:
        there = {c.laddr.port for c in psutil.net_connections("tcp") if c.status == "LISTEN"}
    except psutil.Error:  # a Mac tells that only to its administrator
        there = {p for p in PORTS if _answers(p)}
    return [f"http://localhost:{p}" for p in PORTS if p in there]


class Testing:
    """The part of the tools that tests websites."""

    async def do_test_website(self, address: str = "", pages: int = PAGES, save_as: str = "") -> dict:
        if sys.platform == "darwin":
            from .mac.start import chrome
        else:
            from .__main__ import chrome

        if not address:
            served = await asyncio.to_thread(running)
            if len(served) != 1:
                raise LookupError(f"several are running here: {', '.join(served)}. Ask them which one" if served else "no website is running on this laptop. run_project starts theirs, or ask for the address")
            address = served[0]
        start = full(address)
        light = not (program := chrome()) or await self._free_soon(NEEDS_MB) < NEEDS_MB
        todo, came_from, done, end = [start], {}, [], time.monotonic() + ALL_SECONDS
        known, parts = {start, start.rstrip("/"), start.rstrip("/") + "/"}, {}
        async with (aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(PAGE_SECONDS)) if light else Browser(program)) as browser:
            if not light:
                await browser.screen(*LARGE)
            while todo and len(done) < min(max(int(pages), 1), 40) and time.monotonic() < end:
                self.check()
                seen = await (fetch(browser, todo.pop(0), parts) if light else visit(browser, todo.pop(0)))
                done.append(seen)
                if len(done) == 1 and seen.trouble:
                    raise RuntimeError(f"{start} doesn't open ({seen.trouble}). Is it running?")
                for there, name in next_ones(seen, start):
                    if there not in known:
                        known |= {there}
                        came_from[there] = short(seen.address)
                        todo.append(there)
        found, text = report(done, len(todo), came_from, light)
        out = {"result": f"tested {len(done)} pages, found {len(found)} things. Tell them the worst two or three in plain words" + ("" if save_as else ", and offer to save the whole report"), "found": found[:25],
               "not_tested": "signing in, sending forms and clicking through a task. Offer to try one of them on the screen: they say which"}
        if light:
            out["careful"] = "only links, pictures and speed were tested, because there is too little free memory for a hidden browser. Say so, and that errors in scripts and the look on a phone can be tested after closing an app"
        if len(done) == 1 and done[0].about.get("password"):
            out["careful"] = "there is only a page to sign in, and this test doesn't sign in"
        if save_as:
            made = await self.do_write_document(save_as, f"Tested: {start}, {time.strftime('%d %B %Y, %H:%M')}. {text}")
            out["saved"] = made["result"]
        return out
