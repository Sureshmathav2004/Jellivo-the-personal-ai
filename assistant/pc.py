"""The laptop's own settings and switches, without clicking through Windows' Settings: brightness, Wi-Fi, Bluetooth, dark mode, pictures of the screen, lock, sleep and off."""

from __future__ import annotations

import asyncio
import ctypes
import datetime
import os
import re
import subprocess
from pathlib import Path

from .desktop import WINDOWS

ASK_SECONDS = 25
PAGES = {"bluetooth": "bluetooth", "wifi": "network-wifi", "wi-fi": "network-wifi", "internet": "network-wifi", "network": "network-wifi", "display": "display", "screen": "display", "night light": "nightlight", "battery saver": "batterysaver",
         "battery": "batterysaver", "power": "powersleep", "sleep": "powersleep", "printer": "printers", "printers": "printers", "sound": "sound", "windows update": "windowsupdate", "update": "windowsupdate", "updates": "windowsupdate",
         "background": "personalization-background", "wallpaper": "personalization-background", "colour": "colors", "color": "colors", "colours": "colors", "colors": "colors", "default apps": "defaultapps", "apps": "appsfeatures", "startup": "startupapps",
         "startup apps": "startupapps", "time": "dateandtime", "date": "dateandtime", "date and time": "dateandtime", "language": "regionlanguage", "keyboard": "keyboard", "mouse": "mousetouchpad", "touchpad": "devices-touchpad",
         "notification": "notifications", "notifications": "notifications", "storage": "storagesense", "airplane mode": "network-airplanemode", "vpn": "network-vpn", "hotspot": "network-mobilehotspot", "mobile hotspot": "network-mobilehotspot",
         "account": "yourinfo", "accounts": "yourinfo", "microphone": "privacy-microphone", "about": "about", "taskbar": "taskbar"}
