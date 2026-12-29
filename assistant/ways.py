"""Learns by itself how you want things done that you ask for again and again, and then does them without thinking.

Each time Claude has done something for you without a hitch, the steps are kept. If the next time they were the same, that is the way to do it, and
from then on they are taken at once. It also sees what changes in between: after "play Garnet on YouTube" and "play Amber Road on YouTube" it can
play anything there. Kept are only steps that open, click, type or press something. Never learned: what Jellivo asks you about first (sending, deleting,
buying), what you want an answer to, and what means something else each time, such as "open this". "Close this tab" is fine: that is the same key each time. If a step isn't possible, or it ends in another
app than before, Claude takes over. And what you call wrong, undo or stop is forgotten.
"""

from __future__ import annotations

import json
import re
import time
from urllib.parse import quote, quote_plus

from .chains import Chains
from .desktop import BROWSERS
from .heed import tidy
from .memory import SECRET, Memory

STEPS = {"click", "type_text", "press_keys", "scroll", "switch_window", "minimize_window", "open_app", "open_url", "open_file", "wait", "sound"}
ANYWHERE = {"open_app", "open_url", "open_file", "switch_window", "sound"}  # when it begins with one of these, it doesn't matter what is in front
LOOKS = {"look_at_screen", "recall", "find_files", "show_numbers", "hide_numbers", "do_steps"}  # these change nothing
MISSES = {"click", "switch_window", "minimize_window", "open_app", "open_file"}  # when one of these doesn't find what it is for, it has done nothing
MOST_STEPS, MOST_WORDS, MOST_IN_BLANK, FIXED_WORDS = 12, 20, 6, 2
CANDIDATES = 3  # Claude doesn't do a thing the same way each time. So many ways of doing it are kept until one of them comes again
LONGEST_ANSWER = 30  # words. With more it told you something, which would be missing
KEPT, KEEP_DAYS = 200, 60  # so many ways, and how long one that was seen once waits for the second time
DOUBT_SECONDS, NO_SECONDS = 120, 20  # how soon "that was wrong" and "undo that" are about the last one, and how soon a mere "no" is
BLANK, ADDRESS = "{blank}", re.compile(r"\w+://\S*$")
# It means something else each time, or you want to know something.
CHANGES = re.compile(r"\b(?:it|its|this|that|these|those|them|they|here|there|he|him|his|she|her|again|same|other|another|one|ones|next|previous|last|latest|newest|new|recent|first|second|third|"
                     r"today|tonight|tomorrow|yesterday|now|current|monday|tuesday|wednesday|thursday|friday|saturday|sunday|morning|afternoon|evening|week|month|"
                     r"some|something|any|anything|random|different|else|more|yes|no|not|don't|dont|undo|instead|"
                     r"cheapest|dearest|best|worst|oldest|highest|lowest|biggest|largest|smallest|longest|shortest|nearest|closest|fastest|most|least)\b", re.I)
# Which one that is can only be told where they are, and only now.
CHOOSES = re.compile(r"\b(?:cheapest|dearest|best|worst|newest|latest|oldest|highest|lowest|biggest|largest|smallest|longest|shortest|nearest|closest|fastest|(?:most|least) \w+)\b", re.I)
POINTS = {"it", "its", "this", "that", "here", "now", "current", "next", "previous", "new"}  # these are about what is in front of you,
WHERE_YOU_ARE = {"press_keys", "scroll", "sound", "wait"}  # and so are these steps
ASKS = re.compile(r"\s*(?:what|who|whom|whose|when|where|why|which|how|is|are|am|was|were|do|does|did|have|has|had|should|shall|will|tell|read|explain|describe|summari[sz]e|sum|check|compare|count|"
                  r"find out|let me know|translate|remind|remember|learn|watch|write|draw|reply|answer|ask|send|message|text|call|email|mail|delete|remove|buy|order|pay|book|post|share)\b", re.I)
TOGGLES = re.compile(r"\w|space|f11|caps_?lock|media_play_pause|(?:audio_)?volume_mute|ctrl\+[biu]", re.I)  # the second time these do the opposite
VAGUE = set("a an the my our your i me we you can want to of for in on at up with open play search find look show go start run put get bring take make turn set switch use".split())
FAILED = re.compile(r"\b(?:couldn|can['’]?t|cannot|unable|sorry|didn['’]?t|doesn['’]?t|isn['’]?t|wasn['’]?t|not|no|failed|instead|but)\b", re.I)
PARTS = re.compile(r"\b(?:and|then|but|or|also|after|before|with|without|if)\b", re.I)


