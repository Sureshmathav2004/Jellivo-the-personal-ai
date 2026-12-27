"""Only your voice: whether it is you who is speaking, or somebody else, the television or a noise.

You teach it once with a few sentences. It keeps 192 numbers for each of them in data/voice.npz, never the sound.
It is no lock: a recording of you, or somebody who sounds much like you, can get through.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
import time
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Callable, NamedTuple

if TYPE_CHECKING:
    import numpy as np

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # numpy reads it once, when it is loaded. Every further thread takes 35 MB and is hardly faster

RATE, FRAME = 16000, 160
NEAR = 9  # frames: what is this close to a word belongs to it
KEPT_SECONDS = 20
WINDOW_SECONDS = 2.0  # a longer request is judged in pieces of this length
LEAST_SECONDS = 0.15  # less than this is no word
SURE_SECONDS = 1.2  # from here on, it can say in the middle of a sentence that this isn't you
# How much more like you than like the most similar of 400 strangers it has to be. A single word says less about who speaks,
# so less is asked of it: rather let somebody's "yes" through than not listen to yours.
LIMITS = [0.3, 0.5, 1.0, 1.5, 2.0, 3.0], [0.2, 0.7, 3.0, 3.7, 4.1, 4.3]
# In the middle of a sentence it looks again and again, and each look is another chance to be wrong. So there it takes more to be sure:
CERTAIN = 2.0  # this much above the limit, it is surely you
CLEARLY = 3.0  # this much below the limit, it is surely somebody else
DOUBTFUL = 0.5  # this much below it, three times in a row, as well
ALIKE = 200
LEARNED_ABOVE = 1.5  # from a request this far above the limit it learns how you sound on another day, or from further away
REMEMBERED_SECONDS = 300
PAUSE_FRAMES = 25  # a quarter of a second between two requests
LEARNED = 40  # voices of yours that it keeps for each device
SENTENCES = [
    "Hey Jellivo, open YouTube and look for some relaxing music.",
    "What’s the weather like today, and do I need an umbrella?",
    "Scroll down a little, then click on the first picture.",
    "Remind me at quarter past seven to call my friend back.",
    "Turn the volume up. Next tab. Go back. Close this window.",
    "Write an email that says I’ll be there on Thursday morning.",
]
ENOUGH_SECONDS, DONE_SECONDS = 1.8, 0.7  # of speech in each sentence, and the silence after it
SAME_VOICE = 0.45  # how alike two of your own sentences are at least
SURELY_YOU = 0.55  # hardly anybody else sounds as much like you as this
SAME_OTHER = 0.35  # two requests this much alike came from the same other person
OTHERS, OF_EACH = 12, 10  # people it can tell from you because you said that it wasn't you, and voices of each
OTHER = "other "  # what their names in the file begin with


class Verdict(NamedTuple):
    mine: bool
    sure: bool = True
    seconds: float = 0
    more: float = 0  # how far above the limit


def unit(x: np.ndarray) -> np.ndarray:
    import numpy as np

    return x / np.linalg.norm(x, axis=-1, keepdims=True)


def spoken(sound: np.ndarray) -> np.ndarray:
    """In which hundredths of a second somebody speaks."""
    import numpy as np

    count = len(sound) // FRAME
    if count < NEAR:  # too short for any word, and for the averages below
        return np.zeros(count, bool)
    loud = np.convolve(np.sqrt((sound[:count * FRAME].reshape(count, FRAME) ** 2).mean(1)), np.ones(5) / 5, "same")
    # Above the noise in the room, but some talk and all music have no pause that would show how loud that is.
    return loud > max(loud.max() * 0.1, min(np.percentile(loud, 10) * 2, loud.max() * 0.3), 0.002)


def speech(sound: np.ndarray) -> tuple[np.ndarray, int]:
    """Only the parts in which somebody speaks, and how many samples have passed since."""
    import numpy as np

    voice = spoken(sound)
    if not voice.any():
        return sound[:0], len(sound)
    near = np.convolve(voice, np.ones(NEAR), "same") > 0
    return sound[:len(voice) * FRAME].reshape(-1, FRAME)[near].reshape(-1), len(sound) - (int(np.flatnonzero(voice)[-1]) + 1) * FRAME


class OwnVoice:
    def __init__(self, path: Path):
        self.path = path
        self.places: list[str] = []  # the devices on which it has learned your voice
        self._prints: dict[str, np.ndarray] = {}  # how you sound on each of them
        self.model = None
        self._work = concurrent.futures.ThreadPoolExecutor(1, "own voice")
        self._resting: asyncio.TimerHandle | None = None
        self.refused: dict[int, tuple[str, str, np.ndarray]] = {}  # the last few: the words, where, and the voice
        self._number = 0
        self.refused_at = -1e9  # when it last left something out
        self.heard: tuple[str, np.ndarray, bool, float] | None = None  # the last request that was let through: where, the voice, learned from, when
        self.others: list[np.ndarray] = []  # people who sound like you
        self.lesson: Lesson | None = None
        self._clear()
        if path.exists():
            with zipfile.ZipFile(path) as file:  # numpy takes memory, so that waits until the microphone is on
                self.places = [name for f in file.namelist() if not (name := Path(f).stem).startswith(OTHER)]

    @property
    def prints(self) -> dict[str, np.ndarray]:
        if self.places and not self._prints:
            import numpy as np

            with np.load(self.path) as file:
                self._prints = {place: file[place] for place in self.places}
                self.others = [file[name] for name in file.files if name.startswith(OTHER)]
        return self._prints

    # ---- the sound -----------------------------------------------------------
    def _clear(self) -> None:
        self._sound, self._passed = bytearray(), 0  # the last seconds, and how many samples have been dropped before them
        self._from = 0  # where what you say now began
        self._judged: tuple[int, bool, Verdict] | None = None
        self._before = False  # was the last request yours? Words can come in after the sound of them has been counted to that one
        self._against = 0  # looks in a row that spoke against you
        self.mine = False  # in what is being said now, your voice was heard for sure
        self.passing = False  # as far as one can tell yet
        self._voice: np.ndarray | None = None  # the voice in this request
        self._new: np.ndarray | None = None  # the same, if it is surely yours and worth keeping

    def begin(self) -> None:
        """The microphone is on."""
        self._clear()
        self._stay_awake()
        self._work.submit(self._load)

    def rest(self, seconds: float = 60) -> None:
        """It is off. Give the memory back, unless it goes on again soon."""
        if self._resting:
            self._resting.cancel()
        self._resting = asyncio.get_running_loop().call_later(seconds, setattr, self, "model", None)

    def _load(self):
        if not self.model:
            from .voiceprint import Voiceprint

            self.model = Voiceprint()
        return self.model

    def hear(self, sound: bytes) -> None:
        self._sound += sound
        if self.lesson:
            self.lesson.hear()
        spare = len(self._sound) - KEPT_SECONDS * RATE * 2
        if spare > RATE:  # not for every packet
            del self._sound[:spare]
            self._passed += spare // 2

    def _since(self, start: int) -> np.ndarray:
        import numpy as np

        return np.frombuffer(bytes(self._sound[max(0, start - self._passed) * 2:]), np.int16).astype(np.float32) / 32768

    @property
    def now(self) -> int:
        return self._passed + len(self._sound) // 2

    # ---- who is it? ----------------------------------------------------------
    async def judge(self, place: str, going_on: bool = False) -> Verdict:
        """Is what has been said since the last request yours? going_on: in the middle of a sentence, so only the newest part counts."""
        if self.mine:
            return Verdict(True)
        now, start = self.now, self._from
        if self._judged and now - self._judged[0] < RATE // 10 and going_on <= self._judged[1]:
            return self._judged[2]
        everybody = Verdict(True, False)  # better than to listen to nobody
        if not self._sound or not self.places:
            return everybody
        try:
            verdict = await asyncio.get_running_loop().run_in_executor(self._work, self._judge, self._since(start), place, going_on)
        except Exception as error:
            print("own voice:", type(error).__name__, error)
            return everybody
        if start == self._from:
            if going_on and verdict.seconds >= SURE_SECONDS:
                self._against = self._against + 1 if verdict.more < -DOUBTFUL else 0
                verdict = verdict._replace(sure=verdict.sure or self._against > 2)
            self._judged, self.passing = (now, going_on, verdict), verdict.mine
            self.mine = verdict.mine and verdict.sure
        return verdict

    async def called(self, sound: bytes, place: str) -> bool:
        """Was it you who said the name? Such a short word leaves room for doubt, so what follows is checked as well."""
        import numpy as np

        self._stay_awake()
        try:
            verdict = await asyncio.get_running_loop().run_in_executor(self._work, self._judge, np.frombuffer(sound, np.int16).astype(np.float32) / 32768, place, False)
        except Exception as error:
            print("own voice:", type(error).__name__, error)
            return True
        finally:
            self.rest()
        if yours := verdict.mine or verdict.seconds < LEAST_SECONDS or verdict.more > -1:
            return yours
        print(f"hey: that voice is {-verdict.more:.1f} too far from yours")
        return False

    def _stay_awake(self) -> None:
        if self._resting:
            self._resting.cancel()
        self._resting = None

    def _judge(self, sound: np.ndarray, place: str, going_on: bool) -> Verdict:
        talk, _ = speech(sound)
        seconds, best = len(talk) / RATE, None
        if going_on:
            talk = talk[-int(SURE_SECONDS * RATE):]
        if len(talk) < LEAST_SECONDS * RATE:
            return Verdict(self._before, False, seconds)
        window = int(WINDOW_SECONDS * RATE)
        ends = range(len(talk), window - 1, -window // 2) if len(talk) > window * 1.25 else [len(talk)]
        for end in ends:  # the newest first
            piece = talk[max(0, end - window):end] if len(ends) > 1 else talk
            voice = self._load().of(piece)
            limit, you = self.limit(len(piece) / RATE), self.you(place)
            more = min(self.like_you(voice, you) - limit, self.unlike_others(voice, you, len(piece) / RATE))
            best = more if best is None else max(best, more)
            if more >= 0:
                self._voice = voice
                # Only what is like your lesson itself: else it could learn somebody else bit by bit.
                if len(piece) >= SURE_SECONDS * RATE and self.like_you(voice, self.you(place, len(SENTENCES))) - limit >= LEARNED_ABOVE:
                    self._new = voice
                break
        return Verdict(best >= 0, seconds >= SURE_SECONDS and (best >= CERTAIN or best < -CLEARLY), seconds, best)

    @staticmethod
    def limit(seconds: float) -> float:
        import numpy as np

        return float(np.interp(seconds, *LIMITS))

    def you(self, place: str, first: int | None = None) -> np.ndarray:
        """How you sound everywhere, and at this place. first: only what you have taught it."""
        import numpy as np

        prints = {name: p[:first] for name, p in self.prints.items()}
        here = [prints[place]] if len(prints.get(place, ())) > 2 else []
        return np.stack([unit(p.mean(0)) for p in [np.concatenate(list(prints.values())), *here]])

    def like_you(self, voice: np.ndarray, you: np.ndarray) -> float:
        import numpy as np

        crowd = np.sort(self._load().crowd @ voice)[-ALIKE:]
        return float(((you @ voice).max() - crowd.mean()) / crowd.std())

    def unlike_others(self, voice: np.ndarray, you: np.ndarray, seconds: float) -> float:
        """Below 0, this is rather one of those who you said aren't you."""
        if not self.others:
            return 99
        nearest = max(float(unit(o.mean(0)) @ voice) for o in self.others)
        return ((you @ voice).max() + (0.05 if seconds < 1 else 0) - nearest) * 20

    def next(self, place: str = "", mine: bool = False) -> None:
        """That was all of this request. What comes now is another one. place: where it was said, if it is one to learn from."""
        self._before = mine
        learned = bool(place) and self._new is not None and len(self.prints.get(place, ())) < LEARNED
        if learned:
            self._keep(place, self._new[None], add=True)
        if place:
            voice = self._new if learned else self._voice
            self.heard = None if voice is None else (place, voice, learned, time.monotonic())
        import numpy as np

        voice = spoken(self._since(max(self._from, self.now - 3 * RATE)))
        pauses = np.flatnonzero(np.convolve(~voice, np.ones(PAUSE_FRAMES), "valid") == PAUSE_FRAMES) if len(voice) else ()
        self._from = self.now - (len(voice) - int(pauses[-1]) if len(pauses) else 0) * FRAME  # you may have begun with the next one
        self._judged, self._against, self.mine, self.passing, self._voice, self._new = None, 0, False, False, None, None

    # ---- you put it right ----------------------------------------------------
    def refuse(self, text: str, place: str) -> int:
        """Keep what was not listened to for a moment, in case it was you."""
        talk, _ = speech(self._since(self._from))
        self._number += 1
        self.refused[self._number] = text, place, talk[-6 * RATE:]
        self.refused_at = time.monotonic()
        for old in list(self.refused)[:-3]:
            del self.refused[old]
        return self._number

    async def was_me(self, number: int) -> str:
        """The words. From now on it knows this way of speaking too."""
        text, place, talk = self.refused.pop(number, ("", "", None))
        if text and len(talk) >= LEAST_SECONDS * RATE and self.places:
            self.heard = None
            voice = await asyncio.get_running_loop().run_in_executor(self._work, lambda: self._load().of(talk))
            self._keep(place, voice[None], add=True)
        return text

    def not_me(self) -> str:
        """The last request wasn't yours. From now on it tells the two of you apart. Returns what to say."""
        import numpy as np

        heard, self.heard = self.heard, None
        if not heard or time.monotonic() - heard[3] > REMEMBERED_SECONDS:
            return "I don’t remember that voice any more. Tell me right after it happens."
        place, voice, learned, _ = heard
        if learned:  # it is the newest of them
            self._prints[place] = self.prints[place][:-1]
        if (self.you(place) @ voice).max() >= SURELY_YOU:
            return "That sounded so much like you that I can’t tell the difference."
        alike = [float(unit(o.mean(0)) @ voice) for o in self.others]
        if alike and max(alike) >= SAME_OTHER:
            n = alike.index(max(alike))
            self.others[n] = np.concatenate([self.others[n], voice[None]])[-OF_EACH:]
        else:
            self.others = [*self.others, voice[None]][-OTHERS:]
        self._save()
        return "Okay, that wasn’t you. I’ll leave that voice out from now on."

    def _keep(self, place: str, voices: np.ndarray, add: bool = False) -> None:
        import numpy as np

        before, taught = self.prints.get(place), len(SENTENCES)
        if add and before is not None:
            voices = np.concatenate([before[:taught], np.concatenate([before[taught:], voices])[-2 * LEARNED:]])
        self._prints[place] = voices
        self._save()

    def _save(self) -> None:
        import numpy as np

        temporary = self.path.with_suffix(".tmp.npz")
        np.savez(temporary, **self._prints, **{f"{OTHER}{n}": o for n, o in enumerate(self.others)})
        temporary.replace(self.path)
        self.places = list(self._prints)

    def forget(self) -> None:
        self.places, self._prints, self.others, self.heard = [], {}, [], None
        self.refused.clear()
        self.path.unlink(missing_ok=True)


