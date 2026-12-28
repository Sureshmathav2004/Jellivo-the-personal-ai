"""Claude, through the Claude Code on this laptop, signed in with your own Claude plan. It uses that plan's normal limits.
It gets this assistant's tools and web search, and nothing else: no files, no commands, and the same Allow button."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Awaitable, Callable

from aiohttp import web

LONGEST_SECONDS = 1200
STOPPED = "Claude Code stopped by itself. Please try again. If that doesn’t help, it may be an old version: open a terminal and type claude update."
# Without these, Claude Code uses the plan it is signed in to, never an API key that would cost money.
KEPT = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH"}
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def program() -> str | None:
    own = Path.home() / ".local/bin" / ("claude.exe" if os.name == "nt" else "claude")
    return shutil.which("claude") or (str(own) if own.exists() else None)


def surroundings() -> dict[str, str]:
    kept = {k: v for k, v in os.environ.items() if k in KEPT or not k.upper().startswith(("ANTHROPIC_", "CLAUDE"))}
    return kept | {"DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1", "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1", "ENABLE_TOOL_SEARCH": "false",
                   "CLAUDE_CODE_MAX_RETRIES": "3"}  # else you wait two minutes in silence when the internet is gone


async def problem() -> str:
    """Why Claude can't be used, or nothing."""
    if not (path := program()):
        return "Claude Code isn’t installed on this laptop. Get it from claude.com/claude-code, then try again."
    try:
        process = await asyncio.create_subprocess_exec(path, "auth", "status", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                       stderr=subprocess.DEVNULL, env=surroundings(), **QUIET)
        out, _ = await asyncio.wait_for(process.communicate(), 30)
        if json.loads(out).get("loggedIn"):
            return ""
    except (OSError, ValueError, asyncio.TimeoutError) as error:
        print("claude:", type(error).__name__)
    return "Claude Code isn’t signed in. Open a terminal, type claude, sign in with your Claude account, then try again."


