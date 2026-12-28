"""Reminders: understanding when, and speaking about it. The laptop keeps them, and rings at that moment if it is awake, else when it wakes."""

from __future__ import annotations

import datetime as dt
import math
import re

EVERY = {"day": "every day", "weekday": "every weekday", "week": "every week"}
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WORDS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
AMOUNTS = {**WORDS, "a": 1, "an": 1, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "forty five": 45, "forty-five": 45, "ninety": 90}
PARTS = {"morning": (9, 0), "afternoon": (14, 0), "evening": (19, 0), "night": (20, 0)}  # when you say no hour
_any = lambda words: "|".join(sorted(words, key=len, reverse=True))
CLOCK = re.compile(rf"(?:at |for )?(?:(half past|quarter past|quarter to) )?(?:(noon|midday|midnight)|(\d{{1,2}}|{_any(WORDS)})(?:[:.](\d\d))?)"
                   r"(?: ?(a\.?m\.?|p\.?m\.?|o'?clock))?(?: (?:in the (morning|afternoon|evening)|at (night)))?")
DAY = re.compile(rf"(?:on )?(?:(today|tomorrow|{_any(DAYS)})(?: (morning|afternoon|evening|night))?|(tonight)|(?:this )?(morning|afternoon|evening|night))")
SOON = re.compile(rf"in (?:(half an hour)|(an hour and a half)|(\d+|{_any(AMOUNTS)}) (and a half )?(second|sec|minute|min|hour|day|week)s?)(?: time)?")
AGAIN = re.compile(rf"(?:every|each) (day|weekday|week|morning|evening|night|{_any(DAYS)})")
ASKED = re.compile(r"\W*(?:(?:please|can you|could you|will you|hey|okay|ok|and) )*(?:remind me|(?:set|make|add|create) (?:me )?a reminder)\b[\s,]*(.*?)(?: please)?[\s.!?]*", re.I | re.S)
TIMER = re.compile(r"\b(?:(?:an?|the) )?((?:\d+|\w+)[ -](?:second|minute|hour)) timer\b", re.I)
RINGS = re.compile(r"\W*(?:(?:please|can you|could you|hey|okay|ok) )*(?:(?:set|start|make|put on|give me)(?: me)? (?:an? |the )?)?(?:timer (?:for |of )?(.+?)(?: (?:for|to|about) (.+?))?|"
                   r"(?:wake me(?: up)?|(?:set|make|put on)(?: me)? (?:an? |the )?alarm)(?: for| at)? (.+?))(?: please)?[\s.!?]*", re.I)
# Other ways to ask for one, and how they would be said plainly. They only count if every word is understood then.
_start = r"\W*(?:(?:please|can you|could you|hey|okay|ok|and) )*"
_forget = r"(?:don't|do not|dont) let me forget"
_need = r"i(?: (?:have|need|want|has)|'ve got| must| should)(?: to)?"
OTHERWISE = [(re.compile(_start + pattern + r"(?:,? please)?[\s.!?]*", re.I | re.S), plainly) for pattern, plainly in [
    (r"i (?:need|want|would like|'d like)(?: to have)? (?:a |another )?reminder,? (.+)", r"remind me \1"),
    (r"(.+?),? i (?:need|want|would like|'d like)(?: to have)? (?:a |another )?reminder,? ((?:for|about|to|of) .+)", r"remind me \1 \2"),
    (rf"{_forget} (.+)", r"remind me \1"),
    (rf"(.+?),? {_need} (.+?),? (?:so |and )?(?:{_forget}(?: (?:it|that|about it|about that|this))?|remind me(?: (?:of|about) (?:it|that))?)", r"remind me \1 to \2"),
    (rf"{_need} (.+?),? (?:so |and )?(?:{_forget}(?: (?:it|that|about it|about that|this))?|remind me(?: (?:of|about) (?:it|that))?)", r"remind me to \1"),
    (r"(?:tell|text|ping|notify|alert) me ((?!about|what|when|who|how|why|where)(?:.+ )?to .+)", r"remind me \1"),
    (r"(?:put|set) (?:in |up |on )?(?:a |another )?reminder (.+)", r"remind me \1"),
    (r"(?:the |my )?([^,]+?),? ((?:every|each) [^,]+),? remind me", r"remind me \2 about \1"),
    (r"(?:let me know|tell me|call me|shout) (?:when|after|once|in) (.+? (?:seconds?|minutes?|hours?))(?: (?:are|is|have|has)(?: gone)? (?:over|up|past|passed|by|done|gone))?", r"timer for \1")]]
