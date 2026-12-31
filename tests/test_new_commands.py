"""Commands that are done without the AI, the helpers in VS Code, and the test of a website. Doesn't touch the screen."""

import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from assistant import sitecheck
from assistant.coderchat import panel
from assistant.coders import Session, follow_codex
from assistant.desktop import Element, Node
from assistant.instant import one, several
from assistant.pick import pick


@pytest.mark.parametrize("said, tool, args", [
    ("reduce the volume to 20%", "sound", {"action": "set", "volume": 20}),
    ("ask Claude in VS Code to write tests for the basket", "tell_coder", {"whom": "claude"}),
    ("what did Codex say", "coder_says", {"whom": "codex"}),
    ("go to line 40", "in_editor", {"what": "line", "words": "40"}),
    ("click the second video", "click", {"name": "second video"}),
])
def test_plain_commands(said, tool, args):
    command = one(said)
    assert command.tool == tool and args.items() <= command.args.items(), command


def test_two_things_in_one_sentence():
    assert [part.tool for part, _ in several("open Notepad and type hello").parts] == ["open", "type_text"]
    assert not several("bread and butter")


def test_only_what_can_be_meant_in_one_way_is_clicked():
    made = [Element(i, "Hyperlink", name, (0, 100 * i, 50, 100 * i + 20)) for i, name in enumerate(["Paris at night 4 minutes", "Rome by day 9 minutes", "Delete the account", "More", "More"], 1)]
    assert pick("the second video", made).id == 2 and pick("paris at night", made).id == 1
    assert not pick("more", made) and not pick("account", made)


def test_what_is_half_written_for_a_helper_is_seen():
    node = lambda kind, name, box, *inside: Node(kind, name, box, "", None, False, list(inside))
    root = node("Window", "", (0, 0, 900, 900), node("Edit", "Message input", (500, 700, 800, 750), node("Text", "Please", (500, 700, 600, 720))), node("Button", "Send message", (760, 760, 790, 780)))
    box, written, send, busy = panel(root, "claude")
    assert box and written == "Please" and send and not busy
    assert panel(root, "codex")[0] is None


def test_codex_tells_when_it_is_done():
    session = Session(who="codex")
    for kind, more in (("task_started", {}), ("task_complete", {"last_agent_message": "All tests pass."})):
        follow_codex(session, {"type": "event_msg", "timestamp": "2026-12-31T12:00:00Z", "payload": {"type": kind, **more}})
    assert session.ended and session.said == "All tests pass."


class Tester(sitecheck.Testing):
    free = 0

    def check(self):
        pass

    async def _free_soon(self, wanted):
        return self.free


@pytest.mark.asyncio
@pytest.mark.parametrize("free", [0, 9999])  # without a browser, and with Chrome where there is one
async def test_a_website_with_a_broken_link(free):
    async def page(request):
        return web.Response(text='<html lang="en"><title>Shop</title><h1>Shop</h1><p>Hello</p><a href="/gone">Offers</a><a href="/logout">Log out</a><div style="width:900px">wide</div><script>console.error("no basket")</script></html>', content_type="text/html")
    left = []

    async def out(request):
        left.append(1)
        return web.Response(text="")
    app = web.Application()
    app.add_routes([web.get("/", page), web.get("/logout", out)])
    async with TestServer(app) as there:
        tester = Tester()
        tester.free = free
        told = await tester.do_test_website(str(there.make_url("/")))
    found = json.dumps(told["found"])
    assert "/gone doesn't open (404), linked from /" in found and not left, told
    if "careful" not in told:  # Chrome did it
        assert "no basket" in found and "too wide for a phone" in found, told