STARTS = re.compile(r"(?:(?:you know|i think|i want you to|i need you to|i'd like you to|go ahead and|go and|so|well|then|um+|uh+|can you|could you|can|quickly|let's|try to) )+(?=\w+ )")


def said_plainly(said: str) -> str:
    """ "Close the file explorer", "um close file explorer" and "I want you to close the file explorer" are the same request."""
    return " ".join(w for w in tidy(STARTS.sub("", tidy(said), count=1) if STARTS.match(tidy(said)) else said).split() if w not in ("the", "a", "an"))


def place(window) -> str:
    """Where you are: the app, and in a browser also the website."""
    if window.process not in BROWSERS:
        return window.process
    site = window.title.split(" - ")[-2:-1]
    return " ".join([window.process, *(re.sub(r"^\(\d+\)\s*", "", part) for part in site)]).strip()  # "(3)": so many are new there


def app(place_: str) -> str:
    return place_.split(" ")[0]


def put_in(value, blank: str):
    """The words that change go where the others were. In an address they are written in its own way."""
    if isinstance(value, dict):
        return {k: put_in(v, blank) for k, v in value.items()}
    if isinstance(value, list):
        return [put_in(v, blank) for v in value]
    if not isinstance(value, str):
        return value
    if not ADDRESS.match(value):
        return value.replace(BLANK, blank)
    path, mark, question = value.partition("?")
    return path.replace(BLANK, quote(blank, safe="")) + mark + question.replace(BLANK, quote_plus(blank))


def take_out(value, words: str):
    """The other way round."""
    if isinstance(value, dict):
        return {k: take_out(v, words) for k, v in value.items()}
    if isinstance(value, list):
        return [take_out(v, words) for v in value]
    if not isinstance(value, str):
        return value
    spelled = "|".join(re.escape(s) for s in dict.fromkeys((words, quote_plus(words), quote(words, safe=""))))
    return re.sub(rf"(?<!\w)(?:{spelled})(?!\w)", BLANK, value, flags=re.I)


def shape(steps: list[dict]) -> str:
    """The same for steps that do the same."""
    return json.dumps([[s["tool"], {k: v.casefold() if isinstance(v, str) else v for k, v in s["args"].items() if k != "what"}] for s in steps if s["tool"] != "wait"], sort_keys=True)


def learnable(said: str, steps: list[dict] | None = None) -> bool:
    return 2 <= len(said.split()) <= MOST_WORDS and (steps is not None and settled(said, steps) or not CHANGES.search(said)) and not ASKS.match(said) and not SECRET.search(said)


def settled(said: str, steps: list[dict]) -> bool:
    """Do these steps fit the next time too, though it says "this" or "next"? A key such as ctrl+w does, and so does a button that is called "Next"."""
    pointing = {word.lower() for word in CHANGES.findall(said)}
    return pointing <= POINTS and all(s["tool"] in WHERE_YOU_ARE or s["tool"] == "click" and pointing & set(re.findall(r"\w+", s["args"]["name"].lower())) for s in steps)


def differ(one: str, other: str) -> tuple[str, str, str, str] | None:
    """What both begin with, what each has of its own, and what both end with."""
    a, b = one.split(), other.split()
    left = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    right = next((i for i, (x, y) in enumerate(zip(a[left:][::-1], b[left:][::-1])) if x != y), min(len(a), len(b)) - left)
    begin, end = a[:left], a[len(a) - right:]
    mine, theirs = a[left:len(a) - right], b[left:len(b) - right]
    if len(begin) + len(end) < FIXED_WORDS or VAGUE.issuperset(begin + end) or not all(1 <= len(part) <= MOST_IN_BLANK and not PARTS.search(" ".join(part)) for part in (mine, theirs)):
        return None
    return " ".join(begin), " ".join(mine), " ".join(theirs), " ".join(end)


