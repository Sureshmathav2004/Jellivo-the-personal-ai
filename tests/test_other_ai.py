"""Can another AI use Jellivo's hands, and only as far as it may? Doesn't touch the screen, the mouse or the microphone."""

import asyncio
import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

from assistant.config import AI_KEY, Config
from assistant.desktop import Desktop
from assistant.memory import Memory
from assistant.server import Server

KEY = {"Authorization": "Bearer right"}


@pytest.fixture
def world(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"creature": "off", "hey": False}), "utf-8")
    return Server(Config(tmp_path), Desktop(), Memory(tmp_path / "memory.db"))


def with_jellivo(server, test):
    async def run():
        async with TestClient(TestServer(server.app)) as http:
            async def ask(method, headers=KEY, **params):
                answer = await http.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
                return (await answer.json())["result"] if answer.status == 200 else answer.status

            async def use(name, **args):
                return json.loads((await ask("tools/call", name=name, arguments=args))["content"][0]["text"])

            await test(http, ask, use)

    asyncio.run(run())


def test_only_with_the_key_and_only_on_this_laptop(world):
    async def test(http, ask, use):
        assert await ask("tools/list") == 403  # nobody has turned it on
        (world.config.data / AI_KEY).write_text("right")
        assert await ask("tools/list", {}) == await ask("tools/list", {"Authorization": "Bearer wrong"}) == 403
        assert await ask("tools/list", {"Authorization": "Bearer " + world.config["laptop_token"]}) == 403
        assert await ask("tools/list", KEY | {"Origin": "https://evil.example"}) == 403
        assert await ask("tools/list", KEY | {"Host": "laptop.tailnet.ts.net"}) == 403
        assert (await http.get("/mcp", headers=KEY)).status == 405
        assert len((await ask("tools/list"))["tools"]) == len(world.brain.lent) > 15
        (world.config.data / AI_KEY).unlink()
        assert await ask("tools/list") == 403

    with_jellivo(world, test)


def test_what_it_may_do(world):
    async def test(http, ask, use):
        (world.config.data / AI_KEY).write_text("right")
        tools, ran = world.brain.tools, []

        async def approved():
            await tools.approve("Send this?")
            return {"result": "sent"}

        async def looked():
            ran.append((tools.said, tools.sayings))
            return {"result": "done"}

        tools.do_undo, tools.do_laptop_status = approved, looked
        tools.said, tools.sayings = "send it", ["send it"]
        assert await use("laptop_status") == {"result": "done"} and ran == [("", [])]  # what you said to Jellivo is no yes to it
        for name in ("recall", "run_command", "write_message", "claude_limit", "halt", "copied", "paste_copied"):
            assert "no tool called" in (await use(name))["error"]

        for name in ("copied", "paste_copied"):  # nor in a row of steps
            assert "can't be used" in str(await use("do_steps", steps=[{"tool": name, "args": {}}]))

        for yes in (True, False):  # it waits for your Allow
            step = asyncio.create_task(use("undo"))
            while not tools.pending:
                await asyncio.sleep(0.01)
            assert not step.done()
            tools.answer(next(iter(tools.pending)), yes)
            assert ("result" in await step) is yes

        world.brain.stop()
        tools.do_wait = lambda seconds: tools.hands(int)
        assert "pressed stop" in (await use("wait", seconds=1))["error"]
        tools.heard()  # you talk to Jellivo again
        world.brain._answering = asyncio.create_task(asyncio.sleep(9))
        assert "busy" in (await use("laptop_status"))["error"] and len(ran) == 1
        world.brain._answering.cancel()

    with_jellivo(world, test)