WHAT = ["brightness", "wifi", "bluetooth", "dark mode", "screenshot", "lock", "sleep", "restart", "shut down", "empty recycle bin", "battery", "page"]
NAMES = {"wifi": "Wi-Fi", "bluetooth": "Bluetooth"}
BRIGHT = r"""$ErrorActionPreference='Stop'; $now=(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness
$to={to}; if ($to -ne $null) {{ $to=[Math]::Max(1,[Math]::Min(100,[int]$to)); $m=Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Select-Object -First 1
Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=[uint32]1; Brightness=[byte]$to}} | Out-Null }} else {{ $to=$now }}; "$now $to" """
RADIO = r"""$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Runtime.WindowsRuntime
$as=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
function Wait-For($what,$type) {{ $t=$as.MakeGenericMethod($type).Invoke($null,@($what)); if (-not $t.Wait(8000)) {{ throw 'too slow' }}; $t.Result }}
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null; [Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
$may=Wait-For ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]); if ("$may" -ne 'Allowed') {{ throw "access $may" }}
$one=Wait-For ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]) | Where-Object {{ $_.Kind -eq '{kind}' }} | Select-Object -First 1
if (-not $one) {{ 'none none'; exit }}; $was=$one.State; if ('{to}') {{ Wait-For ($one.SetStateAsync('{to}')) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null }}
$n=0; while ('{to}' -and "$($one.State)" -ne '{to}' -and $n -lt 20) {{ Start-Sleep -Milliseconds 100; $n++ }}; "$was $($one.State)" """
THEME = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def ask_windows(script: str) -> str:
    """Windows' own PowerShell, not the newer one, which doesn't know these."""
    done = subprocess.run([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\WindowsPowerShell\v1.0\powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=ASK_SECONDS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode or not done.stdout.strip():
        raise OSError((done.stderr.strip().splitlines() or ["no answer"])[0][:200])
    return done.stdout.strip().splitlines()[-1]


def dark(on: bool | None = None) -> bool:
    """Is it dark? on: make it so, for apps and Windows itself."""
    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, THEME, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            was = not winreg.QueryValueEx(key, "AppsUseLightTheme")[0]
        except OSError:
            was = False
        if on is not None:
            for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(not on))
            ctypes.windll.user32.SendMessageTimeoutW(ctypes.c_void_p(0xFFFF), 0x1A, 0, ctypes.c_wchar_p("ImmersiveColorSet"), 2, 500, None)
    return was


class Switches:
    """The part of the tools for the laptop itself."""

    _ask_windows = staticmethod(ask_windows)

    async def do_pc(self, what: str, to: str = "", page: str = "") -> dict:
        what, to = what.lower().strip(), str(to).lower().strip().rstrip("%")
        if what not in WHAT:
            raise ValueError(f"what can be {', '.join(WHAT)}")
        self.acted += 1
        if what == "brightness":
            return await self._brightness(to)
        if what in NAMES:
            return await self._radio(what, to)
        if what == "dark mode":
            on = {"on": True, "off": False}.get(to, None if to else True)
            if on is None:
                raise ValueError("to is on or off")
            was = await asyncio.to_thread(dark, on)
            self.did(f"switched dark mode {'on' if on else 'off'}", self._simply("the colours are as they were", asyncio.to_thread, dark, was))
            return {"result": f"Dark mode is {'on' if on else 'off'}{' already' if was == on else ''}."}
        if what == "page":
            return await self._settings_page(page)
        if what == "battery":
            state = await self.do_laptop_status()
            return {"result": "This PC has no battery." if state["battery"] == "none" else f"The battery is at {state['battery'].replace(', on battery', ', and it isn’t plugged in').replace(', charging', ', and it’s plugged in')}."}
        if what == "screenshot":
            await self.hands(self.desktop.step_aside)
            await asyncio.sleep(0.15)
            picture = await self.hands(self.desktop.picture)
            folder = Path(await self._into("pictures")) / "Screenshots"
            folder.mkdir(parents=True, exist_ok=True)
            file = folder / f"Screenshot {datetime.datetime.now():%Y-%m-%d %H%M%S}.png"
            await asyncio.to_thread(picture.save, file)
            self.did("took a picture of the screen")
            return {"result": f"The screenshot is in Pictures, Screenshots, as {file.stem}.", "path": str(file)}
        if what == "lock":
            await asyncio.to_thread(self._windows, "lock")
            return {"result": "Locked."}
        asks = {"sleep": ("Put the laptop to sleep?", "I can’t hear you until it is awake again."), "restart": ("Restart the laptop?", "Windows asks about anything that isn’t saved."),
                "shut down": ("Turn the laptop off?", "Windows asks about anything that isn’t saved."), "empty recycle bin": ("Empty the Recycle Bin?", "What is in it is deleted for good.")}[what]
        await self.approve(*asks)
        await asyncio.to_thread(self._windows, what)
        self.did(what)
        return {"result": {"sleep": "Good night.", "restart": "Restarting.", "shut down": "Turning off."}.get(what, "The Recycle Bin is empty.")}

    @staticmethod
    def _windows(what: str) -> None:
        quiet = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        if what == "lock":
            ctypes.windll.user32.LockWorkStation()
        elif what == "sleep":
            ctypes.windll.powrprof.SetSuspendState(0, 0, 0)
        elif what == "empty recycle bin":
            ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7)
        else:  # with any time but 0 it would close apps without asking about what isn't saved
            subprocess.run(["shutdown", "/r" if what == "restart" else "/s", "/t", "0"], check=True, **quiet)

    async def _brightness(self, to: str) -> dict:
        step = re.fullmatch(r"(up|down)(?: (\d+))?", to)
        if not step and not re.fullmatch(r"\d{1,3}|", to):
            raise ValueError("to is 0 to 100, up or down")
        level = "$null" if not to else to if not step else f"$now {'+' if step[1] == 'up' else '-'} {step[2] or 20}"
        try:
            was, now = map(int, (await asyncio.to_thread(self._ask_windows, BRIGHT.format(to=level))).split())
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print("brightness:", type(error).__name__, error)
            raise LookupError("Windows can’t change the brightness of this screen. An external screen has its own buttons for that") from error
        if to:
            self.did(f"set the brightness to {now}", self._simply("the brightness is as it was", self._brightness, str(was)))
        return {"result": f"The brightness is {'at' if not to else 'now'} {now} percent."}

    async def _radio(self, what: str, to: str) -> dict:
        name = NAMES[what]
        if to not in ("on", "off", ""):
            raise ValueError("to is on or off. For a certain network or device, open its page")
        if what == "wifi" and to == "off":
            await self.approve("Turn Wi-Fi off?", "Without internet I can’t hear or answer you. You would have to turn it on again yourself.")
        try:
            was, now = (await asyncio.to_thread(self._ask_windows, RADIO.format(kind={"wifi": "WiFi"}.get(what, "Bluetooth"), to=to.capitalize()))).lower().split()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"{what}:", type(error).__name__, error)
            opened = await self._settings_page(what)
            return {**opened, "result": f"Windows didn’t let me switch {name} directly. {opened['result']} Press its switch there"}
        if was == "none":
            raise LookupError(f"this laptop shows no {name}")
        if to and now != to:
            raise RuntimeError(f"{name} is still {now}. A key on the laptop, or airplane mode, may hold it")
        if to and was != now:
            self.did(f"turned {name} {now}", self._simply(f"{name} is {was} again", self._radio, what, was))
        return {"result": f"{name} is {now}{' already' if to and was == now else ''}."}

    async def _settings_page(self, page: str) -> dict:
        address = PAGES.get(re.sub(r"\b(?:settings?|the|my|page|options?)\b", " ", page.lower()).strip().replace("  ", " "))
        if not address:
            raise LookupError(f"no such page in Settings. There are: {', '.join(PAGES)}")
        await self._bring_up(self._start_page, f"ms-settings:{address}")
        self.did(f"opened the settings for {page}")
        return {"result": f"The settings for {page} are open."}

    @staticmethod
    def _start_page(address: str) -> None:
        if WINDOWS:
            os.startfile(address)


