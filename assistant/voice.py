"""The laptop's own voice as sound, for the iPhone.

An iPhone reads text out only when it likes to: while a page uses the microphone, it often stays silent. Sound that the page plays
itself always comes. So Windows makes the sound here, and the phone plays it. Windows' voices are on every laptop and take no memory.
"""

from __future__ import annotations

import array
import functools
import io
import sys
import wave

FASTER = 1.1
LOUD = 30000  # of 32767: while the microphone is on, an iPhone plays everything more quietly


@functools.cache
def voices() -> list[dict]:
    """The English voices of this laptop, its usual one first."""
    if sys.platform != "win32":
        return []
    try:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer

        usual = SpeechSynthesizer.default_voice.id
        found = [{"id": v.id, "name": v.display_name.removeprefix("Microsoft "), "language": v.language} for v in SpeechSynthesizer.all_voices]
    except (ImportError, OSError) as error:
        print("voice:", type(error).__name__, error)
        return []
    return sorted((v for v in found if v["language"].startswith("en")), key=lambda v: v["id"] != usual)


def sound(text: str, voice: str) -> tuple[int, bytes]:
    """The sentence as 16-bit sound, one channel, and how many values a second has. Takes about a tenth of a second."""
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader

    speaker = SpeechSynthesizer()
    speaker.voice = next(v for v in SpeechSynthesizer.all_voices if v.id == voice)
    speaker.options.speaking_rate = FASTER
    stream = speaker.synthesize_text_to_stream_async(text).get()
    reader, data = DataReader(stream.get_input_stream_at(0)), bytearray(stream.size)
    reader.load_async(stream.size).get()
    reader.read_bytes(data)
    return as_sound(bytes(data))


def as_sound(file: bytes) -> tuple[int, bytes]:
    """What is in a WAV file, as loud as it goes, without the silence at its ends."""
    with wave.open(io.BytesIO(file)) as wav:
        if (wav.getsampwidth(), wav.getnchannels()) != (2, 1):
            raise ValueError("not 16-bit sound with one channel")
        rate, values = wav.getframerate(), array.array("h", wav.readframes(wav.getnframes()))
    peak = max(max(values, default=0), -min(values, default=0))
    if not peak:
        return rate, b""
    heard = [i for i in range(0, len(values), 80) if abs(values[i]) > peak / 100] or [0]
    values = values[max(0, heard[0] - rate // 50):heard[-1] + rate // 8]
    return rate, array.array("h", (int(v * LOUD / peak) for v in values)).tobytes()
