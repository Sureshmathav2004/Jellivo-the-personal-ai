"""The laptop's sound: how loud it is, and whatever is playing, in any app."""

from __future__ import annotations

import functools
import sys
from concurrent.futures import ThreadPoolExecutor

_worker = ThreadPoolExecutor(1, "sound")


def sound(action: str, volume: int | None = None) -> str:
    return _worker.submit(_media if action in ("play", "pause", "next", "previous") else _loudness, action, volume).result(10)


def how_loud() -> tuple[float, bool]:
    """The volume from 0 to 1, and whether it is muted."""
    def ask():
        v = _speakers()
        return v.GetMasterVolumeLevelScalar(), bool(v.GetMute())
    return _worker.submit(ask).result(10)


def put_back(level: float, muted: bool) -> str:
    def do():
        v = _speakers()
        v.SetMasterVolumeLevelScalar(level, None)
        v.SetMute(muted, None)
    _worker.submit(do).result(10)
    return "the sound is off again" if muted else f"the volume is back at {round(100 * level)}%"


def _loudness(action: str, volume: int | None) -> str:
    v = _speakers()
    if action in ("mute", "unmute"):
        v.SetMute(action == "mute", None)
        return "the sound is off" if action == "mute" else "the sound is on"
    level = round(100 * v.GetMasterVolumeLevelScalar())
    step = 10 if volume is None else abs(int(volume))
    level = {"louder": level + step, "quieter": level - step, "set": step}[action]
    level = min(max(level, 0), 100)
    v.SetMasterVolumeLevelScalar(level / 100, None)
    if action != "quieter" and level:
        v.SetMute(False, None)
    return f"the volume is {level}%"


@functools.cache
def _interfaces():
    """How to talk to Windows' own volume control. Windows finds the methods by their place in the list, so unused ones count too."""
    from ctypes import POINTER, c_float, c_int, c_uint, c_void_p

    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    method = lambda name, *given: COMMETHOD([], HRESULT, name, *given)
    number, count, note, out = (["in"], c_float), (["in"], c_uint), (["in"], c_void_p), lambda kind: (["out"], POINTER(kind))

    class Volume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [
            method("RegisterControlChangeNotify", note), method("UnregisterControlChangeNotify", note),
            method("GetChannelCount", out(c_uint)),
            method("SetMasterVolumeLevel", number, note), method("SetMasterVolumeLevelScalar", number, note),
            method("GetMasterVolumeLevel", out(c_float)), method("GetMasterVolumeLevelScalar", out(c_float)),
            method("SetChannelVolumeLevel", count, number, note), method("SetChannelVolumeLevelScalar", count, number, note),
            method("GetChannelVolumeLevel", count, out(c_float)), method("GetChannelVolumeLevelScalar", count, out(c_float)),
            method("SetMute", (["in"], c_int), note), method("GetMute", out(c_int))]

    class Device(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [method("Activate", (["in"], POINTER(GUID)), count, note, out(POINTER(IUnknown))), method("OpenPropertyStore", count, out(c_void_p)), method("GetId", out(c_void_p))]

    class Devices(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [method("EnumAudioEndpoints", (["in"], c_int), count, out(c_void_p)),
                     method("GetDefaultAudioEndpoint", (["in"], c_int), (["in"], c_int), out(POINTER(Device)))]

    return Volume, Devices


def output_device():
    """The speakers or headphones that are in use now."""
    import comtypes

    _, Devices = _interfaces()
    devices = comtypes.CoCreateInstance(comtypes.GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), Devices)
    output, multimedia = 0, 1
    return devices.GetDefaultAudioEndpoint(output, multimedia)


def name_of(device) -> str:
    """What Windows calls it: always the same for the same speakers. Empty if it doesn't say."""
    import ctypes

    try:
        found = device.GetId()
        name = ctypes.wstring_at(found)
        ctypes.windll.ole32.CoTaskMemFree(ctypes.c_void_p(found))
        return name
    except Exception as error:
        print("speakers:", type(error).__name__, error)
        return ""


def _speakers():
    """Their volume control."""
    import comtypes

    Volume, _ = _interfaces()
    comtypes.CoInitializeEx(sys.coinit_flags)
    return output_device().Activate(Volume._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(Volume)


def _media(action: str, _: int | None) -> str:
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status

    manager = Manager.request_async().get()
    playing = [s for s in manager.get_sessions() if s.get_playback_info().playback_status == Status.PLAYING]
    if action == "pause" and not playing:
        raise RuntimeError("nothing is playing that Windows knows of")
    if action == "pause":
        worked = all([s.try_pause_async().get() for s in playing])
    else:
        session = (playing or [manager.get_current_session()])[0]
        if not session:
            raise RuntimeError("no app is ready to play something. Look at the screen")
        if action == "play" and playing:
            raise RuntimeError("something is playing already")
        worked = {"play": session.try_play_async, "next": session.try_skip_next_async, "previous": session.try_skip_previous_async}[action]().get()
    if not worked:
        raise RuntimeError("the app that is playing doesn't take that. Look at the screen")
    return {"play": "playing", "pause": "paused", "next": "skipped to the next one", "previous": "went back to the one before"}[action]