class Toolbox:
    """Offers tools to one Claude Code (over MCP), at an address that only that one knows."""

    def __init__(self, tools: list[dict], step: Callable[[str, dict], Awaitable[list[dict]]]):
        self.tools, self.step, self.place = tools, step, "/" + secrets.token_urlsafe(32)

    async def open(self) -> str:
        app = web.Application(client_max_size=1 << 22)
        app.router.add_post(self.place, self.answer)
        self.runner = web.AppRunner(app, access_log=None, shutdown_timeout=0.1)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        return f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}{self.place}"

    async def close(self) -> None:
        await self.runner.cleanup()

    async def answer(self, request: web.Request) -> web.Response:
        call = await request.json()
        method, wanted = call.get("method"), call.get("params") or {}
        if "id" not in call:
            return web.Response(status=202)
        if method == "initialize":
            result = {"protocolVersion": wanted.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                      "serverInfo": {"name": "laptop", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": self.tools}
        elif method == "tools/call":
            result = {"content": await self.step(wanted["name"], wanted.get("arguments") or {})}
        elif method == "ping":
            result = {}
        else:
            return web.json_response({"jsonrpc": "2.0", "id": call["id"], "error": {"code": -32601, "message": "not offered"}})
        return web.json_response({"jsonrpc": "2.0", "id": call["id"], "result": result})


class Conversation:
    """A Claude Code that stays open, so that each request starts at once and Claude remembers the ones before."""

    def __init__(self, tools: list[dict], step: Callable[[str, dict], Awaitable[list[dict]]], write: Callable[[str], None],
                 progress: Callable[[str], None], draft: Callable[[str, str, bool], None]):
        self.tools, self.step, self.write, self.progress = tools, step, write, progress
        self.draft = draft  # what Claude has written so far of the first tool call in a message, and whether that is all
        self.process: asyncio.subprocess.Process | None = None
        self.size, self.used = 0, 0.0  # how much Claude has to read again for each step, and when it last did
        self.how = ("", "")  # the model and effort of the Claude that is open
        self.answers = False  # whether anything has come back for this request
        self.model = ""  # the model that has answered last, as Claude Code calls it
        self._changing = ("", ("", ""))  # the last request for another model, and what it was before
        self.limits: dict = {}  # what Claude Code said last about the plan's limits
        self.on_limits: Callable[[dict], None] = lambda info: None  # who has to know that, when it comes with an answer
        self.on_usage: Callable[[dict], None] = lambda usage: None  # and when it was only asked for
        self._usage, self._listening = "", None  # the last question about them, and who waits for the answer while Claude has nothing to do
        self._busy = False
        self.worth = 0.0  # what all this would have cost in dollars without a plan: a measure of how much of it was used
        self._opening = asyncio.Lock()

    @property
    def open_now(self) -> bool:
        return self.process is not None and self.process.returncode is None

    async def open(self, rules: str, model: str, effort: str) -> None:
        async with self._opening:
            if self.open_now and self.how[1] == effort:
                if self.how[0] != model:
                    await self._change(model)
                return
            await self._close()
            self.how = model, effort
            if not (path := program()):
                raise RuntimeError(await problem())
            self.folder = tempfile.TemporaryDirectory(prefix="claude-", ignore_cleanup_errors=True)
            self.toolbox = Toolbox(self.tools, self.step)
            address = await self.toolbox.open()
            # In files, because the npm version starts through cmd.exe, which mangles quotes.
            servers, prompt = Path(self.folder.name, "tools.json"), Path(self.folder.name, "rules.txt")
            # Without a timeout, Claude Code gives up on a tool after a minute. A drawing takes longer, and so may your tap on Allow.
            servers.write_text(json.dumps({"mcpServers": {"laptop": {"type": "http", "url": address, "timeout": LONGEST_SECONDS * 1000}}}), "utf-8")
            prompt.write_text(rules, "utf-8")
            self.size, self.used, self._counted = 0, time.monotonic(), 0.0
            self.process = await asyncio.create_subprocess_exec(
                path, "-p", "--model", model, "--effort", effort, "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--include-partial-messages", "--restricted", "--tools", "WebSearch,WebFetch", "--strict-mcp-config",
                "--mcp-config", str(servers), "--allowedTools", "mcp__laptop,WebSearch,WebFetch", "--permission-mode", "dontAsk",
                "--permission-prompts", "none", "--no-session-persistence", "--disable-slash-commands",
                "--system-prompt-file", str(prompt), cwd=self.folder.name, env=surroundings(), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, limit=1 << 26, **QUIET)

    async def _change(self, model: str) -> None:
        """Another model goes on with the same conversation, from the next request on."""
        self._changing = secrets.token_hex(4), self.how
        self.how = model, self.how[1]
        await self._send({"type": "control_request", "request_id": self._changing[0], "request": {"subtype": "set_model", "model": model}})

    async def _send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        await self.process.stdin.drain()

    async def ask(self, content: list[dict], longest: float = LONGEST_SECONDS) -> None:
        """One request, with everything Claude does for it. Raises when Claude can't: not signed in, limit reached, and so on."""
        self._busy = True
        try:
            if self._listening:  # from now on, the answer is read along with everything else
                self._listening.cancel()
                await asyncio.wait({self._listening})
            await asyncio.wait_for(self._turn(content), longest)
        except (asyncio.CancelledError, asyncio.TimeoutError, OSError):
            await self.close()  # the rest of this answer must not turn up in the next one
            raise
        finally:
            self._busy, self.used = False, time.monotonic()

    async def _turn(self, content: list[dict]) -> None:
        await self._send({"type": "user", "parent_tool_use_id": None, "message": {"role": "user", "content": content}})
        await self._follow()

    async def usage(self, seconds: float = 4) -> None:
        """Ask how much of the plan is used, while Claude has nothing to do. That uses nothing of it."""
        if not self.open_now or self._busy:
            return
        if not self._listening or self._listening.done():
            self._usage = secrets.token_hex(4)
            # detached: what you ask next needn't wait for this
            await self._send({"type": "control_request", "request_id": self._usage, "request": {"subtype": "get_usage", "skip_behaviors": True, "detached": True}})
            self._listening = asyncio.create_task(self._listen())
        await asyncio.wait({self._listening}, timeout=seconds)

    async def _listen(self) -> None:
        while self._usage and (line := await self.process.stdout.readline()):
            try:
                self._aside(json.loads(line))
            except ValueError:
                pass

    def _aside(self, event: dict) -> None:
        """What has nothing to do with the answer."""
        kind, answer = event.get("type"), event.get("response") or {}
        if kind == "rate_limit_event":
            self.limits = event.get("rate_limit_info") or {}
            self.on_limits(self.limits)
        elif kind != "control_response":
            return
        elif answer.get("request_id") == self._usage:
            self._usage = ""
            if answer.get("subtype") == "error":  # an older Claude Code
                print("claude: doesn't say what is left:", answer.get("error"))
            else:
                self.on_usage(answer.get("response") or {})
        elif answer.get("request_id") == self._changing[0] and answer.get("subtype") == "error":
            print("claude: no other model:", answer.get("error"))
            self.how = self._changing[1]  # the same one goes on

    async def _follow(self) -> None:
        last, calls, drafted, drafting = STOPPED, 0, "", ""
        async for line in self.process.stdout:
            self.answers = True
            try:
                event = json.loads(line)
            except ValueError:
                last = line.decode(errors="replace").strip() or last
                continue
            kind, part = event.get("type"), event.get("event") or {}
            if kind == "stream_event" and part.get("type") == "message_start":
                usage = part["message"].get("usage") or {}
                self.size = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                calls = 0
            elif kind == "stream_event" and part.get("type") == "content_block_start" and part["content_block"].get("type") == "tool_use":
                drafting, drafted = "" if calls else part["content_block"]["name"].removeprefix("mcp__laptop__"), ""
                calls += 1
            elif kind == "stream_event" and part.get("type") == "content_block_delta" and part["delta"].get("type") == "input_json_delta":
                drafted += part["delta"]["partial_json"]
                if drafting:
                    self.draft(drafting, drafted, False)
            elif kind == "stream_event" and part.get("type") == "content_block_delta" and part["delta"].get("type") == "text_delta":
                self.write(part["delta"]["text"])
            elif kind == "stream_event" and part.get("type") == "content_block_delta" and part["delta"].get("type") == "thinking_delta":
                self.progress(part["delta"]["thinking"])
            elif kind == "stream_event" and part.get("type") == "content_block_stop":
                self.write("")
                if drafting:
                    self.draft(drafting, drafted, True)
                drafting = ""
            elif kind in ("rate_limit_event", "control_response"):
                self._aside(event)
            elif kind == "system" and event.get("subtype") == "init":
                self.model = event.get("model") or self.model
                if not any(s.get("name") == "laptop" and s.get("status") == "connected" for s in event.get("mcp_servers", [])):
                    raise RuntimeError("Claude Code couldn't reach the assistant's tools")
            elif kind == "result":
                self.worth += (event.get("total_cost_usd") or 0) - self._counted
                self._counted = event.get("total_cost_usd") or 0  # it counts on for as long as this Claude Code is open
                if event.get("subtype") == "success" and event.get("is_error"):
                    raise RuntimeError((event.get("result") or last).strip())
                return  # done, or stopped by the user
        raise RuntimeError(last)

    async def interrupt(self) -> None:
        """Stop what Claude is doing. The conversation goes on with the next request."""
        if self.open_now:
            await self._send({"type": "control_request", "request_id": secrets.token_hex(4), "request": {"subtype": "interrupt"}})

    async def close(self) -> None:
        async with self._opening:
            await self._close()

    async def _close(self) -> None:
        process, self.process = self.process, None
        if self._listening:
            self._listening.cancel()
            self._listening = None
        if not process:
            return
        await end(process)
        await self.toolbox.close()
        self.folder.cleanup()


async def end(process: asyncio.subprocess.Process) -> None:
    """Stop Claude Code and whatever it started."""
    if process.returncode is not None:
        return
    import psutil

    try:
        family = [*psutil.Process(process.pid).children(recursive=True), psutil.Process(process.pid)]
    except psutil.Error:
        family = []
    for member in family:
        try:
            member.kill()
        except psutil.Error:
            pass
    await process.wait()
