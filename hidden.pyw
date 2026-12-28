"""Starts the assistant without the black window. What it would write there goes to data/log.txt."""

import os
import runpy
import sys
import traceback
from pathlib import Path

root = Path(__file__).resolve().parent
os.chdir(root)
sys.path.insert(0, str(root))

from assistant.config import DATA  # noqa: E402

DATA.mkdir(parents=True, exist_ok=True)
log = DATA / "log.txt"
if log.exists() and log.stat().st_size > 500_000:
    log.unlink()
sys.stdout = sys.stderr = open(log, "a", encoding="utf-8", buffering=1)
try:
    runpy.run_module("assistant", run_name="__main__", alter_sys=True)
except Exception as error:
    traceback.print_exc()
    if sys.platform == "darwin":
        import subprocess

        subprocess.run(["osascript", "-e", "on run argv", "-e", 'display alert "Jellivo stopped" message (item 1 of argv)', "-e", "end run", f"{error}\n\nMore about it is in {log}"])
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, f"Jellivo stopped: {error}\n\nMore about it is in {log}", "Personal AI", 0x10)
