"""A phone whose connection breaks while you talk to it. Doesn't touch the screen, the mouse or the microphone."""

import asyncio
import json

from aiohttp.test_utils import TestClient, TestServer

from assistant.config import Config
from assistant.desktop import Desktop
from assistant.memory import Memory
from assistant.server import Server


def test_a_phone_that_comes_back_goes_on_and_gets_what_it_missed(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"creature": "off", "hey": False, "mind": "codex"}), "utf-8")
    server = Server(Config(tmp_path), Desktop(), Memory(tmp_path / "memory.db"))
    voices = []

    async def set_voice(on):
        voices.append(on)

    server.brain.set_voice = set_voice

    async def run():
        async with TestClient(TestServer(server.app)) as http:
            async def phone(**more):
                ws = await http.ws_connect("/ws", headers={"User-Agent": "iPhone"})
                await ws.send_json({"t": "hello", "token": server.config["phone_token"], **more})
                return ws, await until(ws, "welcome")

            async def until(ws, kind):
                while (m := await ws.receive_json(timeout=5))["t"] != kind:
                    pass
                return m

            first, welcome = await phone()
            assert welcome["role"] == "phone" and welcome["missed"] == []
            await first.send_json({"t": "voice", "on": True, "n": "a"})
            await until(first, "got")
            await first.close()
            while server.speaker:
                await asyncio.sleep(0.01)
            server.broadcast({"t": "note", "text": "It is done"})

            second, welcome = await phone(seen=welcome["n"])
            assert [m["text"] for m in welcome["missed"]] == ["It is done"]
            await second.send_json({"t": "voice", "on": True, "again": True})
            assert (await until(second, "go_on"))["got"] == 0
            assert server.speaker and voices == [True]  # it never stopped
            await second.send_json({"t": "ping"})
            assert await until(second, "pong")
            await second.close()

    asyncio.run(run())