class Lesson:
    """You read a few sentences aloud, so that it knows your voice."""

    def __init__(self, voice: OwnVoice, place: str, tell: Callable[[dict], None]):
        self.voice, self.place, self.tell = voice, place, tell
        self.voices: list[np.ndarray] = []
        self.odd = 0  # sentences in a row that sounded like somebody else
        self._working: asyncio.Task | None = None
        self._packets = 0
        self._start()

    def _start(self, note: str = "") -> None:
        self.start, self.note = self.voice.now, note
        self._show(0)

    def _show(self, heard: float) -> None:
        self.tell({"step": len(self.voices), "of": len(SENTENCES), "text": SENTENCES[len(self.voices)], "heard": round(min(heard, 1), 2), "note": self.note})

    def hear(self) -> None:
        self._packets += 1
        if self._packets % 5 or self._working and not self._working.done():
            return
        talk, silent = speech(self.voice._since(self.start))
        self._show(len(talk) / RATE / ENOUGH_SECONDS)
        if len(talk) >= ENOUGH_SECONDS * RATE and silent >= DONE_SECONDS * RATE:
            self._working = asyncio.create_task(self._take(talk))

    async def _take(self, talk: np.ndarray) -> None:
        import numpy as np

        voice = await asyncio.get_running_loop().run_in_executor(self.voice._work, lambda: self.voice._load().of(talk))
        if self.voice.lesson is not self:
            return
        if self.voices and unit(np.mean(self.voices, 0)) @ voice < SAME_VOICE:
            self.odd += 1
            if self.odd < 3:
                return self._start("That sounded different from before. Once more, please, without anybody else talking.")
            self.voices, self.odd = [], 0
            return self._start("I heard more than one voice. Let’s begin again where it is quiet.")
        self.voices.append(voice)
        self.odd = 0
        if len(self.voices) < len(SENTENCES):
            return self._start()
        self.voice.lesson = None
        self.voice._keep(self.place, np.stack(self.voices))
        self.tell({"done": True})
