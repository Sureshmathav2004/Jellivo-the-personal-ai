"""Give your phone a private, encrypted address for this laptop, using Tailscale."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

from .claude import QUIET
from .config import Config

WAIT_SECONDS = 600  # for you to turn on HTTPS on Tailscale's page, or to sign in
STARTS_SECONDS = 40  # how long Tailscale may take to run after it was installed
DOWNLOAD = "https://tailscale.com/download"  # shows a phone the right store
LINK = re.compile(r"https://login\.tailscale\.com/\S+")
PHONES = {"ios", "android"}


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


def install() -> str:
    """Put Tailscale on this laptop. Windows asks you whether it may."""
    if not (winget := shutil.which("winget")):
        webbrowser.open(DOWNLOAD)
        raise NotYet("I can’t install it by myself here. Install Tailscale from the page that just opened, then click “Connect a phone” again.")
    subprocess.run([winget, "install", "--id", "Tailscale.Tailscale", "-e", "--silent", "--accept-source-agreements", "--accept-package-agreements"],
                   capture_output=True, stdin=subprocess.DEVNULL, timeout=WAIT_SECONDS, **QUIET)
    if not (tailscale := program()):
        raise NotYet("Tailscale wasn’t installed. Windows may have asked for your permission: choose Yes there. Then click “Connect a phone” again.")
    return tailscale


def runs(tailscale: str, longest: float = 0) -> str:
    """ "Running", "NeedsLogin", "Stopped" and so on. Nothing if its service doesn't answer."""
    end = time.monotonic() + longest
    while (state := status(tailscale).get("BackendState", "")) in ("", "NoState", "Starting") and time.monotonic() < end:
        time.sleep(1)
    return state


def sign_in(tailscale: str, turn_on: Callable[[str], None]) -> None:
    """turn_on gets the link to its sign-in page, and this waits until you are signed in."""
    said, link = "", ""
    up = subprocess.Popen([tailscale, "up"], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, encoding="utf-8", **QUIET)
    enough = threading.Timer(WAIT_SECONDS, up.kill)
    enough.start()
    with up:
        for line in up.stdout:
            said += line
            if not link and (found := LINK.search(line)):
                turn_on(link := found[0])
    enough.cancel()
    if up.returncode:
        raise NotYet("You weren’t signed in to Tailscale in time. Click “Connect a phone” again when you are ready." if link else f"Tailscale refused: {said.strip()[-300:]}")


def has_phone(tailscale: str) -> bool:
    """Is a phone signed in to the same Tailscale account?"""
    state = status(tailscale)
    mine = (state.get("Self") or {}).get("UserID")
    return any(str(p.get("OS", "")).lower() in PHONES and p.get("UserID") == mine for p in (state.get("Peer") or {}).values())


def connect(port: int, turn_on: Callable[[str], None]) -> str:
    """The laptop's address for your own devices. The first time, Tailscale wants you to turn on HTTPS on its page: turn_on gets the link,
    and this waits until you have done it. Only devices signed in to your Tailscale account can open the address. It is not on the internet."""
    if not (tailscale := program()):
        raise NotYet("Tailscale isn’t on this laptop yet. Click “Connect a phone” in Settings.")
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
            if not link and (found := LINK.search(line)):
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
    print("\nDone. In the assistant, open Settings, click “Connect a phone”, and scan it with your phone.")


if __name__ == "__main__":
    main()
