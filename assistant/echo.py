"""Takes what the laptop itself plays out of what its microphone hears, so that it hears you while a video plays.

Windows hands out a copy of what goes to the speakers. The microphone hears the same a little later, changed by the room. An adaptive filter
learns that change (after J.-M. Valin, "On adjusting the learning rate in frequency domain echo cancellation", 2007) and takes it away. With
headphones there is nothing to take away, and then the sound stays as it is.
"""

from __future__ import annotations

import array
import collections
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    import numpy as np

RATE, BLOCK = 16000, 1600
STEP, PARTS = 320, 12  # 20 ms at a time. The room may echo for 240 ms
EARLY = 480  # samples: so much earlier than the sound comes, the filter begins
APART = 16000  # samples: at most so much later or earlier the microphone hears it, with all that waits on the way
ROOM = 1600  # samples: the loudest echo can come so much later than the straight way
LOOK_SECONDS, LOCK = 3, 12  # how much sound it needs to see how much later that is, and how clearly it has to stand out
LOUD = 60  # softer than that, the laptop's own sound can't be heard
PATIENCE, TOLD = 60, 200  # blocks in which it has to have learned something, and after which the log says how much
GONE_BLOCKS = 5  # without anything from Windows: nothing plays
CLOSE_BLOCKS = 300  # after so much silence it stops, so that it costs nothing


class Filter:
    """What the microphone hears of the laptop's own sound: learned from both."""

    def __init__(self):
        import numpy as np

        self.room = np.zeros((PARTS, STEP + 1), np.complex128)
        self.played = np.zeros((PARTS, STEP + 1), np.complex128)
        self.last, self.power, self.steps = np.zeros(2 * STEP), np.zeros(STEP + 1), 0
        self.left = self.guess = None  # smoothed: what is left, and what was taken away
        self.both, self.own = 0.0, 1e-9

    def __call__(self, heard: np.ndarray, played: np.ndarray) -> np.ndarray:
        import numpy as np

        self.last = np.concatenate([self.last[STEP:], played])
        self.played = np.roll(self.played, 1, 0)
        self.played[0] = np.fft.rfft(self.last)
        echo = np.fft.irfft((self.room * self.played).sum(0))[STEP:]
        rest = heard - echo
        zeros = np.zeros(STEP)
        error, power = np.fft.rfft(np.concatenate([zeros, rest])), (np.abs(self.played) ** 2).sum(0)
        self.power = np.maximum(0.8 * self.power + 0.2 * power, power)  # it can begin suddenly
        left, guess = np.abs(error) ** 2, np.abs(np.fft.rfft(np.concatenate([zeros, echo]))) ** 2
        if self.left is None:
            self.left, self.guess = left, guess
        # Where the rest rises and falls with the echo, the filter isn't right yet. Where it doesn't, that is you, and nothing is to be learned.
        more, louder = left - self.left, guess - self.guess
        self.left, self.guess = self.left + 0.1 * more, self.guess + 0.1 * louder
        weight = 0.02 * min(1, guess.sum() / (left.sum() + 1e-12))
        self.both += weight * ((more * louder).sum() - self.both)
        self.own += weight * ((louder * louder).sum() - self.own)
        wrong = min(max(self.both / (self.own + 1e-12), 0.003), 1)
        fast = np.minimum(0.5, wrong * guess / (left + 1e-12)) if self.steps > 60 else 0.25
        self.room += fast * error / (self.power + 1e-6) * self.played.conj()
        part = self.steps % PARTS
        shape = np.fft.irfft(self.room[part])
        shape[STEP:] = 0
        self.room[part] = np.fft.rfft(shape)
        self.steps += 1
        return rest


