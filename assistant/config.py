"""Settings and secrets. Everything lives in ./data, except the AI key (Windows Credential Manager)."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("PERSONAL_AI_DATA", ROOT / "data"))
WEB = ROOT / "web"
KEYRING_SERVICE = "personal-ai"
AI_KEY = "ai-key.txt"  # in data, once you let other AIs use Jellivo's hands, see connect_ai.py
PHONES = {"iphone": "iPhone", "android": "Android"}
GOOGLE = {"api_version": "v1beta"}  # live voice isn't in v1, which Google's library would choose by itself

DEFAULTS = {
    "name": "Jellivo",
    "port": 8787,
    "mind": "claude",  # the one agent that does what you say: "claude", with your Claude plan, "codex", with your ChatGPT plan, "gemini", with a Google key, or "other"
    "agent_command": "",  # for "other": what starts it, such as "opencode acp". It has to speak the Agent Client Protocol
    "phone_app": "",  # the one phone app that you talk through: "iphone" or "android". Empty: not chosen yet, so either
    "claude_model": "auto",  # "haiku", and "sonnet" when a task needs it. Or always the one or the other: "sonnet" uses about ten times as much of the plan
    "claude_effort": "low",  # low is faster, medium or high is more careful
    "model": "gemini-4-live",  # hears, talks and does quick things
    "spare_model": "gemini-live-1",  # takes over when the first one's free limit is used up
    "screen_model": "gemini-4-hydrogen",  # does longer jobs on the screen
    "spare_screen_model": "gemini-3.8-flash",
    "screen_thinking": "medium",  # low is faster, high is more careful
    "sight": "high",  # how sharply the voice model sees the screen: low, medium or high
    "sharp_aim": True,  # the screen model finds things that only a picture shows, such as a spot on a map
    "own_pointer": True,  # it presses buttons without moving your mouse, wherever the app allows that
    "creature": "desktop",  # Jellivo's creature: "desktop", "window" (only in Jellivo's window) or "off" for a plain circle
    "creature_at": None,  # where you have dragged it, as parts of the screen. None: in the corner above the clock
    "voice": "Kore",
    "hotkey": "<ctrl>+<shift>+<space>",  # Ctrl+Alt+Space belongs to the Claude app
    "phone_url": "",  # filled in by Setup, e.g. https://laptop.tailnet.ts.net
    "silence_minutes": 10,  # the mic switches off after this long without speech
    "town": "",  # for the weather in the morning brief
    "learn": True,  # it saves what it learns about you by itself
    "coders": True,  # it tells you when Claude Code has finished or asks something, while you are elsewhere
    "copies": True,  # it remembers what you copied lately, only until it ends
    "live_eye": False,  # it reads the window in front before you speak. Measured on 27 December 2026: requests were no faster with it
    "only_me": False,  # it listens to nobody else, once it knows your voice
    "hey": True,  # it hears its name on the laptop while nobody talks to it, and begins to listen
    "read_reminders": True,  # the laptop reads them out
    "ask_meetings": True,  # it asks you a minute before it joins a meeting that you planned
}


class Config:
    def __init__(self, data: Path = DATA):
        self.data = data
        data.mkdir(parents=True, exist_ok=True)
        self.path = data / "settings.json"
        saved = self._saved()
        self.values = {**DEFAULTS, **saved}
        self.values.pop("push_key", None)  # the first one, which was replaced
        if self.values["mind"] not in ("claude", "codex", "gemini", "other"):  # a typing mistake
            self.values["mind"] = DEFAULTS["mind"]
        for who in ("laptop_token", "phone_token"):
            self.values.setdefault(who, secrets.token_urlsafe(32))
        self.save()

    def __getitem__(self, key: str):
        return self.values[key]

    def _saved(self) -> dict:
        """What the file says. A damaged one, after a power cut or a typing mistake in it, is put aside, so that the assistant still starts."""
        if not self.path.exists():
            return {}
        try:
            saved = json.loads(self.path.read_text("utf-8-sig"))
            if isinstance(saved, dict):
                return saved
        except ValueError:
            pass
        aside = self.path.with_name("settings.damaged.json")
        self.path.replace(aside)
        print(f"The settings can't be read. I put them aside as {aside.name} and start with new ones.")
        return {}

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        # Only what differs, so that a better default in a new version isn't held back by an old file.
        mine = {k: v for k, v in self.values.items() if k not in DEFAULTS or v != DEFAULTS[k]}
        tmp.write_text(json.dumps(mine, indent=2), "utf-8")
        tmp.replace(self.path)

    def role(self, token: str) -> str | None:
        """Which device a token belongs to, or None."""
        for who in ("laptop", "phone"):
            if secrets.compare_digest(str(token).encode(), self.values[f"{who}_token"].encode()):
                return who
        return None

    def renew_window_key(self) -> str:
        """Jellivo's own window gets a new key at every start, so one that somebody has seen soon opens nothing any more. Your phone keeps its own."""
        self.values["laptop_token"] = secrets.token_urlsafe(32)
        self.save()
        return self.values["laptop_token"]

    def push_key(self) -> str:
        """What proves to Apple that a reminder comes from this laptop."""
        if not self.values.get("notice_key"):
            from .push import new_key

            self.values["notice_key"] = new_key()
            self.save()
        return self.values["notice_key"]

    def unpair_phone(self) -> None:
        self.values["phone_token"] = secrets.token_urlsafe(32)
        self.save()

    def api_key(self) -> str | None:
        if key := os.environ.get("PERSONAL_AI_KEY"):  # for tests. Not GEMINI_API_KEY: that may be another program's
            return key
        try:
            import keyring

            return keyring.get_password(KEYRING_SERVICE, "gemini")
        except Exception:
            return None

    def set_api_key(self, key: str) -> None:
        import keyring

        keyring.set_password(KEYRING_SERVICE, "gemini", key)