# About one that is set already
CANCEL = re.compile(_start + r"(?:(?:cancel|delete|remove|stop|drop|clear|turn off|switch off|forget)(?: about)? (?:the |my |that )?(?:reminder|alarm|timer) (?:about|for|to|of|with|called) (.+?)|(?:cancel|delete|remove|stop|drop|clear|turn off|switch off|forget)(?: about)? (?:the |my |that )?"
                    r"(.+?) (?:reminder|alarm)|i (?:don't|do not|dont) (?:need|want) (?:the |my |that |a )?(?:(.+?) reminder|reminder (?:about|for|to|of) (.+?))(?: any ?more| any longer| now)?)(?:,? please)?[\s.!?]*", re.I)
LIST = re.compile(_start + r"(?:what (?:did|do) i (?:want|have|ask|need|asked) (?:you )?to (?:be reminded (?:of|about)|remember|remind me (?:of|about))(?: today)?|(?:what|which) reminders (?:do i have|are (?:there|set|on))(?: set)?|"
                  r"what (?:have i|did i) (?:set|got) (?:as )?reminders(?: for)?|what are you (?:going to )?remind(?:ing)? me (?:of|about))[\s.!?]*", re.I)
ABOUT = re.compile(r"(?:to|about|that|for|of)\s+(.+)", re.I | re.S)
UNFINISHED = re.compile(r".*\b(?:and|or|then|at|by|for|to|on|in|before|after|until|from|the|an?|my|every)", re.I | re.S)

# ---- what you say to one that has rung ----
_ONE = r"(?:(?:the|that|this|my|your) )?(?:last |new )?(?:reminder|notification|notice|alert|pop ?up|card|bubble)"
_WHERE = rf"(?: (?:(?:which|that)(?: is|'s) |there )?(?:in|on|of|from|for|with|at)(?: (?:the|{_ONE}|(?:the )?jellivo(?:'s)?(?: (?:window|bubble|app|page|card|icon))?|(?:the )?(?:corner|screen|jellyfish|octopus)))?)*"
_PRESS = r"(?:click|press|tap|hit|choose|select|push)(?:ed)?(?: on)?(?: (?:the|that|this|your))?"
_TICK = rf"(?:mark|set|tick|check)(?: off)?(?: (?:it|that|this|{_ONE}))?(?: (?:as|off|off as))?"
PRESSED = re.compile(rf"(?:{_PRESS}|{_TICK}) (?:done|dun|donne)(?: (?:button|one|option))?{_WHERE}|(?:dismiss|close|clear|remove|hide|get rid of|take away|tick off|answer) {_ONE}{_WHERE}|"
                     rf"(?:(?:i'm|i am|it's|it is|that's|that is) )?done with {_ONE}|{_ONE} (?:is |was )?(?:done|finished)")
FINISHED = re.compile(r"(?:(?:it's|its|it is|that's|thats|that is|this is|i'm|im|i am|i have|i've|ive|i) )?(?:already |all )?(?:done|did|finished)(?: (?:it|that|this|with (?:it|that|this)))?(?: already| now)?|dismiss(?: (?:it|that|this))?|mark (?:it|that|this)(?: off)?")
EVERYONE = re.compile(r"(?:dismiss|close|clear|remove|hide|tick off|(?:mark|click|press) done on) (?:all|everything|all (?:of )?(?:the|them|my|these|those)(?: reminders| notifications)?|all reminders|both(?: of them)?|(?:the|my|these) reminders)|"
                      r"(?:they(?:'re| are) |i(?:'ve| have) )?(?:all|both)(?: of them)?(?: are)? done(?: .{0,3})?")
SEEN = re.compile(r"(?:(?:ok|okay|got it|i got it|alright|all right|thanks|thank you|noted|i see|i know|sure|cool|great) ?)+")
LATER = re.compile(rf"(?:{_PRESS} )(?:(?:remind me )?later|(?:in )?(?:10|ten) minutes)(?: (?:button|one|option))?{_WHERE}|(?:remind|tell|ask) me (?:again )?(?:later|again)|snooze(?: (?:it|that|this|{_ONE}))?")
NOT_NOW = re.compile(r"(?:maybe )?later|not now|not yet|in a (?:bit|while|moment)")
AGAIN_AT = re.compile(rf"(?:(?:snooze|remind me|tell me)(?: (?:it|that|this|{_ONE}))?(?: again)?|again) (?:for )?(.+)")