def country() -> str:
    """The country that this Windows is set to, as two letters, for prices and shops. Empty if it isn't known."""
    if not WINDOWS:
        return ""
    import ctypes

    found = ctypes.create_unicode_buffer(16)
    return found.value if ctypes.windll.kernel32.GetUserDefaultGeoName(found, 16) and re.fullmatch("[A-Z]{2}", found.value) else ""


# ---- what you say ------------------------------------------------------------------
_polite = r"(?:(?:please|now|can you|could you) )*"
_laptop = r"(?:the |my |this )?(?:laptop|computer|pc|machine|system|screen|windows)"
_some = r"(a bit|a little|a little bit|slightly|a lot|much|more)"
RULES = [
    (r"(?:(?:set|turn|put|change|make|bring) )?(?:the |my )?(?:screen )?brightness(?: level)?(?: up| down)?(?: to| at)? (\d{1,3})(?: percent)?", lambda n: ("brightness", n) if int(n) <= 100 else None),
    (r"(?:(?:set|turn|put|make) )?(?:the |my )?(?:screen )?brightness (?:to |at |all the way )?(?:to )?(?:the )?(full|max|maximum|highest|up full|half|minimum|min|lowest)", lambda w: ("brightness", {"half": "50"}.get(w, "5" if w[:3] in ("min", "low") else "100"))),
    (rf"(?:turn|bring|put|make|move) (?:the |my )?(?:screen )?brightness (?:{_some} )?(up|down|higher|lower)(?: {_some})?|(?:turn|bring) (up|down) (?:the |my )?(?:screen )?brightness(?: {_some})?",
     lambda a, way, b, way2, c: ("brightness", _step((way or way2) in ("up", "higher"), a or b or c))),
    (rf"(increase|raise|decrease|reduce|lower|dim) (?:the |my )?(?:screen )?(?:brightness|screen)(?: {_some})?", lambda way, much: ("brightness", _step(way in ("increase", "raise"), much))),
    (rf"(?:make )?(?:the |my |this )?(?:screen|display|it) (?:{_some} )?(?:is too )?(brighter|darker|dimmer|less bright)(?: {_some})?", lambda a, way, b: ("brightness", _step(way == "brighter", a or b))),
    (r"(?:the |my )?(?:screen|display) is (?:way |much |a bit )?too (bright|dark|dim)", lambda how: ("brightness", _step(how != "bright", None))),
    (r"what(?:'s| is) the (?:screen )?brightness(?: at)?|how bright is (?:the|my) screen", lambda: ("brightness", "")),
    (r"(?:turn|switch|put) (on|off) (?:the |my )?(wi-?fi|bluetooth)", lambda to, what: (what.replace("-", ""), to)),
    (r"(?:turn|switch|put) (?:the |my )?(wi-?fi|bluetooth) (on|off)", lambda what, to: (what.replace("-", ""), to)),
    (r"(enable|disable|activate|deactivate) (?:the |my )?(wi-?fi|bluetooth)", lambda to, what: (what.replace("-", ""), "on" if to in ("enable", "activate") else "off")),
    (r"is (?:the |my )?(wi-?fi|bluetooth) (?:turned |switched )?(?:on|off)", lambda what: (what.replace("-", ""), "")),
    (r"(?:turn|switch|put) (on|off) (?:the )?(?:dark|night) (?:mode|theme)|(?:turn|switch|put) (?:the )?(?:dark|night) (?:mode|theme) (on|off)", lambda a, b: ("dark mode", a or b)),
    (rf"(?:(?:turn|switch|put|go|change)(?: {_laptop})?(?: on| to| into| in)? )(?:the )?(dark|light) (?:mode|theme)", lambda how: ("dark mode", "on" if how == "dark" else "off")),
    (r"(?:take|make|grab|capture|do) (?:a |an )?(?:new )?(?:screen ?shot|picture of (?:the|my) screen|screen ?capture)(?: of (?:this|the screen|my screen|it))?|screen ?shot(?: this)?|capture (?:the|my) screen", lambda: ("screenshot", "")),
    (rf"lock {_laptop}|lock it", lambda: ("lock", "")),
    (rf"(?:put {_laptop} (?:to|in|into) sleep(?: mode)?|sleep mode|make {_laptop} sleep)", lambda: ("sleep", "")),
    (rf"(?:restart|reboot) {_laptop}", lambda: ("restart", "")),
    (r"(?:shut ?down|turn off|switch off|power off) (?:the |my |this )?(?:laptop|computer|pc|machine|system|windows)|(?:shut|turn|switch|power) (?:the |my |this )?(?:laptop|computer|pc|machine|system|windows) (?:down|off)", lambda: ("shut down", "")),
    (r"empty (?:the |my )?(?:recycle|recycling|rubbish|trash|waste)(?: bin| can)?|empty (?:the |my )?bin", lambda: ("empty recycle bin", "")),
    (rf"(?:what(?:'s| is) (?:the |my )?battery(?: level| percentage| life| at| on)?(?: right now| now| on)?|how much battery(?: life)? (?:do i have|is|have i got)(?: left)?|how(?:'s| is) (?:the |my )?battery(?: doing)?|(?:check|show)(?: me)? (?:the |my )?battery(?: level)?|"
     rf"battery (?:level|percentage|status)|is (?:it|{_laptop}) charging)", lambda: ("battery", "")),
]
RULES = [(re.compile(_polite + pattern), make) for pattern, make in RULES]
PAGE = re.compile(rf"{_polite}(?:(?:open|show|go to|bring up|take me to)(?: me)? )?(?:up )?(?:the |my )?(.+?) settings(?: page)?|(?:connect|pair) (?:my |the |a )?(?:headphones?|headset|earphones|earbuds|air ?pods|speakers?|bluetooth(?: \w+)?)(?: (?:to|with) .+)?")


def _step(up: bool, much: str | None) -> str:
    return f"{'up' if up else 'down'} {10 if much and ('bit' in much or 'little' in much or much == 'slightly') else 40 if much in ('a lot', 'much') else 20}"


def wanted(said: str) -> dict | None:
    for pattern, make in RULES:
        if (found := pattern.fullmatch(said)) and (which := make(*found.groups())):
            return {"what": which[0], **({"to": which[1]} if which[1] else {})}
    if (found := PAGE.fullmatch(said)) and (page := found[1] or "bluetooth") in PAGES:
        return {"what": "page", "page": page}
    return None
