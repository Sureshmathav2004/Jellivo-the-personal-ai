"""Another agent than Claude Code as Jellivo's mind, kept open in the same way: Codex, with your ChatGPT plan, or any that speaks the
Agent Client Protocol (agentclientprotocol.com). It gets this assistant's tools as Claude does, with the same Allow button."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import claude
from .claude import QUIET, Conversation, Toolbox, end

WHO = {"claude": "Claude", "codex": "Codex", "gemini": "Gemini", "other": "your agent"}
SIGN_IN = {"claude": "Claude Code isn’t signed in on the laptop. Open a terminal there, type claude, and sign in with your Claude account.",
           "codex": "Codex isn’t signed in on the laptop. Open a terminal there, type codex login, and sign in with your ChatGPT account.",
           "other": "Your agent isn’t signed in on the laptop. Open a terminal there, start it, and sign in."}
START_SECONDS = 60
ME = {"name": "jellivo", "title": "Jellivo", "version": "1"}
TRUSTED = {"GEMINI_CLI_TRUST_WORKSPACE": "true"}  # it starts in an empty folder of Jellivo's own. Without this, Gemini CLI leaves Jellivo's tools out there
# What Codex has besides Jellivo's tools. Here it is to use the laptop only through those, where you can stop it and are asked first.
CODEX_OWN = ("shell_tool", "unified_exec", "computer_use", "browser_use", "in_app_browser", "apps", "plugins", "multi_agent", "image_generation", "hooks", "goals")


def name(mind: str) -> str:
    """For the beginning of a sentence."""
    return WHO[mind][0].upper() + WHO[mind][1:]


def codex() -> str | None:
    """The command line program, or the one inside the editor extension."""
    inside = sorted(Path.home().glob(".vscode/extensions/openai.chatgpt-*/bin/*/codex*"), key=lambda p: p.stat().st_mtime)
    return shutil.which("codex") or next((str(p) for p in reversed(inside) if p.stem == "codex"), None)


def split(command: str) -> list[str]:
    """ "C:\\Tools\\agent.exe" acp → its parts, with the program's full path in front. Empty if there is no such program."""
    try:
        first, *rest = [p.strip('"') for p in shlex.split(command, posix=False)]
    except ValueError:  # nothing in it, or an open quote
        return []
    return [path, *rest] if (path := shutil.which(first)) else []


def here(mind: str, command: str = "") -> bool:
    """Whether its program is on this laptop."""
    return bool({"claude": claude.program, "codex": codex, "other": lambda: split(command)}.get(mind, lambda: True)())


async def problem(mind: str, command: str = "") -> str:
    """Why this agent can't be used, or nothing."""
    if mind == "claude":
        return await claude.problem()
    if mind == "other":
        return "" if split(command) else f"I can’t find “{command}” on this laptop." if command else "Tell me the command that starts your agent."
    if mind != "codex":
        return ""
    if not (path := codex()):
        return "Codex isn’t installed on this laptop. Get it from developers.openai.com/codex/cli, then try again."
    try:
        process = await asyncio.create_subprocess_exec(path, "login", "status", stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **QUIET)
        if not await asyncio.wait_for(process.wait(), 30):
            return ""
    except (OSError, asyncio.TimeoutError) as error:
        print("codex:", type(error).__name__)
    return SIGN_IN[mind]