def answered(text: str, name: str, now: dt.datetime | None = None) -> tuple[str, dt.datetime | None, bool] | None:
    """What you want with a reminder that has rung: "done", "all" or "later", and then until when.
    The last one says whether these words could also be about something else."""
    now = now or dt.datetime.now()
    said = " ".join(re.sub(r"[^\w\s':]", " ", text.lower().replace("’", "'")).split())
    called = re.escape(name.lower())
    said = re.sub(rf"\b{called}\b", "jellivo", said)
    said = re.sub(r"^(?:(?:hey|please|and|so|now|just|yes|yeah|no|well|oh|then|can you|could you|will you|i said|i mean|i want you to|jellivo)\s+|(?:ok|okay) (?=\S))+", "", said)
    said = re.sub(r"(?:(?<!\bnot)\s+(?:please|now|thanks|thank you|ok|okay))+$", "", said)
    short = re.sub(r"\s+jellivo$", "", said)
    for words in dict.fromkeys((said, short)):
        if EVERYONE.fullmatch(words):
            return "all", None, False
        if PRESSED.fullmatch(words):
            return "done", None, False
        if FINISHED.fullmatch(words):
            return "done", None, True
        if LATER.fullmatch(words) or NOT_NOW.fullmatch(words):
            return "later", now + dt.timedelta(minutes=10), bool(NOT_NOW.fullmatch(words))
        if (again := AGAIN_AT.fullmatch(words)) and (at := when(again[1] if again[1].startswith(("in ", "at ", "tomorrow", "tonight", "on ", "this ")) else f"in {again[1]}", now)) and not at[1]:
            return "later", at[0], False
        if SEEN.fullmatch(words):
            return "seen", None, True
    return None


def next_time(clock: re.Match, now: dt.datetime, day: dt.date | None, part: str | None) -> dt.datetime | None:
    """The moment that this time of day means. Without am or pm it is the next one that people are awake for."""
    how, named, hour, minute, half, *said = clock.groups()
    part = next(filter(None, said), part)
    if named:
        if how:
            return None
        hour, minute, half = 0 if named == "midnight" else 12, 0, "24"
    else:
        hour, minute = int(WORDS.get(hour, hour)), int(minute or 0)
        if how:
            minute = {"half past": 30, "quarter past": 15, "quarter to": 45}[how]
            hour = hour - 1 or 12 if how == "quarter to" else hour
        half = (half or "").replace(".", "").removesuffix("m") if half and half[0] in "ap" else ""
    if hour > 23 or minute > 59 or half in ("a", "p") and not 1 <= hour <= 12:
        return None
    if hour > 12 or hour == 0:
        half = "24"
    if not half and part:
        half = "a" if part == "morning" or part == "night" and hour in (12, 1, 2, 3, 4) else "p"
    hours = [hour] if half == "24" else [hour % 12 + 12 * (half == "p")] if half else [hour % 12, hour % 12 + 12]
    midnight = dt.datetime.combine(day or now.date(), dt.time())
    # "Tonight at 12" and "tomorrow at midnight" belong to the end of that day.
    late = lambda h: h < 5 and part == "night" or named == "midnight" and day is not None
    found = sorted(midnight + dt.timedelta(days=d + late(h), hours=h, minutes=minute) for d in ([0] if day else [0, 1]) for h in hours)
    later = [t for t in found if t > now]
    return next((t for t in later if half or t.hour >= 6), None)


def when(text: str, now: dt.datetime) -> tuple[dt.datetime, str] | None:
    """The moment that these words mean, and how it repeats. Nothing, unless every one of them is understood."""
    text = " ".join(text.lower().replace("’", "'").replace(",", " ").split()).removeprefix("for ")
    if found := SOON.fullmatch(text):
        half, more, amount, and_half, unit = found.groups()
        minutes = 30 if half else 90 if more else (int(AMOUNTS.get(amount, amount)) + (0.5 if and_half else 0)) * {"s": 1 / 60, "m": 1, "h": 60, "d": 1440, "w": 10080}[unit[0]]
        return (now + dt.timedelta(minutes=minutes), "") if 0 < minutes <= 60 * 24 * 370 else None
    every, day, part, clock, rest = "", None, None, None, text
    while rest:
        if not every and not day and (found := AGAIN.match(rest)):
            every = found[1]
        elif not day and not part and (found := DAY.match(rest)) and not (every and (found[1] or found[3])):
            named, part, tonight, this = found.groups()
            part = part or ("night" if tonight else this)
            day = None if every else now.date() if named in (None, "today") else now.date() + dt.timedelta(
                days=1 if named == "tomorrow" else (DAYS.index(named) - now.weekday() - 1) % 7 + 1)
        elif not clock and (found := CLOCK.match(rest)) and (found[1] or found[2] or found[4] or found[5] or rest.startswith("at ") or day or every):
            clock = found
        else:
            return None
        if rest[found.end():found.end() + 1].strip():
            return None  # it ended in the middle of a word
        rest = rest[found.end():].strip()
    if every in PARTS:
        every, part = "day", every
    weekday = DAYS.index(every) if every in DAYS else None
    if clock:
        at = next_time(clock, now, day, part)
    elif part:
        at = dt.datetime.combine(day or now.date(), dt.time(*PARTS[part]))
    else:  # "every Monday" and "tomorrow" without an hour: in the morning, and it says so
        at = dt.datetime.combine(day or now.date(), dt.time(9)) if every or day and day > now.date() else None
    if not at:
        return None
    if every:
        while at <= now or weekday is not None and at.weekday() != weekday or every == "weekday" and at.weekday() > 4:
            at += dt.timedelta(days=1)
    return (at, "week" if weekday is not None else every) if at > now else None