class Echo:
    """listen(deliver, failed): begins to hand over what the laptop plays, and returns something that can be closed."""

    def __init__(self, listen: Callable | None = None):
        self._listen, self._source = listen or _windows, None
        self._come: collections.deque[bytes] = collections.deque(maxlen=200)
        self._idle, self.failed = 0, ""
        self._forget()

    def _forget(self) -> None:
        self._played, self._heard = array.array("h"), array.array("h")
        self._waiting: collections.deque[tuple[int, array.array]] = collections.deque()  # from the microphone: where they begin, and the sound
        self._later: int | None = None  # how many samples later than Windows the microphone brings it
        self._filter: Filter | None = None
        self._missing = self._bad = self._since = 0
        self.less = 0.0  # by how much softer it is now, in dB

    @property
    def on(self) -> bool:
        return self._source is not None

    @property
    def works(self) -> bool:
        return self._filter is not None

    def start(self) -> None:
        """There is a lot of sound. Said again and again as long as there is."""
        self._idle = 0
        if not self._source and not self.failed:
            self._come.clear()
            self._forget()
            self._source = self._listen(self._come.append, lambda why: setattr(self, "failed", why))

    def stop(self) -> None:
        if self._source:
            self._source.close()
            self._source = None
            self._forget()

    def clean(self, block: array.array) -> list[array.array]:
        """The next tenth of a second from the microphone, without what the laptop plays. It can come a moment later."""
        if not self._source:
            return [block]
        got = b""
        while self._come:
            got += self._come.popleft()
        self._played.frombytes(got)
        self._waiting.append((len(self._heard), block))
        self._heard.extend(block)
        self._missing = 0 if got else self._missing + 1
        self._idle = 0 if got and any(abs(v) > LOUD for v in self._played[-RATE // 10::7]) else self._idle + 1
        waiting = [block for _, block in self._waiting]
        if self.failed or self._idle > CLOSE_BLOCKS:
            self.stop()
            return waiting
        if self._missing > GONE_BLOCKS or len(waiting) > GONE_BLOCKS:
            self._forget()  # when it goes on, it is not known how long that was
            return waiting
        if self._later is None:
            self._find()
        if self._later is None:
            self._waiting.clear()
            return waiting
        self._filter = self._filter or Filter()
        out = []
        while self._waiting and (first := self._waiting[0][0] - self._later) + BLOCK <= len(self._played):  # else Windows hasn't handed over that part yet
            out.append(self._take_out(self._waiting.popleft()[1], first))
            if not self._filter:
                return [*out, *waiting[len(out):]]
        keep = (LOOK_SECONDS + 2) * RATE
        if len(self._heard) > 2 * keep and len(self._played) > 2 * keep:  # both lose the same, so that they stay in step
            del self._heard[:keep], self._played[:keep]
            self._waiting = collections.deque((at - keep, block) for at, block in self._waiting)
        return out

    def _find(self) -> None:
        """How much later does the microphone hear it? Where both are most alike."""
        import numpy as np

        many = LOOK_SECONDS * RATE
        if len(self._heard) < many or len(self._played) < many or len(self._heard) // BLOCK % 5:
            return
        end = min(len(self._heard), len(self._played))
        heard, played = (np.frombuffer(a[end - many:end], np.int16).astype(np.float32) for a in (self._heard, self._played))
        if np.sqrt((played ** 2).mean()) < LOUD:
            return
        size = 2 * many
        a, b = np.fft.rfft(heard, size), np.fft.rfft(played, size)
        both = a * b.conj()
        band = slice(size * 200 // RATE, size * 5000 // RATE)  # what small speakers play well
        flat = np.zeros_like(both)
        flat[band] = both[band] / (np.abs(both[band]) + 1e-3)
        alike = np.abs(np.fft.irfft(flat))
        alike = np.concatenate([alike[-APART:], alike[:APART]])
        best, noise = int(alike.argmax()), np.median(alike)
        if alike[best] > LOCK * noise:  # the straight way can be softer than one of the echoes after it
            first = max(0, best - ROOM)
            straight = first + int(np.flatnonzero(alike[first:best + 1] > max(alike[best] * 0.3, noise * LOCK / 2))[0])
            self._later = straight - APART - EARLY

    def _take_out(self, block: array.array, first: int) -> array.array:
        """first: from where on that was played."""
        import numpy as np

        if first < 0:
            return block
        heard, played = np.frombuffer(block, np.int16) / 32768, np.frombuffer(self._played[first:first + BLOCK], np.int16) / 32768
        rest = np.concatenate([self._filter(heard[i:i + STEP], played[i:i + STEP]) for i in range(0, BLOCK, STEP)])
        before, after = (heard ** 2).mean() + 1e-9, (rest ** 2).mean() + 1e-9
        self.less += 0.05 * (10 * np.log10(before / after) - self.less)
        self._bad = self._bad + 1 if after > 1.5 * before else 0
        self._since += (loud := np.sqrt((played ** 2).mean()) * 32768 > LOUD)
        if loud and self._since == TOLD:
            print(f"hey: what the laptop plays is {self.less:.0f} dB softer for me now")
        if self._bad > 20 or loud and self._since == PATIENCE and self.less < 1:  # another device plays it now, or that wasn't the right place
            self._forget()
        if after > before:
            return block
        return array.array("h", (rest * 32768).clip(-32768, 32767).astype(np.int16).tobytes())


def _windows(deliver: Callable[[bytes], None], failed: Callable[[str], None]):
    from .loopback import Loopback

    return Loopback(deliver, failed, RATE, silence_too=True)
