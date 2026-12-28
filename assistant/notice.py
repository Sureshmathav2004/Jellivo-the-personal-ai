"""A notification from Windows, and its built-in voice, for when the assistant's own window is closed."""

from __future__ import annotations

import sys
from xml.sax.saxutils import escape

from .config import ROOT

NAME = "PersonalAI.Assistant"  # what Windows knows the sender by, see its Settings under Notifications
TOAST = """<toast scenario="reminder"><visual><binding template="ToastGeneric"><text>{title}</text><text>{text}</text></binding></visual>
<actions><input id="snoozeTime" type="selection" defaultInput="10"><selection id="10" content="10 minutes"/><selection id="60" content="1 hour"/></input>
<action activationType="system" arguments="snooze" hint-inputId="snoozeTime" content=""/><action activationType="system" arguments="dismiss" content=""/></actions>
<audio src="ms-winsoundevent:Notification.Reminder"/></toast>"""  # it stays until you press Snooze or Dismiss
QUIET = """<toast><visual><binding template="ToastGeneric"><text>{title}</text><text>{text}</text></binding></visual><audio silent="true"/></toast>"""  # it goes away by itself


def show(sender: str, title: str, text: str, quiet: bool = False) -> None:
    if sys.platform != "win32":
        return
    import winreg

    from winrt.windows.data.xml.dom import XmlDocument
    from winrt.windows.ui.notifications import ToastNotification, ToastNotificationManager

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{NAME}") as entry:
        winreg.SetValueEx(entry, "DisplayName", 0, winreg.REG_SZ, sender)
        winreg.SetValueEx(entry, "IconUri", 0, winreg.REG_SZ, str(ROOT / "web" / "icon.png"))
    document = XmlDocument()
    document.load_xml((QUIET if quiet else TOAST).format(title=escape(title), text=escape(text)))
    ToastNotificationManager.create_toast_notifier_with_id(NAME).show(ToastNotification(document))


def chime() -> None:
    """The sound of a reminder, for when something else shows it."""
    if sys.platform == "win32":
        import winsound

        winsound.PlaySound("Notification.Reminder", winsound.SND_ALIAS | winsound.SND_NODEFAULT)


def say(text: str) -> None:
    """Read it out. Returns when it is finished."""
    if sys.platform != "win32":
        return
    import comtypes
    import comtypes.client

    try:
        comtypes.CoInitialize()
        begun = True
    except OSError:  # this thread has shown a notification before, and that uses the other mode. It will do
        begun = False
    try:
        not_as_xml = 16
        comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True).Speak(text, not_as_xml)
    finally:
        if begun:
            comtypes.CoUninitialize()
