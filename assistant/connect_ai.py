"""Let another AI on this laptop, such as ChatGPT, use Jellivo's hands: `python -m assistant.connect_ai`. With --off, none can any more."""

from __future__ import annotations

import json
import secrets
import sys

from .config import AI_KEY, Config

SECONDS = 150  # an AI has to wait at least as long as you may take to press Allow


def main() -> None:
    config = Config()
    file = config.data / AI_KEY
    if "--off" in sys.argv:
        file.unlink(missing_ok=True)
        return print("Off. No other AI can use this laptop through Jellivo any more.")
    if not file.exists():
        file.write_text(secrets.token_urlsafe(32), "ascii")
    url, sent = f"http://127.0.0.1:{config['port']}/mcp", f"Bearer {file.read_text('ascii').strip()}"
    print(f"""Jellivo has to be running. Whoever has this key can use your mouse and keyboard, so don't share it.

ChatGPT (desktop app, Codex CLI and its editor extension): add this to {'%USERPROFILE%'}\\.codex\\config.toml

[mcp_servers.jellivo]
url = "{url}"
http_headers = {{ "Authorization" = "{sent}" }}
tool_timeout_sec = {SECONDS}

Gemini CLI: add this to {'%USERPROFILE%'}\\.gemini\\settings.json

{json.dumps({"mcpServers": {"jellivo": {"httpUrl": url, "headers": {"Authorization": sent}, "timeout": SECONDS * 1000}}}, indent=2)}

Claude Code: run this

claude mcp add --transport http jellivo {url} --header "Authorization: {sent}"

Any other AI that speaks MCP over HTTP:

address: {url}
header:  Authorization: {sent}

Then restart that AI and ask it, for example: "Use jellivo to open Notepad and type hello".
To end this for all of them: Connect another AI.cmd --off""")


if __name__ == "__main__":
    main()
