"""Give your phone a private, encrypted address for this laptop, using Tailscale."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path

from .claude import QUIET
from .config import Config

WAIT_SECONDS = 600  # for you to turn on HTTPS on Tailscale's page


class NotYet(Exception):
    """What you can do about it, in plain words."""


def program() -> str | None:
    if sys.platform == "darwin":
        usual = Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale")
        return shutil.which("tailscale") or (str(usual) if usual.exists() else None)
    usual = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tailscale/tailscale.exe"  # a program that runs already doesn't notice a new one on the path
    return shutil.which("tailscale") or (str(usual) if usual.exists() else None)


def status(tailscale: str) -> dict:
    answer = subprocess.run([tailscale, "status", "--json"], text=True, capture_output=True, encoding="utf-8", timeout=20, **QUIET).stdout
    return json.loads(answer) if answer.startswith("{") else {}


def connect(port: int, turn_on: Callable[[str], None]) -> str:
    """The laptop's address for your own devices. The first time, Tailscale wants you to turn on HTTPS on its page: turn_on gets the link,
    and this waits until you have done it. Only devices signed in to your Tailscale account can open the address. It is not on the internet."""
    if not (tailscale := program()):
        raise NotYet("Tailscale isn’t on this laptop yet. Double-click “Connect phone” in the project folder.")
    state = status(tailscale)
    if state.get("BackendState") != "Running":
        raise NotYet("Tailscale is off or signed out on this laptop. Click its icon beside the clock and sign in, then try again.")
    said, link = "", ""
    serve = subprocess.Popen([tailscale, "serve", "--bg", str(port)], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", **QUIET)
    enough = threading.Timer(WAIT_SECONDS, serve.kill)
    enough.start()
    with serve:
        for line in serve.stdout:
            said += line
            if not link and (found := re.search(r"https://login\.tailscale\.com/\S+", line)):
                turn_on(link := found[0])
    enough.cancel()
    if serve.returncode:
        raise NotYet("HTTPS wasn’t turned on. Try again, and turn it on in the page that opens." if link else f"Tailscale refused: {said.strip()[-300:]}")
    return "https://" + state["Self"]["DNSName"].rstrip(".")


def main() -> None:
    config = Config()
    if (tailscale := program()) and status(tailscale).get("BackendState") != "Running":
        print("Sign in to Tailscale in the browser window that opens. Use the same account on your phone.")
        subprocess.run([tailscale, "up"], check=True)

    def turn_on(link: str) -> None:
        print(f"Turn on HTTPS in the page that opens, then come back here. If no page opens, go to {link}")
        webbrowser.open(link)

    try:
        connect(config["port"], turn_on)
    except NotYet as problem:
        return print(problem)
    print("\nDone. In the assistant, open Settings, click Show pairing code, and scan it with your phone.")


if __name__ == "__main__":
    main()