def understood(text: str, now: dt.datetime | None = None) -> dict | None:
    """A whole request such as "remind me at 6 to call mum", if it is plain. Everything else is up to the AI."""
    now = now or dt.datetime.now()
    if found := _understood(text, now):
        return found
    text = text.replace("’", "'")
    return next((found for pattern, plainly in OTHERWISE if (said := pattern.fullmatch(text)) and (found := _understood(said.expand(plainly), now))), None)


def _understood(text: str, now: dt.datetime) -> dict | None:
    text = TIMER.sub(r"timer for \1s", text)
    if found := RINGS.fullmatch(" ".join(text.lower().split())):
        long, about, at = found.groups()
        time = when(f"in {long}" if long else at if at.startswith(("tomorrow", "every ")) else f"at {at}", now)
        return plain(about or ("your timer is over" if long else "your alarm"), *time) if time else None
    if not (found := ASKED.fullmatch(text.strip())):
        return None
    words = found[1].split()
    for cut in range(len(words) - 1, 0, -1):  # first the time, as long as it goes
        if (about := ABOUT.fullmatch(" ".join(words[cut:]))) and (time := when(" ".join(words[:cut]), now)):
            return plain(about[1], *time)
    if about := ABOUT.fullmatch(found[1]):  # first what, then the time
        words = about[1].split()
        for cut in range(1, len(words)):
            if time := when(" ".join(words[cut:]), now):
                return plain(" ".join(words[:cut]), *time)
    return None


def which(text: str, listed: list[dict]) -> int | None:
    """The reminder that you want to cancel, by what it is about. Nothing if it isn't plain which one."""
    if not (found := CANCEL.fullmatch(text.replace("’", "'"))):
        return None
    words = lambda s: {re.sub(r"(?<=\w{3})s$", "", w) for w in re.findall(r"\w+", s.lower())} - {"the", "my", "a", "an", "to", "about", "for", "of", "take", "out", "put", "that", "at", "every"}
    if not (wanted := words(next(filter(None, found.groups())))):
        return None
    fitting = [r["id"] for r in listed if wanted <= words(r["text"])]
    return fitting[0] if len(fitting) == 1 else None


def plain(what: str, at: dt.datetime, every: str) -> dict | None:
    what = what.strip(" ,.")
    if not what or UNFINISHED.fullmatch(what):
        return None
    return {"text": what, "at": at.isoformat(" "), **({"every": every} if every else {})}


def following(at: float, every: str, now: float) -> float:
    """The next time for one that repeats. The clock on the wall counts, also when it changes in spring."""
    moment = dt.datetime.fromtimestamp(at)
    while moment.timestamp() <= now or every == "weekday" and moment.weekday() > 4:
        moment += dt.timedelta(days=7 if every == "week" else 1)
    return moment.timestamp()


def set_for(at: float, every: str, now: float) -> str:
    """For saying that it is set: "in 10 seconds", or when it is further away the time."""
    seconds = math.ceil(at - now - 0.05)
    if every or seconds > 90:
        return spoken(at, every, now)
    return "in a minute" if 55 <= seconds <= 65 else f"in {seconds} second{'s' * (seconds != 1)}"


def spoken(at: float, every: str = "", now: float | None = None) -> str:
    """For reading out: "tomorrow at 6 am"."""
    moment, today = dt.datetime.fromtimestamp(at), (dt.datetime.fromtimestamp(now) if now else dt.datetime.now()).date()
    clock = {(0, 0): "midnight", (12, 0): "noon"}.get((moment.hour, moment.minute)) or f"{moment.hour % 12 or 12}{f':{moment.minute:02}' if moment.minute else ''} {'am' if moment.hour < 12 else 'pm'}"
    away = (moment.date() - today).days
    name = DAYS[moment.weekday()].title()
    if every:
        return f"every {name if every == 'week' else every} at {clock}"
    day = {0: "today", 1: "tomorrow"}.get(away) or f"on {name}" + ("" if 0 < away < 7 else f" {moment.day} {moment:%B}")
    return f"{day} at {clock}"
