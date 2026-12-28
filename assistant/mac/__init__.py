"""Jellivo on a Mac. Nothing in this folder is loaded on Windows.

The rest of Jellivo asks Windows for some things: the windows, the controls, the sound. install() puts a Mac's answers in their place, so that
the shared code needn't know which of the two it runs on, and a change to it reaches both.
"""

from __future__ import annotations

import re
import sys

NOTE = """This laptop is a Mac, not a Windows PC. Its keys are cmd+c, cmd+v, cmd+s, cmd+shift+s for Save as, cmd+w, cmd+q, cmd+tab and so on. Each app's menus are in the bar at the top of the screen, and in your list. \
What your tools and the rules below call Notepad is TextEdit here, File Explorer is Finder, the Recycle Bin is the Trash, the taskbar is the Dock and Settings are System Settings. There is no Paint. run_command runs a command in sh, not in PowerShell. \
A job can't go on behind their window here: what you click and type happens in front.

"""


def swap(module, **new) -> None:
    """Put these in the place of what the module has under these names, also where other modules have already taken them from it."""
    ours = [m for name, m in list(sys.modules.items()) if m and name.startswith("assistant.") and not name.startswith(__name__)]  # not in here, where the first ones are still needed
    for name, value in new.items():
        old = getattr(module, name)
        for one in ours:
            for called, there in list(vars(one).items()):
                if there is old:
                    setattr(one, called, value)


def install() -> None:
    from .. import (arrange, aside, autostart, brain, coders, copied, desks, desktop, drawing, files, loopback, meetings, mind, notice, overlay, pad, pc, pilot, projects, reading, room, server, sheet,
                    softer, sound, swim, voice, watch)
    from . import creature, parts, start
    from .desktop import MacDesktop
    from .loopback import listen

    swap(desktop, Desktop=MacDesktop)
    swap(sound, _speakers=parts.Speakers, _media=parts.media)
    swap(voice, voices=parts.voices, sound=parts.spoken)
    swap(notice, show=parts.show, chime=parts.chime, say=parts.say)
    swap(reading, _recognise=parts.recognise)
    swap(loopback, _listen=listen)
    swap(softer, Softer=parts.Softer)
    swap(copied, number=parts.copied_number, read=parts.copied_text, put=parts.copy)
    swap(pad, Pad=parts.Pad)
    swap(files, places=parts.places, to_bin=parts.to_bin, in_explorer=parts.in_finder, _remove=parts.remove)
    swap(files, NOT_YOURS=re.compile(files.NOT_YOURS.pattern + r"|library|.*\.(?:app|photoslibrary|bundle|framework)", re.I))
    swap(room, running=parts.running, close=parts.close, frozen=parts.frozen)
    swap(coders, away=parts.away)
    swap(desks, free_area=parts.free_area, where_it_was=parts.where_it_was, put_back=parts.put_back, put=parts.put_at)
    swap(projects, busy=parts.busy, editor=parts.editor)
    swap(autostart, is_on=parts.starts_itself, turn=parts.start_itself)
    swap(sheet, excel=parts.no_excel)
    swap(swim, Swimmer=creature.Swimmer)
    swap(overlay, Overlay=creature.Overlay)
    swap(aside, reveal=start.reveal)
    profiles = meetings.profiles
    swap(meetings, profiles=lambda program, home=None: profiles(program, home or parts.SUPPORT))
    meetings.DATA.clear()
    meetings.DATA.update(parts.PROFILES)
    swap(pc, dark=parts.dark, country=parts.country)
    pc.BRIGHT, pc.RADIO = parts.BRIGHT, parts.RADIO
    pc.PAGES.clear()
    pc.PAGES.update(parts.PAGES | {name: parts.PAGES[same] for name, same in parts.SAME_PAGE.items()})
    pc.Switches._ask_windows, pc.Switches._windows, pc.Switches._start_page = staticmethod(parts.ask), staticmethod(parts.power), staticmethod(parts.settings_page)
    arrange.Arranging.do_desktops = parts.do_desktops
    drawing.Drawing.easel = parts.no_paint
    watch.Watcher._commands = staticmethod(parts.commands)
    for module in (mind, brain, pilot):
        module.PROMPT = NOTE + module.PROMPT.replace("this Windows laptop", "this Mac").replace("a Windows laptop", "a Mac").replace("F12 opens Save as", "cmd+shift+s opens Save as")
    # What these leave out where there is no Windows is there now. The others keep their way for any other system.
    desktop.WINDOWS = server.WINDOWS = meetings.WINDOWS = True
