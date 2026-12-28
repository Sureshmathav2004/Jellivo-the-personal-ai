"""What the laptop plays, on a Mac: macOS hands out a copy of it to a program that may record the screen (macOS 13 or newer)."""

from __future__ import annotations

import threading

import numpy as np
import objc
import ScreenCaptureKit as Kit
from Foundation import NSObject

SOUND, PICTURE = 1, 0


class Taker(NSObject, protocols=[objc.protocolNamed("SCStreamOutput"), objc.protocolNamed("SCStreamDelegate")]):  # else macOS' answers are misunderstood
    """macOS gives it the sound, piece by piece."""

    def stream_didOutputSampleBuffer_ofType_(self, _stream, piece, kind):
        import CoreMedia

        if kind != SOUND or not (block := CoreMedia.CMSampleBufferGetDataBuffer(piece)):
            return
        failed, raw = CoreMedia.CMBlockBufferCopyDataBytes(block, 0, CoreMedia.CMBlockBufferGetDataLength(block), None)
        if not failed:
            self.take(np.frombuffer(bytes(raw), np.float32))

    def stream_didStopWithError_(self, _stream, error):
        self.trouble = str(error.localizedDescription()) if error else "it stopped"


def _wait(ask, stop: threading.Event, seconds: float = 20):
    """macOS answers in a thread of its own."""
    done, answer = threading.Event(), []

    def take(*given) -> None:
        answer.extend(given)
        done.set()
    ask(take)
    for _ in range(int(seconds * 10)):
        if done.wait(0.1):
            return answer
        if stop.is_set():
            break
    raise RuntimeError("macOS didn't answer")


def listen(deliver, failed, stop: threading.Event, rate: int, silence_too: bool) -> None:
    troubles = 0
    while not stop.is_set():
        try:
            with objc.autorelease_pool():
                _once(deliver, stop, rate, silence_too)
        except Exception as error:  # whatever it is, it is tried again and never ends in silence
            troubles += 1
            print("laptop sound:", type(error).__name__, error)
            if troubles > 5:
                return failed(str(error))
            stop.wait(1)


def _once(deliver, stop: threading.Event, rate: int, silence_too: bool) -> None:
    import CoreMedia

    there, error = _wait(Kit.SCShareableContent.getShareableContentWithCompletionHandler_, stop)
    if not there:
        raise PermissionError(f"macOS doesn't let me hear what the laptop plays. Open System Settings, Privacy & Security, Screen & System Audio Recording, and switch Jellivo on ({error and error.localizedDescription()})")
    how = Kit.SCStreamConfiguration.alloc().init()
    how.setCapturesAudio_(True)
    how.setSampleRate_(rate)
    how.setChannelCount_(1)
    how.setWidth_(2)  # the picture comes with it, and is thrown away
    how.setHeight_(2)
    how.setMinimumFrameInterval_(CoreMedia.CMTimeMake(1, 1))
    left, size, lock = bytearray(), rate // 25 * 2, threading.Lock()  # 40 ms

    def take(values) -> None:
        with lock:
            left.extend((values * 32767).clip(-32768, 32767).astype("<i2").tobytes())
            while len(left) >= size:
                packet = bytes(left[:size])
                del left[:size]
                if (silence_too or any(packet)) and not stop.is_set():
                    deliver(packet)
    taker = Taker.alloc().init()
    taker.take, taker.trouble = take, ""
    stream = Kit.SCStream.alloc().initWithFilter_configuration_delegate_(Kit.SCContentFilter.alloc().initWithDisplay_excludingWindows_(there.displays()[0], []), how, taker)
    for kind in (SOUND, PICTURE):
        done, error = stream.addStreamOutput_type_sampleHandlerQueue_error_(taker, kind, None, None)
        if not done:
            raise RuntimeError(str(error))
    if error := _wait(stream.startCaptureWithCompletionHandler_, stop)[0]:
        raise RuntimeError(error.localizedDescription())
    try:
        while not stop.wait(0.2):
            if taker.trouble:
                raise RuntimeError(taker.trouble)
    finally:
        stream.stopCaptureWithCompletionHandler_(lambda _error: None)
