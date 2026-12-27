"""Hears its name while the microphone of the page is off: "Hey Jellivo", "Jellivo, open my notes".

This happens on the laptop itself. No sound is kept or sent anywhere until the name was said: only then does Chrome begin to listen, as
after a click. It works only while somebody makes a sound, so a silent room costs nothing.

There are two ways. A small model knows how most people say "Hey Jellivo". It doesn't understand everybody, so you can also say the name a few
times: from then on it compares what it hears with that, in whatever accent, and needs no model.
"""

from __future__ import annotations

import array
import collections
import importlib.util
import math
import queue
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable, Iterator

from .echo import Echo

if TYPE_CHECKING:
    import numpy as np

RATE, BLOCK = 16000, 1600  # a tenth of a second
HERE = Path(__file__).resolve().with_name("heymodel")
# How the model spells the name, how much it is helped, and how sure it has to be. The last ones are the name alone.
_JELLIVO = ("▁JE LL Y ▁ VO", "▁JE LL I VO", "▁JE LL O VO", "▁JE LL E VO", "▁JE LL A ▁ VO", "▁JE LL Y V AL", "▁JE LL Y ▁ VO L", "▁JE LL Y F O", "▁JE LL A VO", "▁JE LL E V AL",
            "▁JE LI VE A", "▁JE LL A V A", "▁JE LL IF A", "▁JE LL A B O", "▁JE LL Y B O")  # it doesn't know the word, so it writes it in many ways
NAMES = {"jellivo": [*(f"{hey} {name} :2.0 #0.1 @hey" for hey in ("▁HE Y", "▁HI", "▁OKAY", "▁O K") for name in _JELLIVO), *(f"{name} :3.0 #0.08 @alone" for name in _JELLIVO[:-1])],
         "nova": ["▁HE Y ▁NO V A :2.0 #0.1 @hey", "▁HE Y ▁NO VER :2.0 #0.1 @hey", "▁HI ▁NO V A :2.0 #0.1 @hey", "▁OKAY ▁NO V A :2.0 #0.1 @hey", "▁O K ▁NO V A :2.0 #0.1 @hey",
                  "▁NO V A :3.0 #0.05 @alone", "▁NO VER :3.0 #0.08 @alone", "▁NO V ER :3.0 #0.08 @alone", "▁NO V AR :3.0 #0.08 @alone"]}
BEFORE, AFTER = 5, 8  # blocks that it also gets around a sound
KEPT = 30  # blocks that it still has, for the pause before the name and the name itself
MOST = 150  # blocks after the name, while Chrome starts
PAUSE = 3  # blocks of silence before the name: it stands at the beginning of what you say
LIKE = 0.43  # how far from the nearest of your examples it may be. Said again it is about 0.3 away, nearly all other talk 0.45 and more
FREER = 0.04  # and how much further, if somebody checks afterwards whose voice that was: you don't sound the same every day
CLOSE, SOON = 0.56, 60  # nearly the name. If that comes twice within so many blocks, you are calling again because it didn't hear you
HEARD, NEWS = 6, 0.3  # so many of your calls are kept beside your lesson, and only those that differ this much from it
AMID, SURER = 0.43, 0.04  # the same while other sound goes on, such as a video, and how much less it is if nobody checks afterwards whose voice that was
NOISY = 15  # blocks of sound without a pause: it may be the laptop itself that plays something
EXAMPLES, TRIES, LESSON_SECONDS = 8, 16, 90
SHORTEST, LONGEST = 15, 80  # steps of 20 ms that a name takes
SILENT_SECONDS, AGAIN_SECONDS = 5, 30  # without any sound from the microphone it is opened anew. After a failure it waits longer