class Trail:
    """What is done for the request that Claude works on now."""

    def __init__(self, began: str = ""):
        self.steps: list[dict] = []
        self.began, self.trouble = began, ""  # began: where you were. trouble: why this can't be done from memory

    @property
    def clean(self) -> bool:
        return not self.trouble

    def spoil(self, why: str) -> None:
        """why: for the log, so without anything of yours in it."""
        self.trouble = self.trouble or why

    def failed(self, tool: str, error: Exception) -> None:
        if type(error) is not LookupError or tool not in MISSES:
            self.spoil(f"{tool} went wrong")

    def add(self, tool: str, args: dict, result: dict, clicked: str) -> None:
        """clicked: the name of the last control that was clicked. Its number changes."""
        if tool in LOOKS and "error" not in result:
            return
        how = str(result.get("result", ""))
        if tool not in STEPS:
            return self.spoil(f"{tool} needs thinking")
        if "error" in result or "NOT clicked" in how or "field now says" in how:
            return self.spoil(f"{tool} went wrong")
        if args.get("cannot_undo") or TOGGLES.fullmatch(args.get("keys", "")):
            return self.spoil(f"{tool} can't be done twice")
        args = {k: v for k, v in args.items() if v not in (None, "", False)}
        if "x" in args or "y" in args or tool == "click" and not clicked:
            return self.spoil(f"{tool} at a place without a name")
        if tool == "click":
            args = {"what": args.get("what") or clicked, "name": clicked} | {k: v for k, v in args.items() if k in ("button", "double", "kind")}
        self.steps.append({"tool": tool, "args": args})


