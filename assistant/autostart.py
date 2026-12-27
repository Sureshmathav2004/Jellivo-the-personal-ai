"""Start with Windows, without a window. It is a task that Windows runs as soon as you sign in.

The usual list of startup apps is too slow for that: Windows works through it one app at a time, about half a minute each, so Jellivo came minutes
later. That list is only used if Windows refuses the task. You see the task in Task Scheduler. `python -m assistant.autostart on` or `off` changes it.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from .config import ROOT

LIST, NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "Personal AI"
TASK = "Nova at sign-in"  # its name before, which stays: else an update would start it twice
# Also on battery, without an end, and not behind other programs, which is what tasks get otherwise.
XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Starts Jellivo as soon as you sign in</Description></RegistrationInfo>
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Priority>5</Priority></Settings>
  <Actions Context="Author"><Exec><Command>{program}</Command><Arguments>{arguments}</Arguments><WorkingDirectory>{root}</WorkingDirectory></Exec></Actions>
</Task>"""
_known: list[bool] = []  # asking Windows for the task takes a moment, so it is asked once


def parts() -> tuple[str, str]:
    return str(Path(sys.executable).with_name("pythonw.exe")), f'"{ROOT / "hidden.pyw"}" --no-window'


def command() -> str:
    return '"{}" {}'.format(*parts())


def _tasks(*what: str) -> bool:
    try:
        return subprocess.run(["schtasks", *what, "/tn", TASK], capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _add_task() -> bool:
    user = subprocess.run(["whoami"], capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    program, arguments = parts()
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "task.xml"
        file.write_text(XML.format(user=escape(user), program=escape(program), arguments=escape(arguments), root=escape(str(ROOT))), "utf-16")
        return _tasks("/create", "/f", "/xml", str(file))


def _listed() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, LIST) as entries:
            return winreg.QueryValueEx(entries, NAME)[0] == command()
    except FileNotFoundError:
        return False


def _list(on: bool) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, LIST) as entries:
        if on:
            winreg.SetValueEx(entries, NAME, 0, winreg.REG_SZ, command())
        elif _listed():  # never someone else's entry
            winreg.DeleteValue(entries, NAME)


def is_on() -> bool | None:
    """None where there is no Windows."""
    if sys.platform != "win32":
        return None
    if not _known:
        _known.append(_tasks("/query") or _listed())
    return _known[0]


def turn(on: bool) -> None:
    _known.clear()
    if on:
        _list(not _add_task())  # never both, or Jellivo would start twice
    else:
        _tasks("/delete", "/f")
        _list(False)


if __name__ == "__main__":
    turn(sys.argv[1:] == ["on"])
    print("Starts with Windows:", is_on())
