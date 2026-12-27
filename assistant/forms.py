"""Filling in forms: all that you say in one go gets into the right boxes, and while you dictate you move between boxes by voice. Nothing here sends a form."""

from __future__ import annotations

import re
import time

from .desktop import BROWSERS, Element, plain

BOXES = ("Edit", "ComboBox", "Spinner")
TICKS = ("CheckBox", "RadioButton")
MOST_TABS = 8  # links and buttons can lie between two boxes
YES = re.compile(r"\W*(?:yes|on|true|tick(?:ed)?|check(?:ed)?|x|selected?)\W*", re.I)
LATE_SECONDS = 1.0  # how long a busy browser may take to tell what is in a box, or which one the cursor is in
LIST_SECONDS = 1.2  # how long a list of suggestions may take to open

# ---- what you say while you dictate ---------------------------------------------
_box = r"(?:text ?box(?:es)?|box|field|blank|question|entry)"
_go = r"(?:(?:please |now |and |then |okay |ok )*(?:go|move|jump|switch|skip|take me)(?: on| back| over)?(?: to)? )"
_next = rf"(?:{_go}?(?:the )?next (?:one|{_box})|{_go}(?:the )?next|next box please)"
_previous = rf"{_go}?(?:the )?(?:previous|last) {_box}|{_go}(?:the )?previous(?: one)?|go back (?:one|a) {_box}"
_clear = rf"(?:clear|empty|wipe) (?:this |that |the |it)?(?:{_box})?"
NEXT, PREVIOUS, CLEAR = (re.compile(rf"\W*(?:{p})\W*", re.I) for p in (_next + "|next", _previous + "|previous", _clear))
NAMED = re.compile(rf"\W*{_go}(?:the )?(?P<name>[\w'’ /-]{{2,40}}?) {_box}\W*", re.I)
WRITE_IN = re.compile(rf"\W*(?:(?:in|into|for) (?:the )?(?P<one>[\w'’ /-]{{2,40}}?) {_box}\W+(?:(?:write|type|put|enter|say)\W+)?(?P<this>.+)|(?:write|type|put|enter) (?P<that>.+) (?:in|into) (?:the )?(?P<two>[\w'’ /-]{{2,40}}?) {_box}\W*)", re.I | re.S)
BETWEEN = re.compile(r"[\s,.;]*\b(?:(?:and |then )*(?:(?:go|move|jump) (?:on )?to )?(?:the )?(next|previous) (?:text ?box|box|field))\b(?! (?:is|was|to|of|has|will|on|down|over)\b)[\s,.;:]*", re.I)


def parts(text: str) -> list[tuple[str, str]]:
    """What you dictate, as moves and words in their order: go (next, previous or a name), clear and text. Only words: a single text."""
    if NEXT.fullmatch(text):
        return [("go", "next")]
    if PREVIOUS.fullmatch(text):
        return [("go", "previous")]
    if CLEAR.fullmatch(text):
        return [("clear", "")]
    if found := NAMED.fullmatch(text):
        return [("go", found["name"])]
    if found := WRITE_IN.fullmatch(text):
        return [("go", found["one"] or found["two"]), ("text", (found["this"] or found["that"]).strip())]
    out, pieces = [], BETWEEN.split(text)
    for i, piece in enumerate(pieces):
        if i % 2:
            out.append(("go", piece.lower()))
        elif piece.strip(" ,.;"):
            out.append(("text", piece.strip()))
    return out