class Agent(Conversation):
    """A program that is spoken to in JSON-RPC, one message in each line."""

    command: list[str] = []
    toolbox: Toolbox | None = None

    async def open(self, rules: str, model: str, effort: str) -> None:
        async with self._opening:
            if self.open_now:
                return
            await self._close()
            self.how = model, effort
            if not self.command:
                raise RuntimeError(self.missing)
            self.folder = tempfile.TemporaryDirectory(prefix="agent-", ignore_cleanup_errors=True)
            self.size, self.used = 0, time.monotonic()
            self._number, self._answers, self._replies = 0, {}, set()
            self.process = await asyncio.create_subprocess_exec(*self.command, cwd=self.folder.name, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                                stderr=subprocess.DEVNULL, limit=1 << 26, env=os.environ | TRUSTED, **QUIET)
            self._reading = asyncio.create_task(self._read())
            try:
                await asyncio.wait_for(self._begin(rules), START_SECONDS)
            except BaseException:
                await self._close()
                raise

    async def usage(self, seconds: float = 4) -> None:
        pass  # only Claude Code says how much of the plan is left

    async def _call(self, method: str, **params) -> dict:
        self._number += 1
        self._answers[self._number] = answer = asyncio.get_running_loop().create_future()
        await self._send({"jsonrpc": "2.0", "id": self._number, "method": method, "params": params})
        return await answer

    async def _read(self) -> None:
        last = f"{self.command[0]} stopped without a word"
        async for line in self.process.stdout:
            try:
                self.answers = True
                self._take(json.loads(line))
            except ValueError:
                last = line.decode(errors="replace").strip() or last
            except (AttributeError, KeyError, TypeError) as error:  # one message of another shape mustn't stop all the others
                print("agent:", repr(error))
        self._ended(last)

    def _take(self, message: dict) -> None:
        method, params = message.get("method"), message.get("params") or {}
        if method and "id" in message:
            self._replies.add(reply := asyncio.create_task(self._reply(message["id"], method, params)))  # a step can take minutes, and you can stop it meanwhile
            reply.add_done_callback(self._replies.discard)
        elif method:
            self._told(method, params)
        elif (answer := self._answers.pop(message.get("id"), None)) and not answer.done():
            if error := message.get("error"):
                answer.set_exception(RuntimeError(self._why(error)))
            else:
                answer.set_result(message.get("result") or {})

    async def _reply(self, number, method: str, params: dict) -> None:
        reply = await self._asked(method, params)
        await self._send({"jsonrpc": "2.0", "id": number, **({"error": {"code": -32601, "message": "not offered"}} if reply is None else {"result": reply})})

    def _ended(self, last: str) -> None:
        for answer in self._answers.values():
            if not answer.done():
                answer.set_exception(RuntimeError(last))

    @staticmethod
    def _why(error: dict) -> str:
        data = error.get("data")
        more = data.get("details") or data.get("message") if isinstance(data, dict) else data
        return f"{error.get('message') or 'it failed'}{f': {more}' if isinstance(more, str) else ''}"

    async def _close(self) -> None:
        process, self.process = self.process, None
        if not process:
            return
        for task in (self._reading, *self._replies):
            task.cancel()
        await end(process)
        if self.toolbox:
            await self.toolbox.close()
        self.folder.cleanup()


class Codex(Agent):
    """Through Codex's app server, as its editor extension does it. Your own model and sign-in, but none of your other Codex tools."""

    missing = "Codex isn’t installed on this laptop. Get it from developers.openai.com/codex/cli."

    def __init__(self, *args):
        super().__init__(*args)
        self.command = [path, "app-server"] if (path := codex()) else []
        self._thread = self._turning = ""
        self._over: asyncio.Future | None = None

    async def _begin(self, rules: str) -> None:
        # shortcut: tools that a client brings along are experimental in Codex (tried with 0.180). Over MCP it would first have to search for each of them.
        await self._call("initialize", clientInfo=ME, capabilities={"experimentalApi": True})
        await self._send({"method": "initialized"})
        yours = (await self._call("config/read", includeLayers=False))["config"].get("mcp_servers") or {}
        settings = {"mcp_servers": {name: {"enabled": False} for name in yours}, "features": dict.fromkeys(CODEX_OWN, False), "web_search": "live", "skills": {"include_instructions": False}}
        started = await self._call("thread/start", cwd=self.folder.name, approvalPolicy="never", sandbox="read-only", ephemeral=True, baseInstructions=rules, config=settings,
                                   dynamicTools=[{"type": "function", **tool} for tool in self.tools])
        self._thread, self.model = started["thread"]["id"], started["model"]

    async def _turn(self, content: list[dict]) -> None:
        self._over = asyncio.get_running_loop().create_future()
        parts = [{"type": "text", "text": p["text"], "text_elements": []} if p["type"] == "text" else
                 {"type": "image", "url": f"data:{p['source']['media_type']};base64,{p['source']['data']}"} for p in content]
        self._turning = (await self._call("turn/start", threadId=self._thread, input=parts, effort=self.how[1]))["turn"]["id"]
        try:
            await self._over
        finally:
            self._turning = ""

    def _told(self, method: str, params: dict) -> None:
        if method == "item/agentMessage/delta":
            self.write(params["delta"])
        elif method == "item/completed" and params["item"].get("type") == "agentMessage":
            self.write("")
        elif method == "item/reasoning/summaryTextDelta":
            self.progress(params["delta"])
        elif method == "thread/tokenUsage/updated":
            self.size = params["tokenUsage"]["last"]["inputTokens"]
        elif method == "turn/completed" and self._over and not self._over.done():
            if error := params["turn"].get("error"):
                self._over.set_exception(RuntimeError(error["message"]))
            else:
                self._over.set_result(None)  # done, or stopped by the user

    async def _asked(self, method: str, params: dict) -> dict | None:
        if method != "item/tool/call":
            return None
        result = await self.step(params["tool"], params.get("arguments") or {})
        return {"success": True, "contentItems": [{"type": "inputText", "text": p["text"]} if p["type"] == "text" else
                                                  {"type": "inputImage", "imageUrl": f"data:{p['mimeType']};base64,{p['data']}"} for p in result]}

    def _ended(self, last: str) -> None:
        super()._ended(last)
        if self._over and not self._over.done():
            self._over.set_exception(RuntimeError(last))

    async def interrupt(self) -> None:
        if self.open_now and self._turning:
            await self._send({"jsonrpc": "2.0", "id": 0, "method": "turn/interrupt", "params": {"threadId": self._thread, "turnId": self._turning}})


