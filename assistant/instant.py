"""Short, plain commands such as "scroll down" or "next tab". They need no thinking, so they are done at once, without the AI.

Only a whole request that can mean just one thing counts. Everything else goes to the AI, and so does a command that
doesn't fit the window in front, that would need a tap on Allow, or that visibly did nothing.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Callable
from urllib.parse import quote_plus

from . import coders, copied, desks, dictation, lecture, lesson, limits, pc, reminders, room, shortcuts, watch
from .desktop import BROWSERS, TERMINALS, Desktop, browser_called, plain
from .heed import tidy
from .tools import Tools
from .words import by_sound

ALWAYS = re.compile(r"(?:(?:yes|yeah|ok|okay) )*(?:always(?: do (?:that|it|this|both))?|do (?:that|it|this|both) (?:always|every time|from now on))(?: (?:please|from now on))?|(?P<no>(?:no )*(?:not always|(?:don't|do not|never) (?:always )?do (?:that|it|both)(?: always| every time)))")
REMEMBERED_SECONDS = 45  # how long "again" means the last command
BRIEF = """Good morning. [That is a request for the morning brief. You have just told them: "{said}" Now find out the rest: \
today's appointments in their calendar, and which unread mail needs them. Go by your notes on which calendar and mail they use. \
If there is no note, use open_url with https://calendar.google.com/calendar/r/day, read it, and then with \
https://mail.google.com/mail/u/0/#search/is%3Aunread+newer_than%3A2d. Only look: open and change nothing there. If a page wants \
them to sign in, leave it and say so. Then tell them in at most five short sentences: first the appointments with their times, \
then the two or three mails that need them, who wrote and what about. Leave out offers, newsletters and automatic messages.{more}]"""
ASK_TOWN = " Last, ask which town they live in. When they tell you, call weather with that town and usual."


@dataclass(frozen=True)
class Command:
    tool: str
    args: dict
    fits: Callable[[Desktop], bool] = lambda _: True  # does it make sense in the window that is in front?
    shows: bool = False  # it changes the screen. If nothing changes, it was meant differently
    early: bool = False  # harmless whatever you say next, so it needn't wait until you have surely finished
    times: int = 1
    spoken: bool = False  # you hear the result
    then: str = ""  # what the AI goes on with


# ---- where a command makes sense -----------------------------------------------
def in_browser(d: Desktop) -> bool:
    return d.window().process in BROWSERS


def with_tabs(d: Desktop) -> bool:
    return d.window().process in BROWSERS | {"explorer.exe"}


def not_in_terminal(d: Desktop) -> bool:  # there, Ctrl+C stops a program
    return not d.in_terminal()


def in_document(d: Desktop) -> bool:  # a browser would save the web page
    return d.window().process not in BROWSERS | TERMINALS | {"explorer.exe", ""}


def not_writing(d: Desktop) -> bool:  # in a field of a web page the key would only move the cursor
    return not (d.window().process in BROWSERS and writing(d))


def writing(d: Desktop) -> bool:
    field = d.focused()
    if field.get("password") or d.in_terminal():
        return False
    return bool(field.get("text_field")) and not (field.get("whole_page") and d.window().process in BROWSERS)


# ---- what you can say ------------------------------------------------------------
NUMBERS = {w: i for i, group in enumerate(["1 one first", "2 two second", "3 three third", "4 four fourth", "5 five fifth", "6 six sixth",
                                           "7 seven seventh", "8 eight eighth"], 1) for w in group.split()}
SIZES = {"a bit": 2, "a little": 2, "a little bit": 2, "slightly": 2, "a bit more": 2, "a little more": 2, "more": 5, "further": 5,
         "again": 5, "a lot": 15, "a lot more": 15}
SOME = "|".join(sorted(SIZES, key=len, reverse=True))
SIZE = rf"(?: ({SOME}))?"
HELD = {"control": "ctrl", "ctrl": "ctrl", "shift": "shift", "alt": "alt", "windows": "cmd", "win": "cmd"}
KEYS = {"enter": "enter", "return": "enter", "escape": "esc", "esc": "esc", "tab": "tab", "space": "space", "spacebar": "space",
        "space bar": "space", "backspace": "backspace", "page up": "page_up", "page down": "page_down",
        **{f"{way}{more}": way for way in ("up", "down", "left", "right") for more in ("", " arrow")}, **{f"f{i}": f"f{i}" for i in range(1, 13)}}
WORDS_ON_BUTTONS = {"delete": "delete", "home": "home", "end": "end", "insert": "insert"}  # keys only if you say "key"
SITES = {"youtube": "youtube.com", "gmail": "mail.google.com", "google": "google.com", "google maps": "google.com/maps",
         "google drive": "drive.google.com", "google docs": "docs.google.com", "google calendar": "calendar.google.com",
         "github": "github.com", "netflix": "netflix.com", "facebook": "facebook.com", "instagram": "instagram.com",
         "linkedin": "linkedin.com", "reddit": "reddit.com", "chatgpt": "chatgpt.com"}
ADDRESS = re.compile(r"(?:[a-z0-9-]+\.)+(?:com|org|net|io|ai|dev|app|co|uk|in|edu|gov|tv|me|info)(?:/\S*)?")
SHORT_NAMES = {"drawing tool": "paint", "painting tool": "paint", "drawing app": "paint", "painting app": "paint", "vs code": "visual studio code", "explorer": "file explorer", "files": "file explorer"}
# With one of these, "type ..." may be about what is on the screen, or a first step of several.
NOT_LITERAL = re.compile(r"\b(in|into|on|at|and|then|my|your|his|her|the|an?|this|that|it|same|something|email|password|name|address|number)\b", re.I)


def keys(found: str) -> Command | None:
    named, words = found.endswith(" key"), re.sub(r"[+-]|\b(plus|and)\b", " ", found.removesuffix(" key")).split()
    held = [HELD[w] for w in words if w in HELD]
    last = " ".join(words[len(held):])
    if any(w in HELD for w in words[len(held):]):
        return None
    everything = KEYS | (WORDS_ON_BUTTONS if named or held else {})
    key = everything.get(last) or (last if len(last) == 1 and (named or held) else None)
    return press("+".join([*held, key]), shows=False) if key else None


def tab(word: str) -> Command | None:
    n = NUMBERS.get(re.sub(r"(?<=\d)(st|nd|rd|th)$", "", word))
    return press(f"ctrl+{n}", in_browser) if n else None


def press(combination: str, fits=lambda _: True, times: int = 1, shows: bool = True, early: bool = False) -> Command:
    return Command("press_keys", {"keys": combination}, fits, shows, early, times)


def scroll(way: str, size: str | None = None) -> Command:
    return Command("scroll", {"direction": way, "amount": SIZES[size or "more"]}, early=True)


def zoom(way: str, size: str | None = None) -> Command:
    return press("ctrl+=" if way == "in" else "ctrl+-", in_browser, {2: 1, 15: 4}.get(SIZES[size or "more"], 2), early=True)


def sound(action: str, early: bool = True, **more) -> Command:
    return Command("sound", {"action": action, **more}, early=early)


def louder(way: str, size: str | None = None) -> Command:
    return sound("louder" if way in ("up", "louder") else "quieter", volume={2: 5, 15: 25}.get(SIZES[size or "more"], 10))


def numbered(how: str | None, word: str) -> Command | None:
    n = int(word) if word.isdigit() else NUMBERS.get(word)
    more = {"double click": {"double": True}, "right click": {"button": "right"}}.get(how, {})
    return Command("click", {"number": n, **more}, shows=True) if n else None


def search(site: str, words: str, browser: str = "") -> Command | None:
    if words in ("it", "this", "that") or site == "google" and words in SITES.keys() | {"chrome"}:
        return None
    where = {"google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query="}[site]
    return Command("open_url", {"url": where + quote_plus(words)} | ({"browser": browser} if browser else {}))


def open_and_search(site: str, words: str) -> Command | None:
    if re.search(r"\b(?:then|and (?:then|open|click|play|show|tell|draw|find|download|save|send|write|put|copy|read|close))\b", words):  # that is more than one thing
        return None
    if browser_called(site) and (there := re.fullmatch(r"(?:(?:on |in )?youtube for )(.+)|(.+) on youtube", words)):
        return search("youtube", there[1] or there[2], site)
    if browser_called(site) and re.fullmatch(r"(?:on |in |for )?youtube.*", words):
        return None
    return search("youtube" if site == "youtube" else "google", words, site if browser_called(site) else "")


def snooze(minutes: str | None) -> Command | None:
    found = re.fullmatch(r"(\d+)|" + "|".join(reminders.AMOUNTS), minutes or "10")
    return Command("remind_again", {"minutes": int(reminders.AMOUNTS.get(found[0], found[0]))}, spoken=True) if found else None


def learn(name: str | None = None) -> Command:
    return Command("learn", {"name": name or ""}, spoken=True)


def minimize(name: str | None = None) -> Command:
    return Command("minimize_window", {"title": "" if name in (None, "it", "this", "that", "window", "screen", "page", "current") else name})


def film(what: str, on: bool) -> Command:
    return Command(what, {"on": on}, spoken=what == "subtitles")


def close(names: str, unsaved: str | None = None) -> Command | None:
    if set(names.split()) & {"it", "this", "that", "them", "all", "everything", "window", "windows", "tab", "tabs", "page", "pages", "file", "folder"}:
        return None
    return Command("close_apps", {"names": [n for n in re.split(r"(?:\s*,\s*|\s+(?:and|also)\s+)+(?:the )?", names.removeprefix("the ")) if n], **({"discard": True} if unsaved else {})}, spoken=True)


UNSAVED = (r"without saving(?: (?:it|that|anything|them|the file))?|(?:and |but )?(?:just )?(?:don't|do not) save(?: (?:it|that|anything|them|the file|the drawing|the picture))?|(?:and |but )?discard(?: (?:it|that|everything|the changes|changes))?")
THE_PAGE = r"(?: (?:the|this) page)?"
MUSIC = r"(?: (?:the |this |that )?(?:music|song|video|track|film|movie|podcast))?"
THE_VIDEO = r"(?:it|this|that|(?:the |this |that )?(?:video|movie|film|player|episode|clip|song))"
RULES: list[tuple[str, Callable[..., Command | None]]] = [
    (rf"scroll{THE_PAGE} (up|down|left|right){THE_PAGE}{SIZE}", scroll),
    (rf"scroll ({SOME}) (up|down|left|right)", lambda size, way: scroll(way, size)),
    (r"page (up|down)", lambda way: press(f"page_{way}", shows=False, early=True)),
    (r"(?:scroll|go|jump)(?: all the way)?(?: back)?(?: up| down)? to the (?:very )?(top|start|beginning|bottom|end)(?: of (?:the|this) page)?",
     lambda end: press("ctrl+end" if end in ("bottom", "end") else "ctrl+home", not_writing)),
    (r"scroll all the way (up|down)", lambda way: press("ctrl+home" if way == "up" else "ctrl+end", not_writing)),
    (r"(?:(?:go|switch|move) )?(?:to )?(?:the )?next tab", lambda: press("ctrl+tab", with_tabs, early=True)),
    (r"(?:(?:go|switch|move) )?(?:back )?(?:to )?(?:the )?previous tab", lambda: press("ctrl+shift+tab", with_tabs, early=True)),
    (r"(?:(?:go|switch) to |open )?(?:the )?(\w+) tab", tab),
    (r"(?:(?:go|switch) to )?tab (?:number )?(\w+)", tab),
    (r"(?:exit|leave|close|end|stop|quit|cancel|turn off|(?:get|come|go) out of|no)(?: from)?(?: the| this)? ?full ?-?screen(?: mode| view)?|(?:(?:turn|switch) )?(?:the )?full ?-?screen off|"
     rf"(?:make|put) {THE_VIDEO} (?:small|smaller|normal)(?: again)?", lambda: film("full_screen", False)),
    (rf"(?:(?:make|put|show|get|set|turn|switch|go|have|do)(?: back)?(?: {THE_VIDEO})?(?: back)?(?: in| into| to| on| as| the| a)* )?full ?-?screen(?: mode| view)?(?: on| again| back)?(?: for)?(?: {THE_VIDEO})?|"
     rf"(?:maximi[sz]e|enlarge) (?:the |this |that )(?:video|movie|film|player|clip)", lambda: film("full_screen", True)),
    (r"(?:turn |switch |put |show )?(?:me )?(?:on )?(?:the )?(?:subtitles?|captions?)(?: on)?(?: please)?", lambda: film("subtitles", True)),
    (r"(?:turn |switch |put )?(?:off |hide |remove |no )(?:the )?(?:subtitles?|captions?)|(?:turn |switch |put )?(?:the )?(?:subtitles?|captions?) off", lambda: film("subtitles", False)),
    (rf"(?:just )?(?:{UNSAVED})", lambda: Command("close_apps", {"names": [], "discard": True}, spoken=True)),
    (rf"(?:close|quit|exit|shut)(?: down)? (.+?)(?: apps?)?(?: ({UNSAVED}))?", close),
    (r"(?:just )?discard (?:the )?(.+)", lambda name: close(name, "discard")),
    (r"(?:(?:go|move|jump|skip) (?:on )?to )?(?:the )?next (?:text ?box|box|field)", lambda: Command("go_to_box", {"to": "next"}, spoken=True)),
    (r"(?:(?:go|move|jump) (?:back )?to )?(?:the )?previous (?:text ?box|box|field)", lambda: Command("go_to_box", {"to": "previous"}, spoken=True)),
    (r"(?:go|move|jump) to (?:the )?(.+?) (?:text ?box|box|field)", lambda name: Command("go_to_box", {"to": name}, spoken=True)),
    (r"(?:open )?(?:a )?new tab", lambda: press("ctrl+t", with_tabs)),
    (r"close (?:this |the |that |the current )?tab", lambda: press("ctrl+w", with_tabs)),
    (r"(?:reopen|restore|bring back|open) (?:the |that |my )?(?:last closed |closed |last )tab(?: again)?|reopen (?:the |that )?tab",
     lambda: press("ctrl+shift+t", in_browser)),
    (r"(?:go |take me )?back(?: (?:a|one) page| (?:to )?where i was(?: before)?| to (?:the )?(?:last page|previous page|page before))?", lambda: press("alt+left", with_tabs)),
    (r"go forward(?: (?:a|one) page)?", lambda: press("alt+right", with_tabs)),
    (r"(?:refresh|reload)(?: (?:the|this) page| it)?", lambda: press("f5", with_tabs, shows=False)),
    (rf"zoom (in|out){SIZE}", zoom),
    (r"(?:reset (?:the )?zoom|zoom (?:back )?to (?:100(?: ?%| percent)?|normal)|normal zoom)", lambda: press("ctrl+0", in_browser)),
    (r"undo", lambda: press("ctrl+z", not_in_terminal)),
    (r"(?:no )?(?:undo|reverse|revert) (?:that|this|it|(?:the|your) last (?:step|action|thing|change|one)|what you (?:just )?did)(?: again)?|(?:no )?(?:take|put|change|turn|switch) (?:that|it) back"
     r"(?: (?:again|the way it was|how it was|to how it was|as it was))?|take back (?:that|your last step|what you (?:just )?did)", lambda: Command("undo", {}, spoken=True)),
    (dictation.START, lambda: Command("dictation", {"on": True}, spoken=True)),
    (dictation.STOP, lambda: Command("dictation", {"on": False}, spoken=True)),
    (limits.ASKED, lambda: Command("claude_limit", {}, spoken=True)),
    (watch.ASKED, lambda: Command("tell_when_done", {"how": "download"}, spoken=True)),
    (lecture.BEGIN, lambda: Command("take_notes", {}, spoken=True)),
    (lecture.WORDS, lambda: Command("take_notes", {"every_word": True}, spoken=True)),
    (lecture.SO_FAR, lambda: Command("take_notes", {"so_far": True}, spoken=True)),
    (lecture.END, lambda: Command("stop_notes", {}, spoken=True)),
    (lecture.MAKE, lambda: Command("make_notes", {}, spoken=True)),
    (coders.ASKED, lambda: Command("tell_when_claude_done", {}, spoken=True)),
    (r"what are you (?:watching|waiting for|keeping an eye on)", lambda: Command("watches", {}, spoken=True)),
    (lesson.WATCH_ME, lambda: Command("watch_me", {}, spoken=True)),
    (lesson.LEARN, learn),
    (r"redo", lambda: press("ctrl+y", not_in_terminal)),
    (r"select (?:all|everything)", lambda: press("ctrl+a", not_in_terminal)),
    (r"copy(?: this)?", lambda: press("ctrl+c", not_in_terminal, shows=False)),
    (r"paste(?: it| that)?(?: here)?", lambda: press("ctrl+v", writing)),
    (r"save(?: it| this| (?:the|this) (?:file|document))?", lambda: press("ctrl+s", in_document, shows=False)),
    (r"(?:show (?:me )?(?:the |my )?desktop|minimi[sz]e (?:everything|all(?: the)?(?: windows)?))", lambda: press("cmd+m", shows=False)),
    (r"minimi[sz]e(?: (?:the |this |that |my )?(.+?)(?: (?:window|screen|app))?(?: (?:also|too|as well))?)?", minimize),
    (r"(?:print|print out)(?: (?:this|it|that|the (?:page|document|file|letter|sheet)|this (?:page|document|file|letter|sheet)))?(?: out| for me)*|i (?:need|want) (?:this|it) (?:on paper|printed(?: out)?)|(?:put|get) (?:this|it) on paper", lambda: press("ctrl+p", lambda d: in_browser(d) or in_document(d))),
    (r"maximi[sz]e(?: (?:(?:this|the|it|that)(?: (?:window|app|screen))?|window))?|make (?:this|the) window (?:bigger|larger|full(?: size)?)", lambda: Command("arrange_windows", {"windows": [{"app": "this", "place": "full"}]})),
    (r"maximi[sz]e (?:the |my )?(.+?)(?: (?:window|app))?", lambda name: Command("arrange_windows", {"windows": [{"app": name, "place": "full"}]})),
    (r"(?:press|hit) (?:the )?(.+)", keys),
    (r"(?:show|give) (?:me )?(?:the |all )?(?:numbers|labels)(?: again)?|number (?:the |all )?(?:buttons|controls|everything)", lambda: Command("show_numbers", {})),
    (r"(?:hide|remove) (?:the )?(?:numbers|labels)", lambda: Command("hide_numbers", {})),
    (r"(?:(click|press|tap|choose|select|double click|right click)(?: on)? )?(?:number )?(\w+)", numbered),
    (r"(?:click|press|tap|hit|choose|select)(?: on)? (?:the )?(.+?)(?: button| link| tab| icon| checkbox| menu)?", lambda name: Command("click", {"name": name}, shows=True)),
    (rf"(?:turn )?(?:the )?(?:volume|sound)(?: it)? (up|down){SIZE}", louder),
    (rf"turn (up|down) (?:the )?(?:volume|sound){SIZE}", louder),
    (rf"(louder|quieter){SIZE}", louder),
    (r"(?:(?:set|turn|put) )?(?:the )?volume (?:to |at )?(\d{1,3}) ?(?:%|percent)?",
     lambda level: sound("set", early=False, volume=int(level)) if int(level) <= 100 else None),
    (r"(?:(?:set|turn|put) )?(?:the )?(?:volume|sound) (?:to |at |up to |down to |all the way )?(?:the )?(full|max|maximum|half|minimum|lowest|highest)|turn (?:the )?(?:volume|sound) all the way (up|down)",
     lambda how, way: sound("set", early=False, volume={"half": 50, "minimum": 5, "lowest": 5, "down": 5}.get(how or way, 100))),
    (rf"turn (?:it|this|that|the music|the video) (up|down){SIZE}", louder),
    (r"(mute|unmute)(?: (?:it|the sound|the laptop))?", lambda what: sound(what)),
    (rf"pause{MUSIC}(?: it)?", lambda: sound("pause")),
    (rf"(?:play|resume|unpause|continue|resume playing){MUSIC}", lambda: sound("play", early=False)),
    (r"(?:play )?(?:the )?(next|previous) (?:song|track)", lambda which: sound(which)),
    (r"skip (?:this |the )?(?:song|track)", lambda: sound("next")),
    (r"(?:google|search google for|search (?:the )?(?:web|internet) for) (.+)", lambda words: search("google", words)),
    (r"(?:open|go to|start|launch) (?:the |up )?(google|youtube|chrome|google chrome|brave|edge|microsoft edge|firefox)(?: app| browser)? and (?:then )?(?:search|look)(?: for)? (.+)", open_and_search),
    (r"what(?:'s| is) the (?:time|date|day)(?: today)?|what (?:time|day|date) is it(?: today)?", lambda: Command("tell_time", {}, spoken=True)),
    (r"search (?:for )?(.+) on (google|youtube)", lambda words, site: search(site, words)),
    (r"search youtube for (.+)", lambda words: search("youtube", words)),
    (r"good morning|(?:(?:give me|read(?: me)?|start|do) )?(?:the |my )?(?:morning|daily) (?:brief|briefing)", lambda: Command("brief", {}, spoken=True, then=BRIEF)),
    (r"(?:no )?(?:(?:that|it)(?: was| is| ?'?s)|you (?:got|did) (?:that|it)) (?:completely |totally |all )?(?:wrong|not right|not correct|incorrect|a mistake|"
     r"not what i (?:said|meant|wanted|asked(?: for| you to do)?))|wrong|you misheard(?: me)?|you made a mistake", lambda: Command("note_mistake", {}, spoken=True)),
    (r"(?:no )?(?:(?:that|it)(?: was|'s| is) ?(?:not|n't)|not) me(?: talking| speaking)?|(?:no )?(?:that|it) was (?:just )?(?:(?:someone|somebody) else|the (?:tv|television|telly|radio|video|film|movie)|"
     r"my (?:little |big |younger |older )?(?:brother|sister|mum|mom|mother|dad|father|son|daughter|wife|husband|partner|girlfriend|boyfriend|friend|flatmate|roommate|housemate|cousin|uncle|aunt))(?: talking| speaking)?",
     lambda: Command("not_me", {}, spoken=True)),
    (r"(?:what are|what's|show(?: me)?|read(?: me)?|list|tell me) (?:all )?(?:my |the )?reminders|(?:do i have|are there) any reminders",
     lambda: Command("reminders", {}, spoken=True)),
    (r"snooze(?: (?:it|that|the reminder))?(?: (?:for )?(.+?) minutes?)?", snooze),
    (r"remind me again(?: in (.+?) minutes?)?", snooze),
    (r"(open|launch|start|go to|switch to) (?:up )?(?:the )?(.+?)(?: app| website)?", lambda verb, name: Command("open", {"verb": verb, "name": name})),
]
RULES = [(re.compile(pattern), make) for pattern, make in RULES]
_BEGIN = r"start|run|do|open|play|use|activate|go into|go to|go with|switch to|turn on|put on|switch on|begin|launch|set up|get|have|i want|i need|i'd like|time for|it's|it is|it's time for|ready for"
LEADS = re.compile(rf"(?:let's|let us|okay|now|and|so|i want to|time to|{_BEGIN}|the|my|our|a) ")
TAILS = re.compile(r" (?:on|now|thing|routine|again|mode|please|for me|time|once more|today)$")
AGAIN = re.compile(r"(?:do (?:it|that) )?(?:again|once more|one more time)|(?:a (?:little )?(?:bit )?)?more|keep going")
FILLERS = re.compile(r"^(?:(?:no|nope|yeah|yes|yep|oh|ah|um+|uh+|so|well|actually|alright|all right|then|hello|hi|bro|buddy|i (?:said|mean|meant)|i want you to|i want to|you (?:have|need) to|let's|go ahead and|try to)\s+)+"
                     r"|(?:\s+(?:also|too|as well|right|right now|at once|quickly|then|bro|buddy|okay|ok|yeah))+$")
TYPE = re.compile(r"(?:please |now |and )?type (?:in |out )?(.+?)( (?:and|then|and then) (?:press|hit) enter)?[.]?", re.I)


def understand(text: str) -> Command | None:
    """What to do, if it takes no thinking."""
    said = tidy(text.replace("’", "'"))
    if (found := TYPE.fullmatch(text.strip())) and not re.fullmatch(dictation.START, said) and len(found[1].split()) <= 8 and not NOT_LITERAL.search(found[1]) and not re.fullmatch(f"{lecture.WORDS}|{lecture.SO_FAR}", said):
        return Command("type_text", {"text": found[1], **({"press_enter": True} if found[2] else {})}, writing)
    if which := copied.asked(said):
        return Command("paste_copied", which, writing)
    if which := pc.wanted(said):
        return Command("pc", which, spoken=which["what"] != "page")
    if which := desks.wanted(said):
        return Command("desktops", which)
    if re.fullmatch(desks.SWAP, said):
        return Command("arrange_windows", {"swap": True})
    if places := desks.sides(said):
        return Command("arrange_windows", {"windows": places})
    if reminders.LIST.fullmatch(text.replace("’", "'")):
        return Command("reminders", {}, spoken=True)
    if reminders.CANCEL.fullmatch(text.replace("’", "'")):
        return Command("cancel_reminder", {"said": text}, spoken=True)
    if reminder := reminders.understood(text):
        return Command("remind", reminder, spoken=True)
    if there := shortcuts.fresh(said):
        return Command("open_url", {"url": there})
    for pattern, make in RULES:
        if found := pattern.fullmatch(said):
            if command := make(*found.groups()):
                return command
    if there := shortcuts.address(said):
        return Command("open_url", {"url": there})
    if (found := shortcuts.PLAIN.fullmatch(said)) and not shortcuts.MORE.search(said) and found["words"] not in shortcuts.VAGUE:
        return Command("search_here", {"words": re.sub(r"^(?:some|an?|for) (?=.)|(?<=.) instead$", "", found["words"])}, in_browser)
    if shortcuts.STOP.fullmatch(said):
        return Command("research", {"stop": True}, spoken=True)
    return None


def without_fillers(text: str) -> str:
    """ "No no can you scroll down also" is "scroll down". Nothing if there is nothing to leave out."""
    said = tidy(text.replace("’", "'"))
    bare = re.sub(r"\b((?:can|could|would) you|open|close|scroll|click|go|no|the)(?: \1\b)+", r"\1", said)
    while (less := tidy(FILLERS.sub("", bare))) != bare:
        bare = less
    return "" if bare == said or "type" in bare.split() else bare


def may_begin(text: str) -> bool:
    """Could this still become a plain command, once you have finished it?"""
    first = tidy(text).split()
    return not first or len(first) < 5 and first[0] in (
        "scroll", "page", "go", "jump", "next", "previous", "switch", "move", "tab", "new", "close", "reopen", "back", "refresh", "reload",
        "zoom", "reset", "undo", "redo", "select", "copy", "paste", "save", "minimize", "minimise", "press", "hit", "turn", "volume",
        "louder", "quieter", "mute", "unmute", "pause", "play", "resume", "skip", "again", "more", "type", "put", "split", "swap", "create", "remind", "snooze", "good", "take", "dictate", "watch", "full", "fullscreen", "exit", "leave", "subtitles", "captions")


class Instant:
    def __init__(self, tools: Tools, name: str):
        self.tools = tools
        self.name = re.compile(rf"\s*(?:(?:hey|ok|okay)\s+)?{re.escape(name)}\b[\s,]*", re.I)
        self.name_last = re.compile(rf"[\s,]+{re.escape(name)}[\s.!?]*$", re.I)
        self.done: list[str] = []  # what the AI hasn't been told about yet
        self._last: tuple[Command | None, float] = (None, 0.0)

    def command(self, text: str) -> Command | None:
        (last, when), text = self._last, self.name.sub("", text, count=1) if self.name.match(text) else text
        text = self.name_last.sub("", text) or text
        if last and AGAIN.fullmatch(tidy(text)):
            return last if time.monotonic() - when < REMEMBERED_SECONDS else None
        if self.tools.ways.chains.offered and (answer := ALWAYS.fullmatch(tidy(text))):
            return Command("settle_offer", {"on": not answer["no"]}, spoken=True)
        memory = self.tools.memory
        if self.tools.config["learn"] and (way := self.tools.ways.known(text)):
            return Command("follow_way", way)
        if memory.corrected(text):  # the plain way was wrong the last time. The AI knows what you meant
            return None
        if (said := tidy(text.replace("’", "'"))) and (known := memory.named(said) or self._routine(said)):
            return Command("run_routine", known)
        plainly, shorter = understand(text), understand(bare) if (bare := without_fillers(text)) else None
        return shorter if shorter and (not plainly or plainly.tool == shorter.tool in ("open", "close_apps")) else plainly

    def _routine(self, said: str) -> dict | None:
        """The routine that is meant by "let's do my work time thing" or "home work", for "Homework". Not what only mentions it: "is it work time yet"."""
        bare = lambda name: re.sub(r"\b(?:the|my|our|a)\b|\W", "", name.lower())
        begins, heard = [said], {bare(said)}
        while found := LEADS.match(begins[-1]):
            begins.append(begins[-1][found.end():])
        for name in begins:
            heard.add(bare(name))
            while name != (name := TAILS.sub("", name)):
                heard.add(bare(name))
        # "Study" alone could be anything, but "start study" is the study mode
        modes = {bare(b) + "mode" for b in begins[1:]} if re.match(r"(?:(?:let's|okay|now) )?(?:start|begin|activate|go into|turn on|switch on|put on|time for|it's time for)\b", said) else set()
        fits = [r for r in self.tools.memory.ready() if bare(r["name"]) in heard | modes]
        return fits[0] if len(fits) == 1 else None

    def forget(self) -> None:
        """The AI knows about it and has done something since, so "again" is about that."""
        self.done, self._last = [], (None, 0.0)

    async def do(self, command: Command, said: str) -> tuple[bool, str]:
        """Whether it is done. If so, what you should hear about it, and otherwise what the AI should know when it takes over."""
        note = ""
        tool, args = command.tool, command.args
        if tool == "open":
            if not (found := await self._what_to_open(**args)):
                return False, ""
            tool, args = found
        elif tool == "arrange_windows" and args.get("swap") and not self.tools.arranged_lately():  # then "switch it" is about something else
            return False, ""
        elif tool == "minimize_window" and args["title"]:
            if not (title := await self._what_is_called(args["title"])):
                return False, ""
            args = {"title": title}
        elif tool == "close_apps" and not (args := await self._what_to_close(**args)):
            return False, ""
        elif tool == "search_here":  # "search for jazz" on YouTube is meant there, and in Word or a folder it is no search on the web
            if (front := await self.tools.hands(self.tools.desktop.window)).process not in BROWSERS:
                return False, ""
            tool, args = "open_url", {"url": shortcuts.search_from(front.title, args["words"])}
        elif tool == "research" and not any(s["state"] in ("waits", "runs") for s in self.tools._studies()):
            return False, ""
        elif tool == "learn":
            if len(self.tools.last_done()) > 1:  # it has just done something itself: the AI knows best which steps those were
                return False, ""
            tool, args = "watch_me", args
        elif tool == "cancel_reminder":
            if (number := reminders.which(args["said"], self.tools.memory.reminders())) is None:
                return False, ""
            tool, args = "reminders", {"cancel": number}
        elif tool == "click" and not (args := await self._what_to_click(**args)):
            return False, ""
        elif tool == "run_routine":  # like any request of yours, it may ask for a tap on Allow
            result = await self.tools.run(tool, {"id": args["id"]})
            how = result.get("result") or result["error"]
            if "error" in result or "STOPPED" in how or "LEFT OUT" in how:
                return False, f"\n[You have begun the routine “{args['name']}” already: {how}. Don't run it again, but do what is missing from it. If something in it doesn't exist here, say so]"
            self.done.append(said)
            self._last = (command, time.monotonic())
            return True, f"{args['name'].capitalize()} is on." if args["name"].lower().endswith("mode") else "Done."
        elif tool == "follow_way":
            result = await self.tools.run(tool, args)
            if "error" in result:  # nothing was done
                return False, ""
            if "missing" in result:
                return False, f"\n[I have asked for this before, so these steps were done at once, as they worked then: {result['result']}. Go on from what you see now and do what is missing. Don't begin again]"
            self.done.append(said)
            self._last = (command, time.monotonic())
            return True, result["result"]
        for _ in range(command.times):
            result = await self.tools.run(tool, args, quick=command.fits)
            if "error" in result:
                print("at once:", result["error"])
                return False, f"\n[{result['error']}]" if tool in ("undo", "tell_when_done", "dictation") else ""
            nothing = command.shows and "nothing on the screen changed" in result["result"]
            if nothing and tool == "click":  # it did hit what you named. A second click could do it twice, so that is up to you
                note = f"I clicked {args['what']}, but I can’t see that anything changed."
            elif nothing or "field now says" in result["result"]:
                return False, f"\n[Done already, without you: {result['result']}. Do it again only if you can see that it is needed]"
        if command.then:
            return True, result["result"]
        if tool == "arrange_windows" and ". But " in result["result"] or tool == "desktops" and args["action"] in ("show", "close"):
            note = result["result"]
        if tool == "close_apps":
            how = result["result"]
            if not re.fullmatch(r"(?:(?:^|\. )[^.]+ (?:is closed|is still open: it asks whether to save\. That is up to them))+", how):
                return False, f"\n[Done already, without you: {how}]"
            asks = re.findall(r"(?:^|\. )([^.]+) is still open", how)
            closed = re.findall(r"(?:^|\. )([^.]+) is closed", how)
            result["result"] = f"{' and '.join(closed)} {'is' if len(closed) == 1 else 'are'} closed. " * bool(closed) + f"{' and '.join(asks)} asks whether to save. Save it or not?" * bool(asks)
            result["result"] = result["result"].strip()
        more = {"note_mistake": "it is on the fix list now, and what I say next is what I meant", "undo": f"you answered: {result['result']}", "not_me": "the request before wasn't mine, but somebody else's"}.get(tool)
        self.done.append(said + f" ({more})" * bool(more))
        self._last = (command, time.monotonic())
        return True, result["result"] if command.spoken else note

    async def _what_to_click(self, name: str = "", number: int = 0, **how) -> dict | None:
        """The control with this number on the screen, or the only one with exactly this name."""
        if number and not name:
            chosen = self.tools.numbered[number - 1:number]
        else:
            await self.tools.hands(self.tools.desktop.step_aside)
            listed = [e for e in await self.tools.hands(self.tools.desktop.read_controls) if plain(e.name) == plain(name)]
            chosen = [e for e in listed if e.kind not in ("Heading", "Words")] or listed
            if len({e.box for e in chosen}) != 1:
                return None
        return {"element": chosen[0].id, "what": chosen[0].name or f"number {number}", **how} if chosen else None

    async def _what_to_close(self, names: list[str], discard: bool = False) -> dict | None:
        """Only apps that are open under exactly these names. For a page or anything else, the AI has to look."""
        if not names:
            return {"names": list(self.tools._asked_to_save), "discard": True} if self.tools._asked_to_save else None
        try:
            apps = await asyncio.to_thread(room.running, self.tools.desktop)
        except (AttributeError, OSError):  # not on Windows
            return None

        def those(name: str) -> list:
            """ "Paint edge" are two: you can't hear a comma."""
            if app := room.called(name, apps, strictly=True) or room.called(SHORT_NAMES.get(name, name), apps, strictly=True):
                return [app]
            if (near := by_sound(name, [a.name for a in apps if a.windows], nearly=True)) and (app := room.called(near, apps, strictly=True)):  # "close the brain"
                return [app]
            words = name.split()
            return next((one + rest for i in range(len(words) - 1, 0, -1) if (one := those(" ".join(words[:i]))) and (rest := those(" ".join(words[i:])))), [])
        found = [those(n) for n in names]
        return {"names": list(dict.fromkeys(a.name for some in found for a in some)), **({"discard": True} if discard else {})} if all(found) else None

    async def _what_is_called(self, name: str) -> str | None:
        """The title of an open window with this name, which is mostly the end of it."""
        want = f" {plain(SHORT_NAMES.get(name, name))} "
        titles = [t for _, t in await self.tools.hands(self.tools.desktop.windows) if want in f" {plain(t)} "]
        if not titles:
            open_now = {t: re.split(r" [-–—] ", t)[-1] for _, t in await self.tools.hands(self.tools.desktop.windows)}
            near = by_sound(name, open_now.values(), nearly=True)
            titles = [t for t, app in open_now.items() if app == near]
        return next((t for t in titles if f" {plain(t)} ".endswith(want)), titles[0] if titles else None)

    async def _what_to_open(self, verb: str, name: str, again: bool = False) -> tuple[str, dict] | None:
        d, name = self.tools.desktop, SHORT_NAMES.get(name, name)
        if verb != "go to" and name != "settings":  # most apps have settings of their own
            apps, want = [app for app, _ in await asyncio.to_thread(d.apps)], plain(name)
            fitting = [a for a in apps if plain(a) == want][:1] or [a for a in apps if plain(a).endswith(f" {want}")]
            if len(fitting) == 1:
                title = next((t for _, t in await self.tools.hands(d.windows) if t != d.own_title and plain(t).endswith(plain(fitting[0]))), None)
                if title:
                    return "switch_window", {"title": title}
                return ("open_app", {"name": fitting[0]}) if verb != "switch to" else None
        if verb != "switch to" and (name in SITES or ADDRESS.fullmatch(name)):
            return "open_url", {"url": "https://" + SITES.get(name, name)}
        if verb != "go to" and name != "settings" and not again:  # "open the cloud"
            open_now = [re.split(r" [-–—] ", t)[-1] for _, t in await self.tools.hands(d.windows) if t != d.own_title]
            if near := by_sound(name, apps) or by_sound(name, open_now, nearly=True):
                return await self._what_to_open(verb, near.lower(), again=True)
        return None


def same(one: str, other: str) -> bool:
    """The browser may still correct a letter after you have finished."""
    return SequenceMatcher(None, tidy(one), tidy(other)).ratio() > 0.8
