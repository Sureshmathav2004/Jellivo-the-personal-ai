"""What the laptop plays, for the iPhone to hear, and for echo.py. Windows hands out a copy of it, so nothing changes on the laptop."""

from __future__ import annotations

import ctypes
import functools
import sys
import threading
import time
from ctypes import POINTER, c_int64, c_ubyte, c_uint, c_uint64, c_void_p
from typing import Callable

RATE = 24000  # mono, 16 bits: about 3 MB a minute


class Format(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("kind", ctypes.c_ushort), ("channels", ctypes.c_ushort), ("rate", c_uint), ("bytes_a_second", c_uint),
                ("frame", ctypes.c_ushort), ("bits", ctypes.c_ushort), ("more", ctypes.c_ushort)]


@functools.cache
def _interfaces():
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    method = lambda name, *given: COMMETHOD([], HRESULT, name, *given)
    number, long, any_, out = (["in"], c_uint), (["in"], c_int64), (["in"], c_void_p), lambda kind: (["out"], POINTER(kind))

    class Client(IUnknown):
        _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
        _methods_ = [method("Initialize", number, number, long, long, (["in"], POINTER(Format)), any_), method("GetBufferSize", out(c_uint)),
                     method("GetStreamLatency", out(c_int64)), method("GetCurrentPadding", out(c_uint)), method("IsFormatSupported", number, any_, any_),
                     method("GetMixFormat", out(c_void_p)), method("GetDevicePeriod", out(c_int64), out(c_int64)), method("Start"), method("Stop"),
                     method("Reset"), method("SetEventHandle", any_), method("GetService", (["in"], POINTER(GUID)), out(POINTER(IUnknown)))]

    class Capture(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
        _methods_ = [method("GetBuffer", out(POINTER(c_ubyte)), out(c_uint), out(c_uint), out(c_uint64), out(c_uint64)),
                     method("ReleaseBuffer", number), method("GetNextPacketSize", out(c_uint))]

    return Client, Capture


def _open(rate: int):
    """A copy of what goes to the speakers or headphones that are in use now. Windows changes it to our format itself."""
    import comtypes

    from .sound import name_of, output_device

    Client, Capture = _interfaces()
    device = output_device()
    client = device.Activate(Client._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(Client)
    loopback, convert, good_quality, a_fifth_of_a_second = 0x00020000, 0x80000000, 0x08000000, 2_000_000
    wanted = Format(1, 1, rate, rate * 2, 2, 16, 0)
    client.Initialize(0, loopback | convert | good_quality, a_fifth_of_a_second, 0, ctypes.byref(wanted), None)
    capture = client.GetService(Capture._iid_).QueryInterface(Capture)
    client.Start()
    return client, capture, name_of(device)


def _listen(deliver: Callable[[bytes], None], failed: Callable[[str], None], stop: threading.Event, rate: int, silence_too: bool) -> None:
    import comtypes

    from .sound import name_of, output_device

    comtypes.CoInitializeEx(sys.coinit_flags)
    troubles, silent, size = 0, 2, rate // 25 * 2  # 40 ms
    while not stop.is_set():
        try:
            client, capture, device = _open(rate)
            got, opened = bytearray(), time.monotonic()
            looked = opened
            while not stop.wait(0.02):
                while capture.GetNextPacketSize():
                    data, frames, flags, *_ = capture.GetBuffer()
                    got += bytes(frames * 2) if flags & silent else ctypes.string_at(data, frames * 2)
                    capture.ReleaseBuffer(frames)
                while len(got) >= size:
                    packet = bytes(got[:size])
                    del got[:size]
                    if silence_too or any(packet):
                        deliver(packet)
                if time.monotonic() - opened > 5:
                    troubles = 0
                if time.monotonic() - looked > 2:
                    looked = time.monotonic()
                    if device and name_of(output_device()) not in (device, ""):
                        break  # headphones were plugged in, and the speakers are still there: they only play nothing any more
            client.Stop()
        except Exception as error:  # mostly headphones plugged in or out: the sound goes somewhere else now. Whatever it is, it is tried again and never ends in silence
            troubles += 1
            print("laptop sound:", type(error).__name__, error)
            if troubles > 5:
                return failed(str(error))
            stop.wait(0.5)


class Loopback:
    def __init__(self, deliver: Callable[[bytes], None], failed: Callable[[str], None], rate: int = RATE, silence_too: bool = False):
        """silence_too: also the pauses in a film. While no app plays anything at all, nothing comes in any case."""
        self._stop = threading.Event()
        threading.Thread(target=_listen, args=(deliver, failed, self._stop, rate, silence_too), name="laptop sound", daemon=True).start()

    def close(self) -> None:
        self._stop.set()