class Ways:
    def __init__(self, memory: Memory):
        self.db, self.memory = memory.db, memory
        self.db.execute("CREATE TABLE IF NOT EXISTS ways(id INTEGER PRIMARY KEY, said TEXT, steps TEXT, place TEXT, ends TEXT, known INTEGER, used INTEGER DEFAULT 0, ts REAL)")
        self.db.execute("DELETE FROM ways WHERE NOT known AND ts < ?", (time.time() - KEEP_DAYS * 86400,))
        self.db.commit()
        self.chains = Chains(self.db)
        self._last: tuple[int, float] = (0, 0.0)  # the one that was used or seen last, and when
        self.trouble = ""  # why the last one wasn't learned, for the log

    def _rows(self, where: str = "1", *given) -> list[dict]:
        names = ("id", "said", "steps", "place", "ends", "known", "used")
        return [dict(zip(names, r)) | {"steps": json.loads(r[2])} for r in self.db.execute(f"SELECT {', '.join(names)} FROM ways WHERE {where} ORDER BY ts DESC", given)]

    # ---- learning --------------------------------------------------------------
    def seen(self, said: str, trail: Trail, answer: str, ends: str) -> bool:
        """Claude has done this for you. True: from now on it needs no thinking."""
        said, steps = tidy(said), trail.steps
        self.trouble = (trail.trouble or not 1 <= len(steps) <= MOST_STEPS and f"{len(steps)} steps" or not learnable(said, steps) and "it means something else each time"
                        or len(answer.split()) > LONGEST_ANSWER and "it told you something" or answer.rstrip().endswith("?") and "it asked you something" or FAILED.search(answer) and "its answer says that something is missing" or SECRET.search(json.dumps(steps)) and "it is secret"
                        or self.db.execute("SELECT 1 FROM put_aside WHERE what = ?", (f"way {said}",)).fetchone() and "it was deleted")
        if self.trouble:
            return False
        where = "" if steps[0]["tool"] in ANYWHERE else trail.began
        before = [w for w in self._rows("place = ?", where) if app(w["ends"]) == app(ends)]
        same = [w for w in before if said_plainly(w["said"]) == said_plainly(said)]
        said = same[0]["said"] if same else said  # as you said it the first time
        if any(shape(w["steps"]) == shape(steps) for w in same):
            self._keep(said, steps, where, ends, True)
            return True
        self.trouble = "other steps than before" if same else "it is the first time"
        for other in before:
            if other["known"] or not (parts := differ(said, other["said"])):
                continue
            begin, mine, theirs, end = parts
            now, then = take_out(steps, mine), take_out(other["steps"], theirs)
            if BLANK in json.dumps([s["args"] for s in now]) and shape(now) == shape(then):
                self._keep(" ".join(filter(None, (begin, BLANK, end))), now, where, ends, True, other["id"])
                return True
        self._keep(said, steps, where, ends, False)
        return False

    def _keep(self, said: str, steps: list[dict], where: str, ends: str, known: bool, instead: int | None = None) -> None:
        self.db.execute("DELETE FROM ways WHERE id = ? OR said = ? AND place = ? AND (known OR ? OR id NOT IN (SELECT id FROM ways WHERE said = ? AND place = ? AND NOT known ORDER BY ts DESC LIMIT ?))",
                        (instead or -1, said, where, known, said, where, CANDIDATES - 1))
        number = self.db.execute("INSERT INTO ways(said, steps, place, ends, known, ts) VALUES(?,?,?,?,?,?)", (said, json.dumps(steps), where, ends, int(known), time.time())).lastrowid
        self.db.execute("DELETE FROM ways WHERE id NOT IN (SELECT id FROM ways ORDER BY ts DESC LIMIT ?)", (KEPT,))
        self.db.commit()
        self._last = number, time.monotonic()

    def before(self, said: str) -> str:
        """For Claude: how it did this, or something like it, the last time. Then it needn't find out again, and does it in the same way."""
        said = tidy(said)
        if not learnable(said):
            return ""
        for way in self._rows("NOT known"):
            if (alike := said_plainly(way["said"]) == said_plainly(said)) or differ(said, way["said"]):
                steps = json.dumps(way["steps"], ensure_ascii=False)
                if len(steps) > 900:
                    return ""
                if alike:
                    return f"\n[You did this for me before, and these steps worked: {steps}. If they fit what you see, do them again in one go with do_steps]"
                return f"\n[For something like it, “{way['said']}”, these steps worked: {steps}. If that fits, do it in the same way for what I ask now, in one go with do_steps]"
        return ""

    # ---- using it ----------------------------------------------------------------
    def known(self, said: str) -> dict | None:
        """The way to do this, if there is one: {"id", "blank"}."""
        said = tidy(said)
        ways = self._rows("known")
        if found := next((w for w in ways if BLANK not in w["said"] and said_plainly(w["said"]) == said_plainly(said)), None):
            return {"id": found["id"], "blank": ""}
        for way in sorted(ways, key=lambda w: -len(w["said"])):
            if BLANK in way["said"]:
                begin, end = way["said"].split(BLANK)
                blank = said[len(begin):len(said) - len(end)].strip()
                if said.startswith(begin) and said.endswith(end) and len(said) > len(begin) + len(end) and len(blank.split()) <= MOST_IN_BLANK and not CHANGES.search(blank) and not PARTS.search(blank):
                    return {"id": way["id"], "blank": blank}
        return None

    def steps(self, number: int, blank: str = "") -> tuple[list[dict], str, str, bool]:
        """What to do, where it has to begin and in which app it ends, and whether this is the first time that it goes by itself."""
        [way] = self._rows("id = ?", number) or [None]
        if not way:
            raise LookupError("that has been forgotten")
        return put_in(way["steps"], blank), way["place"], app(way["ends"]), not way["used"]

    def worked(self, number: int) -> None:
        self.db.execute("UPDATE ways SET used = used + 1, ts = ? WHERE id = ?", (time.time(), number))
        self.db.commit()
        self._last = number, time.monotonic()

    def doubt(self, number: int | None = None, within: float = DOUBT_SECONDS) -> bool:
        """It went wrong, or you say so. It has to work twice again before it counts."""
        last, when = self._last
        if number is None and self.chains.doubt(within):
            return True
        if number is None and (not last or time.monotonic() - when > within):
            return False
        gone = self.db.execute("DELETE FROM ways WHERE id = ?", (number or last,)).rowcount
        self.db.commit()
        self._last = 0, 0.0
        return bool(gone)

    # ---- for you to see ------------------------------------------------------------
    def listed(self) -> list[dict]:
        return [{"id": w["id"], "said": w["said"].replace(BLANK, "…"), "used": w["used"]} for w in self._rows("known")] + self.chains.listed()

    def forget_seen(self, said: str | None = None) -> None:
        """You have deleted this request from the history, or all of it."""
        self.db.execute("DELETE FROM ways WHERE NOT known" + (" AND said = ?" if said is not None else ""), (tidy(said),) if said is not None else ())
        self.db.commit()

    def forget(self, number: int | None = None) -> None:
        """You have deleted it, so it isn't learned again. None: all of them, also what was seen only once. Below zero: what follows on something else."""
        if number is None or number < 0:
            self.chains.forget(None if number is None else -number)
            if number is not None:
                return
        for way in self._rows("id = ?", number) if number is not None else []:
            self.memory.put_aside(f"way {way['said']}")
        self.db.execute("DELETE FROM ways" + (" WHERE id = ?" if number is not None else ""), (number,) if number is not None else ())
        self.db.commit()
