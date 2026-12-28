"""Is there only one phone app and one agent at a time, and may another agent do no more than it should? Doesn't touch the screen, the mouse or the microphone."""

import asyncio
import json
import sys
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from assistant import agent, lecture, research
from assistant.brain import Brain
from assistant.config import Config
from assistant.desktop import Desktop
from assistant.memory import Memory
from assistant.mind import ClaudeBrain
from assistant.server import Server

# An agent that speaks the Agent Client Protocol. It wants to use a tool of Jellivo's, then a command of its own, and tells what it was allowed.
AGENT = r'''
import json, sys
def send(**m): print(json.dumps({"jsonrpc": "2.0", **m}), flush=True)
def says(text): send(method="session/update", params={"update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}})
def may(**call):
    send(id="ask", method="session/request_permission", params={"toolCall": call, "options": [{"optionId": "y", "kind": "allow_once"}, {"optionId": "n", "kind": "reject_once"}]})
    return json.loads(sys.stdin.readline())["result"]["outcome"]["optionId"]
for line in sys.stdin:
    m = json.loads(line)
    if m["method"] == "initialize": send(id=m["id"], result={"agentCapabilities": {"mcpCapabilities": {"http": True}, "promptCapabilities": {"image": True}}})
    elif m["method"] == "session/new": send(id=m["id"], result={"sessionId": "s"})
    elif m["method"] == "session/prompt":
        text = " ".join(p.get("text", p["type"]) for p in m["params"]["prompt"])
        if "wait" in text:
            says("waiting"); assert json.loads(sys.stdin.readline())["method"] == "session/cancel"
        elif "tools" in text:
            print("not json", flush=True); send(method="session/update", params={"update": "odd"})
            says(may(title="laptop_click", kind="other", toolCallId="1") + may(title="click(x: 1)", kind="other", toolCallId="mcp_laptop_click__2")
                 + may(title="echo laptop_click", kind="execute", toolCallId="3") + may(title="other_click", kind="other", toolCallId="4"))
        else: says(text)
        send(id=m["id"], result={"stopReason": "end_turn"})
'''


@pytest.fixture
def jellivo(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"creature": "off", "hey": False}), "utf-8")
    server = Server(Config(tmp_path), Desktop(), Memory(tmp_path / "memory.db"))
    server.brain.wake = lambda: None
    return server


def test_one_phone_app_and_one_agent(jellivo, monkeypatch):
    monkeypatch.setattr(ClaudeBrain, "wake", lambda self: None)
    monkeypatch.setattr(agent, "problem", lambda *_: asyncio.sleep(0, ""))

    async def run():
        async with TestClient(TestServer(jellivo.app)) as http:
            async def phone(system):
                ws = await http.ws_connect("/ws", headers={"User-Agent": f"Mozilla/5.0 ({system})"})
                await ws.send_json({"t": "hello", "token": jellivo.config["phone_token"]})
                return ws

            async def told(ws, kind):
                while (m := await ws.receive_json(timeout=5))["t"] != kind:
                    pass
                return m

            async def choose(token=jellivo.config["laptop_token"], **what):
                return (await http.post("/choose", json={"token": token, **what})).status

            iphone, android = await phone("iPhone"), await phone("Linux; Android 15")
            await iphone.send_json({"t": "voice", "on": True})  # nothing is chosen yet, so either may
            await told(iphone, "status")
            assert jellivo.speaker.app == "iphone"

            assert await choose(jellivo.config["phone_token"], phone="android") == await choose("", agent="codex") == 403
            assert await choose(phone="android") == 200
            assert "Android app" in (await told(iphone, "voice_off"))["why"] and jellivo.speaker is None
            await iphone.send_json({"t": "voice", "on": True})
            assert "Android app" in (await told(iphone, "voice_off"))["why"] and jellivo.speaker is None
            await android.send_json({"t": "voice", "on": True})
            while not jellivo.speaker:
                await asyncio.sleep(0.01)
            assert jellivo.speaker.app == "android"

            for mind, kind in (("codex", agent.Codex), ("other", agent.Other)):
                assert await choose(agent=mind, command="some-agent acp") == 200
                assert type(jellivo.brain.claude) is kind and jellivo.speaker is None  # the new one begins with the microphone off
                assert not {"claude_limit", "think_harder"} & {t["name"] for t in jellivo.brain.claude.tools}
            assert await choose(agent="gemini") == 200 and type(jellivo.brain) is Brain
            assert await choose(agent="nobody", phone="nokia") == 200  # changes nothing
            saved = Config(jellivo.config.data)
            assert (saved["phone_app"], saved["mind"], saved["agent_command"]) == ("android", "gemini", "some-agent acp")

    asyncio.run(asyncio.wait_for(run(), 30))


def test_another_agent(tmp_path):
    (tmp_path / "agent.py").write_text(AGENT, "utf-8")

    async def run():
        said = []
        talk = agent.Other([{"name": "click"}], None, said.append, lambda text: None, None)
        talk.command = agent.split(f'"{sys.executable}" "{tmp_path / "agent.py"}"')
        picture = {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "eA=="}}

        async def ask(text, *more):
            said.clear()
            await talk.ask([{"type": "text", "text": text}, *more], 20)
            return "".join(said)

        await talk.open("RULES", "", "low")
        assert "RULES" in (first := await ask("hello", picture)) and first.endswith("hello image")
        assert await ask("again") == "again"  # the rules only once
        assert await ask("tools") == "yynn"
        said.clear()
        waiting = asyncio.create_task(ask("wait"))
        while not said:
            await asyncio.sleep(0.01)
        await talk.interrupt()
        assert await asyncio.wait_for(waiting, 5) == "waiting"
        assert await ask("goes on") == "goes on"
        await talk.close()
        assert not talk.open_now and agent.split("no-such-agent acp") == agent.split("") == agent.split('"') == []

    asyncio.run(asyncio.wait_for(run(), 30))


def test_the_chosen_agent_writes_the_notes(jellivo, tmp_path):
    (tmp_path / "agent.py").write_text(AGENT, "utf-8")

    async def run():
        command = f'"{sys.executable}" "{tmp_path / "agent.py"}"'
        assert "photosynthesis" in await lecture.written("", "photosynthesis", "other", command)
        jellivo.config.values["mind"] = "gemini"
        with pytest.raises(LookupError, match="Gemini"):  # told before the lecture, not after it
            await jellivo.brain.tools.do_take_notes()
        with pytest.raises(ValueError, match="Gemini"):
            await jellivo.brain.tools.do_research("the best folding bikes")
        assert "photosynthesis" in await research.by_agent("", "photosynthesis", "", "other", command)

    asyncio.run(asyncio.wait_for(run(), 30))


def test_every_agent_gets_the_same_skill():
    root = Path(__file__).resolve().parent.parent
    ours, theirs = ((root / folder / "skills/jellivo-voice-control/SKILL.md").read_text("utf-8") for folder in (".agents", ".claude"))
    assert ours == theirs