class Other(Agent):
    """Any agent that speaks the Agent Client Protocol, started by a command of yours. It keeps what it can do by itself, so its own rules decide about that."""

    missing = "I can’t find the program of your agent on this laptop. Look at its command in Settings."

    async def _begin(self, rules: str) -> None:
        able = (await self._call("initialize", protocolVersion=1, clientInfo=ME, clientCapabilities={"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False})
                ).get("agentCapabilities") or {}
        if not (able.get("mcpCapabilities") or {}).get("http"):
            raise RuntimeError("Your agent can’t use Jellivo’s tools, because it doesn’t speak MCP over HTTP")
        self._sees = bool((able.get("promptCapabilities") or {}).get("image"))
        self.toolbox = Toolbox(self.tools, self.step)
        address = await self.toolbox.open()
        self._session = (await self._call("session/new", cwd=self.folder.name, mcpServers=[{"type": "http", "name": "laptop", "url": address, "headers": []}]))["sessionId"]
        self._rules = rules  # there is no other place for them than the first request

    async def _turn(self, content: list[dict]) -> None:
        rules, self._rules = self._rules, ""
        parts = [{"type": "text", "text": p["text"]} if p["type"] == "text" else {"type": "image", "mimeType": p["source"]["media_type"], "data": p["source"]["data"]}
                 for p in content if p["type"] == "text" or self._sees]
        await self._call("session/prompt", sessionId=self._session, prompt=[*([{"type": "text", "text": f"{rules}\n\nMy first request:"}] if rules else []), *parts])
        self.write("")

    def _told(self, method: str, params: dict) -> None:
        update = params.get("update") or {}
        kind, text = update.get("sessionUpdate"), (update["content"].get("text") or "") if isinstance(update.get("content"), dict) else ""
        if kind == "agent_message_chunk" and text:
            self.write(text)
        elif kind == "agent_thought_chunk":
            self.progress(text)
        elif kind == "tool_call":
            self.write("")  # what it says next is a new piece
        elif kind == "usage_update":
            self.size = update.get("used") or 0

    async def _asked(self, method: str, params: dict) -> dict | None:
        """It may use Jellivo's tools, which ask you themselves when that is needed. Nothing else that it wants an approval for."""
        if method != "session/request_permission":
            return None
        call = params.get("toolCall") or {}
        called = f"{call.get('toolCallId')} {str(call.get('title')).split('(')[0]}"  # agents write it in their own ways: laptop_click, mcp_laptop_click__1 click(x: 1)
        ours = call.get("kind") in (None, "other") and "laptop" in called and any(t["name"] in called for t in self.tools)
        choice = next((o["optionId"] for o in params["options"] if o["kind"] == ("allow_once" if ours else "reject_once")), None)
        return {"outcome": {"outcome": "selected", "optionId": choice} if choice else {"outcome": "cancelled"}}

    async def interrupt(self) -> None:
        if self.open_now:
            await self._send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": self._session}})


def conversation(mind: str, command: str, *how) -> Conversation:
    """With the agent that was chosen. It isn't open yet."""
    made = {"codex": Codex, "other": Other}.get(mind, Conversation)(*how)
    if mind == "other":
        made.command = split(command)
    return made