def loudness(block: array.array) -> float:
    return math.sqrt(sum(v * v for v in block[::4]) / max(1, len(block) // 4))


class Ears:
    """The last seconds, and whether there is any sound in them."""

    def __init__(self):
        self.floor = 1e9  # the noise in the room: falls at once, rises slowly
        self.reset()

    def reset(self) -> None:
        self.past: collections.deque[tuple[array.array, float]] = collections.deque(maxlen=KEPT)
        self.quiet = PAUSE
        self.on_and_on = 0  # blocks of sound without a pause

    def _take(self, block: array.array) -> None:
        loud = loudness(block)
        self.floor = min(self.floor * 1.01, max(loud, 5))
        self.past.append((block, loud))
        self.quiet = 0 if loud > max(self.floor * 2, 40) else self.quiet + 1
        self.on_and_on = 0 if self.quiet >= PAUSE else self.on_and_on + 1


class Name(Ears):
    """Finds the name in the sound that it gets, said as most people say it."""

    checked = False  # as in Taught, where it matters

    def __init__(self, name: str):
        import sherpa_onnx

        with tempfile.TemporaryDirectory() as folder:
            words = Path(folder) / "names.txt"
            words.write_text("\n".join(NAMES[name.lower()]) + "\n", "utf-8")
            part = lambda what: str(HERE / f"{what}.onnx")
            self.model = sherpa_onnx.KeywordSpotter(tokens=str(HERE / "tokens.txt"), encoder=part("encoder"), decoder=part("decoder"), joiner=part("joiner"),
                                                    keywords_file=str(words), num_threads=1)
        super().__init__()

    def reset(self) -> None:
        super().reset()
        self.stream, self.given = None, 0

    def hear(self, block: array.array) -> tuple[int, int] | None:
        """The next tenth of a second. If the name was said: how many blocks ago it began and was over."""
        self._take(block)
        if self.quiet > AFTER:
            self.stream = None
            return None
        if not self.stream:
            if self.quiet:
                return None
            self.stream, self.given = self.model.create_stream(), 0
            for old, _ in list(self.past)[-BEFORE - 1:-1]:
                self._give(old)
        self._give(block)
        while self.model.is_ready(self.stream):
            self.model.decode_stream(self.stream)
            found = self.model.keyword_spotter.get_result(self.stream)
            if found.keyword:
                first, last = (round(self.given - at * RATE / BLOCK) for at in (found.timestamps[0], found.timestamps[-1]))
                self.given = 0
                self.model.reset_stream(self.stream)
                if found.keyword.strip() == "hey" or self._begins(first):
                    return first + 3, max(0, last - 2)
        return None

    def _give(self, block: array.array) -> None:
        self.stream.accept_waveform(RATE, [v / 32768 for v in block])
        self.given += 1

    def _begins(self, back: int) -> bool:
        """Is there a pause before the name? In "I like Jellivo" or, for Nova, in "a supernova" there is none, and nobody is called.
        back: how many blocks ago the O of it was."""
        louds = [loud for _, loud in self.past]
        name, before = louds[-back - 2:], louds[-back - 6:-back - 3]
        return len(before) < 3 or sum(loud < max(name) * 0.2 for loud in before) >= 2


class Taught(Ears):
    """Finds the name by the examples that you gave it."""

    checked = False  # is it checked afterwards whose voice that was?
    now, nearly = 0, -SOON  # blocks that it has heard, and when something was nearly the name

    def __init__(self, path: Path):
        import numpy as np

        with np.load(path) as file:
            self.examples = [file[name].astype(np.float32) for name in file.files]
        self.most = min(KEPT - 2, max(map(len, self.examples)) // 3 + 4)  # blocks: you may say it more slowly
        self.window = min(KEPT - 2, max(map(len, self.examples)) // 5 + 3)  # blocks in which it looks while other sound goes on
        super().__init__()

    def reset(self) -> None:
        super().reset()
        self.length = 0  # blocks since somebody began to speak, with the one before
        self.best: tuple[float, int] | None = None  # how far away it was, and how many blocks ago it was over
        self.least = 9.0, 0  # the same, also if that was too far
        self.amid: tuple[float, int, int] | None = None  # the same in the middle of that, and how many blocks ago it began

    def hear(self, block: array.array) -> tuple[int, int] | None:
        """As in Name."""
        paused = self.quiet >= PAUSE
        self._take(block)
        self.now += 1
        if paused and not self.quiet:
            self.length, self.best, self.amid, self.least = 1, None, None, (9.0, 0)
        if not self.length:
            return self._in_other_sound()
        self.length += 1
        over = self.quiet > PAUSE or self.length > self.most
        far, since, _ = nearest(self.examples, shape(joined([b for b, _ in self.past][-self.length:]))) if self.length > 3 else (9.0, 0, 0)
        self.least = min((self.least[0], self.least[1] + 1), (far, since))
        found = None
        if self.best and (over or far > self.best[0] - 0.005):  # it doesn't get any more like it
            found = self.length, self.best[1] + 1
        elif far < LIKE + FREER * self.checked:
            self.best = far, since
            found = (self.length, since) if over else None
        if over and not found and self.quiet > PAUSE and self.least[0] < CLOSE:  # said alone, not at the beginning of a sentence
            if self.checked and self.now - self.nearly < SOON:
                found = self.length, self.least[1]
            else:
                print(f"hey: nearly the name, {self.least[0]:.2f} away")
            self.nearly = self.now
        if found:
            self.nearly = -SOON
        if found or over:
            self.length = 0
        return found

    def _in_other_sound(self) -> tuple[int, int] | None:
        """A video never makes a pause for you, so there the name can begin at any moment."""
        if self.on_and_on < self.window and not self.amid:
            return None
        if self.on_and_on % 2 and self.quiet < PAUSE:  # this is enough, and half the work
            if self.amid:
                self.amid = self.amid[0], self.amid[1] + 1, self.amid[2] + 1
            return None
        far, since, long = nearest(self.examples, shape(joined([b for b, _ in self.past][-self.window:]), True), True)
        if self.amid and (far > self.amid[0] - 0.005 or self.quiet >= PAUSE):
            found, self.amid = (self.amid[2] + 1, self.amid[1] + 1), None
            return found
        if far < AMID - (0 if self.checked else SURER):
            self.amid = far, since, min(since + long // 5 + 2, KEPT - 2)
        return None


class Both(Name):
    """It has a new name, which you haven't taught it yet. Until then it also hears the old one, as you taught it that."""

    def __init__(self, name: str, before: Path):
        self.old = Taught(before)
        super().__init__(name)

    def reset(self) -> None:
        super().reset()
        self.old.reset()

    def hear(self, block: array.array) -> tuple[int, int] | None:
        self.old.checked = self.checked
        old = self.old.hear(block)
        return super().hear(block) or old


def shape(sound: bytes, all_of_it: bool = False) -> np.ndarray | None:
    """How the sound changes, every 20 ms, in a way that is the same for loud and soft, near and far. Else only of the parts with a voice."""
    import numpy as np

    from .ownvoice import speech
    from .voiceprint import BANDS, spectrum

    talk = np.frombuffer(sound, np.int16).astype(np.float32) / 32768
    if not all_of_it:
        talk, _ = speech(talk)
    if len(talk) < RATE * SHORTEST // 50:
        return None
    turn = np.cos(np.pi / BANDS * (np.arange(BANDS) + 0.5)[:, None] * np.arange(1, 14)).astype(np.float32)
    x = spectrum(talk) @ turn
    change = np.zeros_like(x)
    change[2:-2] = 2 * (x[4:] - x[:-4]) + x[3:-1] - x[1:-3]
    x = np.concatenate([(x - x.mean(0)) / (x.std(0) + 1e-3), change / (change.std(0) + 1e-3)], 1)[::2]
    return x / np.linalg.norm(x, axis=1, keepdims=True)


def nearest(examples: list[np.ndarray], heard: np.ndarray | None, anywhere: bool = False) -> tuple[float, int, int]:
    """How far the most similar example is from the beginning of what was heard, how many blocks ago that part was over, and how long the example is."""
    import numpy as np

    best = 9.0, 0, 0
    for example in examples if heard is not None else ():
        cost = 1 - example @ heard.T
        count, long = cost.shape
        if long <= count // 2:
            continue
        # The cheapest way through both, where either may be up to twice as fast as the other. It may begin a little later than the sound.
        last, before = np.full(long, 9e9, np.float32), np.full(long, 9e9, np.float32)
        latest = long if anywhere else 15
        last[:latest] = cost[0, :latest]
        for i in range(1, count):
            now = np.full(long, 9e9, np.float32)
            now[1:] = last[:-1] + cost[i, 1:]
            if i > 1:
                now[1:] = np.minimum(now[1:], before[:-1] + cost[i - 1, 1:] + cost[i, 1:])
            now[2:] = np.minimum(now[2:], last[:-2] + (cost[i, 1:-1] + cost[i, 2:]) / 2)
            before, last = last, now
        end = int(last.argmin())
        best = min(best, (float(last[end]) / count, (long - 1 - end) // 5, count))
    return best


class Lesson(Ears):
    """You say the name a few times. tell(step): how far it is."""

    def __init__(self, tell: Callable[[dict], None]):
        super().__init__()
        self.tell, self.tries, self.length, self.blocks = tell, [], 0, 0
        self._show(0)

    def _show(self, got: int, note: str = "") -> None:
        self.tell({"got": got, "of": EXAMPLES, "note": note})

    def hear(self, block: array.array) -> list[np.ndarray] | None:
        """The next tenth of a second. The examples, once there are enough that are like each other."""
        self._take(block)
        self.blocks += 1
        if not self.quiet:
            self.length += 1
        elif self.length and self.quiet > PAUSE + 1:
            said = shape(joined([b for b, _ in self.past][-self.length - 2:]))
            self.length = 0
            if said is None:
                return None
            if len(said) > LONGEST:
                self._show(len(self._alike()), "Only the name, please, and then a short pause.")
                return None
            self.tries.append(said)
            alike = self._alike()
            if len(alike) >= EXAMPLES:
                return alike
            if len(self.tries) >= TRIES:
                self.tries = []
                self._show(0, "They sounded very different. Let’s begin again where it is quiet.")
            else:
                self._show(len(alike))
        elif self.length:
            self.length += 1
        return None

    def _alike(self) -> list[np.ndarray]:
        """Without a cough or a click: the one that is like most of the others, and those."""
        near = lambda a, b: a is b or min(nearest([a], b)[0], nearest([b], a)[0]) < LIKE
        return max(([b for b in self.tries if near(a, b)] for a in self.tries), key=len, default=[])


class Microphone:
    """The laptop's own microphone, at 16 kHz. Other apps can use it at the same time."""

    def __init__(self):
        import sounddevice

        self.blocks: queue.Queue[array.array] = queue.Queue(100)
        self.stream = sounddevice.RawInputStream(RATE, BLOCK, channels=1, dtype="int16", callback=self._come)
        self.stream.start()

    def _come(self, data, _count, _time, _status) -> None:
        try:
            self.blocks.put_nowait(array.array("h", bytes(data)))
        except queue.Full:
            pass

    def next(self) -> array.array:
        try:
            return self.blocks.get(timeout=SILENT_SECONDS)
        except queue.Empty:
            raise OSError("no sound comes from the microphone") from None

    def close(self) -> None:
        import sounddevice

        self.stream.close()
        sounddevice._terminate()  # else it never notices that a headset was plugged in or taken away
        sounddevice._initialize()


class Listener:
    """called(sound): the name was said, and how it sounded. note(text): what is in the way, "" when it is over. examples: how you say it, if you taught it.
    before: how you said the name that it had before."""

    def __init__(self, name: str, called: Callable[[bytes], None], note: Callable[[str], None] = lambda text: None, examples: Path | None = None, before: Path | None = None):
        self.name, self.called, self.note, self.examples, self.before = name, called, note, examples, before
        self.lesson: Lesson | None = None
        self.checked = False  # does called() find out whose voice that was?
        self.open, self.echo = Microphone, Echo()
        self._over: threading.Event | None = None
        self._since: list[array.array] | None = None  # the name, and what was said after it
        self._name = 0  # how many blocks of that are the name

    @property
    def able(self) -> bool:
        """Does it know what the name sounds like?"""
        return self.teachable and (self.taught or self.known or self._old)

    @property
    def known(self) -> bool:
        """Is there a model that knows how most people say it?"""
        return self.name.lower() in NAMES and bool(importlib.util.find_spec("sherpa_onnx"))

    @property
    def _old(self) -> bool:
        return bool(self.before and self.before.exists())

    @property
    def teachable(self) -> bool:
        return bool(importlib.util.find_spec("sounddevice"))

    @property
    def taught(self) -> bool:
        return bool(self.examples and self.examples.exists())

    @property
    def on(self) -> bool:
        return self._over is not None

    def start(self) -> None:
        if (self.able or self.lesson) and not self._over:
            self._over = threading.Event()
            threading.Thread(target=self._run, args=(self._over,), name="hey", daemon=True).start()

    def stop(self) -> tuple[bytes, bytes]:
        """The page has the microphone now. What was said with the name, for it, and the part after the name."""
        if self._over:
            self._over.set()
        since, self._over, self._since = self._since, None, None
        return joined(since or []), joined((since or [])[self._name:])

    def teach(self, tell: Callable[[dict], None] | None) -> None:
        """You are going to say the name a few times. None: you have changed your mind."""
        self.lesson = Lesson(tell) if tell else None
        if tell:
            self.start()

    def learn(self, sound: bytes) -> None:
        """That was you, so from now on it also knows how you sound today. Your lesson itself stays, and only what is like it is added."""
        import numpy as np

        if not self.taught or (new := shape(sound)) is None:
            return
        with np.load(self.examples) as file:
            lesson, heard = ([file[name] for name in file.files if name.startswith("heard") == more] for more in (False, True))
        if lesson and NEWS < nearest(lesson, new)[0] < CLOSE and len(new) <= LONGEST:
            keep(self.examples, lesson, [*heard, new][-HEARD:])

    def go_on(self) -> None:
        """It wasn't you, or nobody could listen."""
        self._since = None

    def _ears(self) -> Ears:
        if self.taught or self._old and not self.known:
            return Taught(self.examples if self.taught else self.before)
        return (Both(self.name, self.before) if self._old else Name(self.name)) if self.able else Ears()

    def _run(self, over: threading.Event) -> None:
        ears = microphone = None
        said = ""
        while not over.is_set():
            try:
                ears = ears or self._ears()
                microphone = self.open()
                print("hey: listening", {Taught: "as you taught it", Name: "as most people say it", Both: "as most people say it, and for the name before"}.get(type(ears), ""))
                if said:
                    self.note(said := "")
                ears.reset()
                if self._listen(ears, microphone, over):
                    ears = None
            except Exception as error:  # no microphone, or another app has it for itself
                if not over.is_set() and not said:
                    print("hey:", type(error).__name__, error)
                    self.note(said := str(error) or type(error).__name__)
                over.wait(AGAIN_SECONDS)
            finally:
                if microphone:
                    try:
                        microphone.close()
                    except Exception as error:
                        print("hey, closing:", type(error).__name__, error)
                    microphone = None
                self.echo.stop()
                self.echo.failed = ""

    def _listen(self, ears: Ears, microphone, over: threading.Event) -> bool:
        """True: it has learned the name, and begins anew."""
        since = None
        for block in self._heard(microphone, over):
            if over.is_set():
                break
            if ears.on_and_on > NOISY:
                self.echo.start()
            if lesson := self.lesson:
                since, examples = None, lesson.hear(block)
                if examples or lesson.blocks > LESSON_SECONDS * RATE / BLOCK:
                    self.lesson = None
                    if examples:
                        keep(self.examples, examples)
                    lesson.tell({"done": bool(examples), "note": "" if examples else "I didn’t hear it often enough. Try again when it is quiet."})
                    return True
                continue
            if type(ears) is Ears:  # the lesson was broken off, and it knows nothing yet
                over.wait(0.1)
                continue
            if since is not None:  # the name was said, and Chrome isn't there yet
                if self._since is since and len(since) < MOST:
                    since.append(block)
                    continue
                self._since = since = None
                ears.reset()
            ears.checked = self.checked
            if found := ears.hear(block):
                past = [b for b, _ in ears.past]
                since = past[-found[0]:]
                self._name, self._since = len(since) - found[1], since
                self.called(joined(since))
        return False

    def _heard(self, microphone, over: threading.Event) -> Iterator[array.array]:
        while not over.is_set():
            yield from self.echo.clean(microphone.next())


def keep(path: Path, examples: list[np.ndarray], heard: Iterable[np.ndarray] = ()) -> None:
    """Only numbers are kept, not the sound. heard: calls of yours since the lesson."""
    import numpy as np

    new = path.with_suffix(".new.npz")
    np.savez(new, *[example.astype(np.float16) for example in examples], **{f"heard{n}": call.astype(np.float16) for n, call in enumerate(heard)})
    new.replace(path)


def joined(blocks: list[array.array]) -> bytes:
    return b"".join(b.tobytes() for b in blocks)


def spoke(sound: bytes) -> bool:
    """Did you go on after the name?"""
    blocks = array.array("h", sound)
    louds = [loudness(blocks[i:i + BLOCK // 4]) for i in range(0, len(blocks) - BLOCK // 4 + 1, BLOCK // 4)]
    if not louds:
        return False
    floor = sorted(louds)[len(louds) // 10]
    return sum(loud > max(floor * 3, 150) for loud in louds) >= 8