# ---- short boxes need no thinking ---------------------------------------------------
DIGITS = {**{w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine".split())}, "oh": "0", "o": "0", "nought": "0"}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_TEENS = {w: 10 + i for i, w in enumerate("ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
SMALL = {"of", "the", "and", "upon", "on", "de", "la", "van", "von"}


def value_for(name: str, words: str) -> str | None:
    """How these words belong into a box with this name. None: that takes more than a rule."""
    name, words = plain(name), words.strip(" ,.!?")
    has = lambda *kinds: any(re.search(rf"\b{k}\b", name) for k in kinds)
    if has("e ?mail", "email address", "e mail address"):
        tens = rf"\b({'|'.join(_TENS)})[ -]({'|'.join(w for w in DIGITS if len(w) > 2 and w not in ('zero', 'nought'))})\b"
        text = re.sub(tens, lambda m: number(m[0]), words.lower())
        text = " " + " ".join(DIGITS.get(w, number(w) or w) for w in text.split()) + " "
        for said, mark in (("at sign", "@"), ("at the rate(?: of)?", "@"), ("at", "@"), ("dot", "."), ("full stop", "."), ("point", "."), ("underscore", "_"), ("hyphen|dash|minus", "-"), ("plus", "+")):
            text = re.sub(rf"\s+(?:{said})\s+", mark, text)
        text = "".join(text.split())
        return text if EMAIL.fullmatch(text) else None
    if has("phone", "mobile", "telephone", "tel", "contact number", "cell"):
        text = re.sub(r"\b(double|triple) (\w+)\b", lambda m: " ".join([m[2]] * (2 if m[1].lower() == "double" else 3)), words, flags=re.I)
        text = re.sub(r"^\s*plus\b", "+", text, flags=re.I)
        text = "".join(DIGITS.get(w.lower(), w) for w in re.split(r"[\s().-]+", text))
        return text if re.fullmatch(r"\+?\d{5,16}", text) else None
    if has("post ?code", "zip", "zip code"):
        text = " ".join(DIGITS.get(w.lower(), w) for w in words.split()).upper()
        flat = text.replace(" ", "")
        if re.fullmatch(r"[A-Z]{1,2}\d[A-Z\d]?\d[A-Z]{2}", flat):
            return f"{flat[:-3]} {flat[-3:]}"
        return flat if re.fullmatch(r"\d{4,6}", flat) else None
    if has("age", "quantity", "amount", "number of \\w+", "how many", "years"):
        return number(words)
    if has("name", "first name", "last name", "surname", "city", "town", "county", "country", "state", "street", "address", "address line \\d", "company", "employer", "job title", "nationality") and len(words.split()) <= 7:
        if re.search(r"\b(?:comma|dot|dash|hyphen|no|sorry|new line|um+|uh+)\b", words, re.I):
            return None
        return " ".join(w if i and w.lower() in SMALL else w[:1].upper() + w[1:] for i, w in enumerate(words.split()))
    return None


def spoken_numbers(said: str) -> list[str]:
    """The long numbers in what they said, digit by digit: "oh seven double oh nine ..." An AI miscounts those."""
    out, run, times = [], "", 1
    for word in [*re.findall(r"\d+|[a-z]+", said.lower()), "."]:
        if word in ("double", "triple"):
            times = 2 if word == "double" else 3
        elif digit := (word if word.isdigit() else DIGITS.get(word)):
            run, times = run + digit * times, 1
        else:
            out += [run] if len(run) >= 7 else []
            run, times = "", 1
    return out


def as_said(value: str, said: str) -> str:
    """A phone number or the like as they said it, if the AI made a slip in it."""
    digits = re.sub(r"\D", "", value)
    if len(digits) < 6 or not re.fullmatch(r"[+\d\s().-]+", value):
        return value
    runs = spoken_numbers(said)
    if any(run.lstrip("0") in digits for run in runs):
        return value
    near = [run for run in runs if abs(len(run) - len(digits)) <= 2 and run[:3] == digits[:3]]
    return near[0] if len(near) == 1 else value


def number(words: str) -> str | None:
    if re.fullmatch(r"\d+(?:\.\d+)?", words):
        return words
    total = 0
    for w in re.split(r"[\s-]+", words.lower()):
        if w in _TENS and not total:
            total = _TENS[w]
        elif w in _TEENS and not total:
            total = _TEENS[w]
        elif w in DIGITS and len(w) > 2 and total % 10 == 0 and (not total or total >= 20):
            total += int(DIGITS[w])
        else:
            return None
    return str(total)


def short(line: str, words: str) -> str:
    """A few words in a box are no sentence, so the full stop goes, unless you said it."""
    return line[:-1] if line.endswith(".") and not line.endswith("..") and len(line.split()) <= 6 and not re.search(r"[.!?]\s", line) and not re.search(r"full stop|period|dot", words, re.I) else line


def bare(name: str) -> str:
    """A box's name without the star of a must."""
    return re.sub(r"\s*\b(?:required|optional|mandatory)\b\s*", " ", plain(name)).strip()


class Forms:
    """The part of the tools that fills in forms."""

    def _box_called(self, name: str, among: list[Element], kinds: tuple[str, ...] = BOXES + TICKS) -> Element | None:
        """The box with this name: the same words, or as the only one, these words among others."""
        want = bare(name)
        there = [e for e in among if e.kind in kinds and e.name]
        if exact := [e for e in there if bare(e.name) == want]:
            return exact[0]
        words = set(want.split())
        near = [e for e in there if words and words <= set(bare(e.name).split())]
        if len(near) > 1:  # "name" is also a part of "company name", so the shortest, if it is the only one that short
            near.sort(key=lambda e: len(bare(e.name).split()))
            near = near[:1] if len(bare(near[0].name).split()) < len(bare(near[1].name).split()) else []
        return near[0] if near else None

    def _look_for_box(self, name: str) -> Element | None:
        """On the hands thread. A box further down is brought into view first."""
        d = self.desktop
        if found := self._box_called(name, d.read_controls()):
            return found
        further = self._box_called(name, d.all_boxes())
        if further and d._scroll_to(further.name):
            time.sleep(0.25)
            return self._box_called(further.name, d.read_controls())
        return None

    async def _enter_box(self, box: Element) -> dict:
        d = self.desktop
        point = await self.hands(d._clickable_point, box)
        if not await self.hands(d.enter_field, box, *point):
            await self.hands(d.click, *point, "left", 1, True, box, True)
            await self.hands(time.sleep, 0.05)
        field = await self.hands(d.focused)
        if field.get("name") and bare(field["name"]) != bare(box.name) and plain(field["name"]) not in plain(box.name) and plain(box.name) not in plain(field["name"]):
            raise LookupError(f"the cursor is in “{field['name'][:60]}” instead")  # what is written there has to stay
        return field

    async def _fill_one(self, name: str, value: str) -> str:
        """Empty if it is right now, else what the matter is."""
        d, box = self.desktop, await self.hands(self._look_for_box, name)
        if not box:
            return "there is no box with this name"
        if box.kind in TICKS:
            want, now = box.kind == "RadioButton" or bool(YES.fullmatch(value)), await self.hands(d.ticked, box)
            if now is None or now != want:
                await self.hands(d.click, *await self.hands(d._clickable_point, box), "left", 1, True, box)
                await self.hands(time.sleep, 0.1)
                if now is not None and await self.hands(d.ticked, box) not in (want, None):
                    return "it didn't change"
            return ""
        if box.kind == "ComboBox":
            return await self._choose(box, value)
        field = await self._enter_box(box)
        if field.get("password"):
            return "it is a password. They have to type that themselves"
        if not field.get("text_field"):
            return "the cursor didn't go into it"
        return await self._put_in(value)

    async def _put_in(self, value: str) -> str:
        d = self.desktop
        await self.hands(d.press, "ctrl+a")
        await self.hands(self._write, value) if value else await self.hands(d.press, "delete")
        same = lambda text: re.sub(r"[\s()-]+", "", text).lower()  # some boxes put spaces into a phone number
        end = time.monotonic() + LATE_SECONDS
        while (after := (await self.hands(d.focused)).get("value")) is not None and same(value) not in same(after) and time.monotonic() < end:
            await self.hands(time.sleep, 0.05)  # a busy Chrome tells it a moment late
        return "" if after is None or same(value) in same(after) else f"it says {after[:80]!r} now"

    async def _choose(self, box: Element, value: str) -> str:
        """Lists that open: the letters choose in a plain one, in others they look for it."""
        d, field = self.desktop, await self._enter_box(box)
        if not field.get("box", field.get("text_field")):
            return "the cursor didn't go into it"
        if field.get("text_field"):
            await self.hands(d.press, "ctrl+a")
        fits = lambda text: bool(text) and (plain(text) == plain(value) or plain(value) in plain(text).split(" ") or plain(text).startswith(plain(value)))
        await self.hands(self._write, value)
        end = time.monotonic() + LIST_SECONDS
        while time.monotonic() < end:
            await self.hands(time.sleep, 0.15)
            now = (await self.hands(d.focused)).get("value")
            if fits(now) and not field.get("text_field"):
                return ""
            rows = [e for e in await self.hands(d.read_controls) if e.kind in ("ListItem", "DataItem", "MenuItem") and fits(e.name)]
            if rows:
                row = next((e for e in rows if plain(e.name) == plain(value)), rows[0])
                await self.hands(d.click, *await self.hands(d._clickable_point, row), "left", 1, True, row)
                return ""
        if fits(now):
            return ""
        return f"“{value}” couldn't be chosen" + (f", it says {now[:60]!r}" if now else "") + ". Open it with a click and choose what fits"

    async def do_fill_form(self, fields: list[dict]) -> dict:
        await self._awake()
        done, wrong, empty, front = [], [], await self.hands(self._still_empty), (await self.hands(self.desktop.window)).handle
        for one in fields:
            self.check()
            name, value = str(one["name"]), as_said(str(one["value"]), self.said)
            if (await self.hands(self.desktop.window)).handle != front:
                wrong.append("another window came to the front, so the rest is not filled in")
                break
            self.acted += 1
            try:
                trouble = await self._fill_one(name, value)
            except (LookupError, ValueError) as error:  # one box that doesn't work is no reason to leave out the others
                trouble = str(error)
            wrong.append(f"{name}: {trouble}") if trouble else done.append(name)
        if done:
            self.did(f"filled in {', '.join(done)}"[:300])
        left = await self.hands(self._still_empty)
        if left is not None and empty:  # those that are out of sight by now
            left = [name for name in dict.fromkeys(empty + left) if bare(name) not in {bare(n) for n in done}]
        seen = {bare(e.name) for e in self.desktop.elements.values()} | {bare(n) for n in done}
        below = [e.name.strip(" *:")[:60] for e in await self.hands(self.desktop.all_boxes) if e.name and bare(e.name) not in seen and not re.search(r"search", e.name, re.I)]
        result = (f"filled in and checked: {', '.join(done)}" if done else "nothing is filled in") + (f". NOT DONE: {'; '.join(wrong)}" if wrong else "") + (
            f". Still empty: {', '.join(left)}" if left else "" if left is None else ". No box that I saw is empty") + (
            f". The form also has, out of sight: {', '.join(dict.fromkeys(below[:20]))}. Fill in those that they told you something for, without looking first" if below else "") + ". It is not sent"
        return await self.seen(result)

    def _still_empty(self) -> list[str] | None:
        """None if the boxes don't tell what is in them."""
        d = self.desktop
        page = [e for e in d.read_controls() if e.kind in ("Edit", "ComboBox") and e.name and not re.search(r"address and search|search", e.name, re.I)]
        held = [(e.name.strip(" *:")[:60], d.value_of(e)) for e in page]
        return [name for name, value in held if value == ""][:12] if any(value is not None for _, value in held) else None

    async def do_go_to_box(self, to: str) -> dict:
        """Not for the AI: puts the cursor into the next box, the one before it or the one with this name."""
        d = self.desktop
        await self._awake()
        if to not in ("next", "previous"):
            if not (box := await self.hands(self._look_for_box, to)) or box.kind in TICKS:
                raise LookupError(f"I can’t find a box called {to}.")
            await self._enter_box(box)
            self._wrote = ""  # what was dictated before is in another box
            return {"result": box.name.strip(" *:")}
        front, began = await self.hands(d.window), await self.hands(d.focused)
        if began.get("whole_page") and front.process not in BROWSERS:
            raise LookupError("This isn’t a form, so there’s no next box.")
        field = began
        for _ in range(MOST_TABS):
            self.check()
            left, end = field, time.monotonic() + LATE_SECONDS / 2
            await self.hands(d.press, "tab" if to == "next" else "shift+tab")
            await self.hands(time.sleep, 0.06)
            while (field := await self.hands(d.focused)) == left and left and time.monotonic() < end:
                await self.hands(time.sleep, 0.03)
            if field.get("box", field.get("text_field")) and not field.get("whole_page") and not re.search(r"address and search", field.get("name", ""), re.I):
                self._wrote = ""
                return {"result": field.get("name", "").strip(" *:") or ("The next box" if to == "next" else "The box before")}
        raise LookupError(f"I can’t find a {to} box here.")

    async def do_clear_box(self) -> dict:
        d, field = self.desktop, await self.hands(self.desktop.focused)
        self._wrote = ""
        if not field.get("text_field") or field.get("whole_page"):
            raise LookupError("The cursor isn’t in a box.")
        old = field.get("value")
        await self.hands(d.press, "ctrl+a")
        await self.hands(d.press, "delete")
        self.did("emptied a box", self._simply("the text is back", d.press, "ctrl+z") if old else None)
        return {"result": "It’s empty."}

    async def small_box(self) -> str:
        """The name of the box that the cursor is in, if it is one of a form: a named one on a page, that isn't meant for whole messages."""
        field, front = await self.hands(self.desktop.focused), await self.hands(self.desktop.window)
        name = field.get("name") or ""
        known = front.process in BROWSERS and field.get("box", field.get("text_field")) and not field.get("whole_page") and name
        return name if known and not re.search(r"message|comment|repl(?:y|ies)|describe|description|note|body|post\b|chat|why|cover letter|tell us|details", name, re.I) else ""
