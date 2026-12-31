"""Short, plain commands such as "scroll down" or "next tab". They need no thinking, so they are done at once, without the AI.

Only a whole request that can mean just one thing counts. Everything else goes to the AI, and so does a command that
doesn't fit the window in front, that would need a tap on Allow, or that visibly did nothing.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from typing import Callable
from urllib.parse import quote_plus

from . import coders, copied, desks, dictation, lecture, lesson, limits, pc, pick, projects, reminders, room, shortcuts, watch
from .desktop import BROWSERS, TERMINALS, Desktop, browser_called, plain
from .heed import tidy
from .coderchat import EDITOR
from .tools import Tools
from .words import by_sound, unstutter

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
    parts: tuple[tuple[Command, str], ...] = ()  # "open Notepad and type hello" are two, one after the other


# ---- where a command makes sense -----------------------------------------------
def in_browser(d: Desktop) -> bool:
    return d.window().process in BROWSERS


def with_tabs(d: Desktop) -> bool:
    return d.window().process in BROWSERS | {"explorer.exe"}


def not_in_terminal(d: Desktop) -> bool:  # there, Ctrl+C stops a program
    return not d.in_terminal()


def on_youtube(d: Desktop) -> bool:  # and not while you write something there: then its keys are letters
    return in_browser(d) and bool(re.search(shortcuts.HERE["youtube"], d.window().title)) and not writing(d)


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
SITES = {"youtube": "youtube.com", "gmail": "mail.google.com", "google": "google.com", "google maps": "google.com/maps", "map": "google.com/maps", "maps": "google.com/maps",
         "google drive": "drive.google.com", "google docs": "docs.google.com", "google calendar": "calendar.google.com",
         "github": "github.com", "netflix": "netflix.com", "facebook": "facebook.com", "instagram": "instagram.com",
         "linkedin": "linkedin.com", "linkedin messages": "www.linkedin.com/messaging/", "linkedin messaging": "www.linkedin.com/messaging/", "linkedin notifications": "www.linkedin.com/notifications/",
         "linkedin jobs": "www.linkedin.com/jobs/", "linkedin network": "www.linkedin.com/mynetwork/", "linkedin profile": "www.linkedin.com/in/me/", "indeed": "indeed.com", "youtube history": "www.youtube.com/feed/history",
         "youtube subscriptions": "www.youtube.com/feed/subscriptions", "watch later": "www.youtube.com/playlist?list=WL", "reddit": "reddit.com", "chatgpt": "chatgpt.com"}
ADDRESS = re.compile(r"(?:[a-z0-9-]+\.)+(?:com|org|net|io|ai|dev|app|co|uk|in|edu|gov|tv|me|info)(?:/\S*)?")
# These are things on the screen or a website, and many programs have one of them in their name: "the file" is no "Edit CPU-Z Config File", "the map" no "Character Map".
THINGS = set("file files folder map maps contact contacts picture image photo video film song page link message messages chat mail email document table tool player editor viewer manager control panel "
             "help guide manual website update prompt terminal task project report note game menu list window screen app program one".split())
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
    return sound("louder" if way in ("up", "louder", "increase", "raise") else "quieter", volume={2: 5, 15: 25}.get(SIZES[size or "more"], 10))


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
    return Command("learn", {"name": name or ""}, lambda d: name or not re.search(r"\b(?:LinkedIn|Indeed|Glassdoor|Reed|Totaljobs|[Jj]obs?|[Cc]areers?)\b", d.window().title), spoken=True)  # there, "save this job" is a button of the page


def minimize(name: str | None = None) -> Command:
    return Command("minimize_window", {"title": "" if name in (None, "it", "this", "that", "window", "screen", "page", "current") else name})


def loud(way: str | None, to: str | None, number: str) -> Command | None:
    """ "Reduce the volume to 20%", "lower the volume by 10" and "reduce the volume 50"."""
    n, less = int(number), way in ("decrease", "reduce", "lower", "turn down")
    if n > 100:
        return None
    if to == "by" or not to and n <= 20 and way in ("decrease", "reduce", "lower", "turn down", "increase", "raise", "turn up"):
        return sound("quieter" if less else "louder", early=False, volume=n)
    return sound("set", early=False, volume=n)


def seconds(way: str, number: str | None) -> Command | None:
    n = int(NUMBERS.get(number, number)) if number and (number.isdigit() or number in NUMBERS) else 10
    back = way in ("back", "rewind", "go back", "skip back")
    return press(("j" if back else "l") if n % 10 == 0 else "left" if back else "right", on_youtube, n // 10 if n % 10 == 0 else n // 5) if n % 5 == 0 and 0 < n <= 120 else None


def fill(name: str) -> Command | None:
    """ "Full screen the Brave" is about the window."""
    return Command("arrange_windows", {"windows": [{"app": name, "place": "full"}]}) if not set(name.split()) & ({"youtube", "netflix", "page", "screen", "video", "movie", "film", "player", "mode", "and", "of", "in", "on"} | pick.POINTS) else None


def titled(name: str) -> Command | None:
    """ "Play the relaxing music": one of the videos that are listed there."""
    return Command("click", {"name": name, "video": True}, shows=True) if not re.search(r"\b(?:on|in|from|by|and|with|for|game|chess|dino\w*|2048|snake|pairs)\b", name) and not set(name.split()) <= pick.POINTS | {"some", "music", "songs"} else None


def film(what: str, on: bool) -> Command:
    return Command(what, {"on": on}, spoken=what == "subtitles")


def close(names: str, unsaved: str | None = None) -> Command | None:
    if set(names.replace("file explorer", "explorer").split()) & {"it", "this", "that", "them", "all", "everything", "window", "windows", "tab", "tabs", "page", "pages", "file", "folder"}:
        return None
    return Command("close_apps", {"names": [n for n in re.split(r"(?:\s*,\s*|\s+(?:and|also)\s+)+(?:the )?", names.removeprefix("the ")) if n], **({"discard": True} if unsaved else {})}, spoken=True)


UNSAVED = (r"without saving(?: (?:it|that|anything|them|the file))?|(?:and |but )?(?:just )?(?:don't|do not) save(?: (?:it|that|anything|them|the file|the drawing|the picture))?|(?:and |but )?discard(?: (?:it|that|everything|the changes|changes))?")
THE_PAGE = r"(?: (?:the|this) page)?"
MUSIC = r"(?: (?:the |this |that )?(?:music|song|video|track|film|movie|podcast))?"
SYSTEM = r"(?:(?:system|laptop|computer|pc|windows|speaker) )?"
LOUD = rf"(?:the )?{SYSTEM}(?:volume|sound)(?: level)?(?: of (?:the )?(?:system|laptop|computer|pc|video))?"
AMOUNT = r"(\d{1,3}) ?(?:%|percent|percentage)?(?: (?:is|only))?"
SECONDS = r"(\d+|five|ten) ?(?:seconds?|secs?|s)"
THE_VIDEO = r"(?:it|this|that|(?:the |this |that )?(?:youtube )?(?:video|movie|film|player|episode|clip|song))"
PART = r"(middle|centre|center|left|right)"
PARTS = {"left": 0.17, "right": 0.83}
IN_CODE = r"(?: (?:in|on|inside|at) (?:the )?(?:vs ?code|visual studio(?: code)?|editor))"
CODER = r"(claude(?: code)?|codex)"


def in_editor(d: Desktop) -> bool:
    return d.window().process in EDITOR


def tell(whom: str, where: str | None, what: str, least: int = 2) -> Command | None:
    """A prompt for the helper in VS Code. "Ask Claude to ..." alone can also mean the Claude app, so then VS Code has to be in front."""
    if len(what.split()) < least or re.search(r"\b(?:tell|let|notify) me\b|\band (?:then )?(?:open|close|go|switch|remind|message)\b", what):
        return None
    return Command("tell_coder", {"text": what, "whom": whom.split()[0]}, (lambda d: True) if where or whom == "codex" else in_editor)


def says(whom: str) -> Command:
    return Command("coder_says", {"whom": whom.split()[0]}, lambda d: d.window().process != "claude.exe", spoken=True)


RULES: list[tuple[str, Callable[..., Command | None]]] = [
    (rf"scroll{THE_PAGE} (up|down|left|right){THE_PAGE}{SIZE}", scroll),
    (rf"(?:go |move )?(up|down) ({SOME})|go (up|down)", lambda way, size, only: scroll(way or only, size)),
    (r"scroll(?: (up|down))? (?:slowly|gently|slow)|(?:slowly|gently) scroll(?: (up|down))?", lambda a, b: scroll(a or b or "down", "a bit")),
    (rf"scroll (up|down)(?: (?:in|on|at))?(?: the)? {PART}(?: (?:part|side|half|bit|section|one))", lambda way, part: Command("scroll", {"direction": way, "amount": 5, "part": part})),
    (rf"scroll (?:in |on )?(?:the )?{PART}(?: (?:part|side|half|bit|section|one)) (up|down)", lambda part, way: Command("scroll", {"direction": way, "amount": 5, "part": part})),
    (rf"scroll ({SOME}) (up|down|left|right)", lambda size, way: scroll(way, size)),
    (r"scroll (?:to )?(?:the )?(left|right)(?: side)?", scroll),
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
    (r"(?:exit|leave|(?:get|come|go) out of) (?:the |this |that )?(?:video|movie|film|player)", lambda: Command("leave_video", {})),
    (rf"(?:close|quit|exit|shut)(?: down)? (.+?)(?: apps?)?(?: ({UNSAVED}))?", close),
    (r"(?:just )?discard (?:the )?(.+)", lambda name: close(name, "discard")),
    (r"(?:(?:go|move|jump|skip) (?:on )?to )?(?:the )?next (?:text ?box|box|field)", lambda: Command("go_to_box", {"to": "next"}, spoken=True)),
    (r"(?:(?:go|move|jump) (?:back )?to )?(?:the )?previous (?:text ?box|box|field)", lambda: Command("go_to_box", {"to": "previous"}, spoken=True)),
    (r"(?:go|move|jump) to (?:the )?(.+?) (?:text ?box|box|field)", lambda name: Command("go_to_box", {"to": name}, spoken=True)),
    (r"(?:(?:open|create|make|add|start|give me|get) )?(?:me )?(?:up )?(?:an?other |an? |one more |the )?new tab|(?:open|create|add) (?:another|one more) tab", lambda: press("ctrl+t", with_tabs)),
    (r"(?:open|create|start) (?:a |another )?new (?:browser )?window", lambda: press("ctrl+n", in_browser)),
    (r"close (?:this |the |that |the current )?tab", lambda: press("ctrl+w", with_tabs)),
    (r"close (?:this |that |the |the current )(?:web ?page|page|web ?site|site|video)", lambda: press("ctrl+w", in_browser)),
    (r"close (?:the |my )?(.+?) (?:tab|page|web ?site)", lambda name: Command("close_tab", {"name": name})),
    (r"(?:(?:play|go to|skip to|start) )?(?:the )?next (?:video|clip|episode|one)|skip (?:this |the )?video", lambda: press("shift+n", on_youtube)),
    (rf"(?:restart|replay) {THE_VIDEO}|(?:play|start|restart|begin)(?: {THE_VIDEO})?(?: again)? from the (?:very )?(?:start|beginning)|go (?:back )?to the (?:start|beginning) of {THE_VIDEO}", lambda: press("0", on_youtube)),
    (r"skip (?:the |this |that )?(?:ads?|advert|advertisement)s?|(?:click|press|hit) (?:on )?(?:the )?skip(?: (?:ads?|button))*", lambda: Command("click", {"name": "skip"}, shows=True)),
    (rf"(?:(skip|forward|fast forward|go forward|skip forward|rewind|go back|skip back)(?: by)? {SECONDS})", seconds),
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
    (rf"(?:ask|tell|get|let) (?:the )?{CODER}({IN_CODE})? to (.+?){IN_CODE}?", tell),
    (rf"(?:answer|tell|reply to|say to) {CODER}({IN_CODE})?,? ((?:yes|no|yeah|okay|ok|sure|please|go ahead|go on)\b.*?){IN_CODE}?", lambda whom, where, what: tell(whom, where, what, 1)),
    (rf"give (?:the )?{CODER}({IN_CODE})? (?:the |this |a )?(?:prompt|task|job|instruction)(?: to)?:? (.+?){IN_CODE}?", tell),
    (rf"(?:in|on) (?:the )?(?:vs ?code|visual studio(?: code)?) (?:ask|tell) {CODER} to (.+)", lambda whom, what: tell(whom, "there", what)),
    # Only what can go word for word: "that she should call me" has to be put differently. It is written there and waits for "send it".
    (r"(?:message|text|write to|write|send a (?:whatsapp )?message to|whatsapp) ([a-z][\w'-]*(?: [a-z][\w'-]*)?)(?: (?:on|in|with) whatsapp)?,? (?:that|saying|and (?:say|tell (?:him|her|them)) that) ((?:i|i'm|i'll|i've|i'd|we|we're|we'll) .+)",
     lambda to, text: Command("write_message", {"to": to, "text": text}) if not re.fullmatch(r"(?:it|this|that|a|an|the|my|down|him|her|them|me|email|mail|note)\b.*", to) and not re.search(r"\b(?:email|mail|then|and (?:open|send|play|close))\b", text) else None),
    (rf"(?:what is|what's|what was|read(?: me)?) {CODER}(?:'s|s)? (?:last )?(?:answer|reply|response)", says),
    (rf"what (?:did|has|does) (?:the )?{CODER} (?:say|said|answer|answered|reply|replied|write|do|done|find|found)(?: about it| last| now)?{IN_CODE}?", says),
    (rf"(?:is|has|did|does) (?:the )?{CODER} (?:already |still )?(?:done|finish|finished|ready|complete|completed|working|busy)(?: (?:with |on )?(?:it|the|its|his|that)(?: (?:work|task|job))?)?(?: yet| now| already)?{IN_CODE}?", says),
    (r"(?:(?:no |not (?:this|that)(?: one)? |i mean |i want )*(?:open |show |switch to |go to |go back to |bring back |use )(?:me )?|(?:no |not (?:this|that)(?: one)? |i mean |i want )+)(?:the |my )?(?:previous|other|last|old|first)(?: one)? (?:vs ?code|visual studio(?: code)?)(?: window| project)?", lambda: Command("other_code", {})),
    (r"(?:open|show|switch to|go to) (?:the |my )?(.+?) (?:project|repo|repository)" + IN_CODE + "?", lambda name: Command("open_project", {"name": name})),
    (r"(?:go|jump) to line (?:number )?(\d+)", lambda number: Command("in_editor", {"what": "line", "words": number}, in_editor)),
    (r"(?:open|show|go to) (?:the )?(?:file )?([\w-]+(?:\.| dot )(?:py|js|ts|tsx|jsx|html|css|json|md|java|c|cpp|cs|go|rs|php|rb|sql|yml|yaml|toml|txt|sh))(?: file)?" + IN_CODE + "?", lambda name: Command("in_editor", {"what": "file", "words": name.replace(" dot ", ".")}, in_editor)),
    (r"(?:search|look|find)(?: for)? (.+?) in (?:all (?:the |my )?files|(?:the )?(?:whole )?(?:project|code|codebase))", lambda words: Command("in_editor", {"what": "everywhere", "words": words}, in_editor)),
    (r"(?:open|show|start|give me) (?:the |a |another )?(new )?terminal|(new) terminal", lambda new=None, also=None: press("ctrl+shift+`" if new or also else "ctrl+`", in_editor)),
    (r"(?:open|go to|show)(?: me)? (?:the )?local ?host(?: port)?(?: |:)(\d{2,5})(?: in (?:the browser|chrome|brave))?", lambda port: Command("open_url", {"url": f"http://localhost:{port}"})),
    (r"(?:split|divide) (?:the )?(?:editor|screen|code|file)", lambda: press("ctrl+\\", in_editor)),
    (coders.ASKED, lambda: Command("tell_when_claude_done", {}, spoken=True)),
    (r"what are you (?:watching|waiting for|keeping an eye on)", lambda: Command("watches", {}, spoken=True)),
    (lesson.WATCH_ME, lambda: Command("watch_me", {}, spoken=True)),
    (lesson.LEARN, learn),
    (r"redo", lambda: press("ctrl+y", not_in_terminal)),
    (r"select (?:all|everything)", lambda: press("ctrl+a", not_in_terminal)),
    (r"copy(?: this)?", lambda: press("ctrl+c", not_in_terminal, shows=False)),
    (r"paste(?: it| that)?(?: here)?", lambda: press("ctrl+v", writing)),
    (r"save(?: it| this| (?:the|this) (?:file|document))?", lambda: press("ctrl+s", in_document, shows=False)),
    (r"(?:make |put |show )?(?:the )?full ?-?screen (?:the |my )?(.+?)(?: window| app)?", fill),
    (r"(?:make|put|show|open) (?:the |my )?(.+?)(?: window)? (?:in |to |on |into )?(?:the )?full ?-?screen", fill),
    (r"(?:show (?:me )?(?:the |my )?desktop|minimi[sz]e (?:everything|all(?: the)?(?: windows)?))", lambda: press("cmd+m", shows=False)),
    (r"minimi[sz]e(?: (?:the |this |that |my )?(.+?)(?: (?:window|screen|app))?(?: (?:also|too|as well))?)?", minimize),
    (r"(?:print|print out)(?: (?:this|it|that|the (?:page|document|file|letter|sheet)|this (?:page|document|file|letter|sheet)))?(?: out| for me)*|i (?:need|want) (?:this|it) (?:on paper|printed(?: out)?)|(?:put|get) (?:this|it) on paper", lambda: press("ctrl+p", lambda d: in_browser(d) or in_document(d))),
    (r"maximi[sz]e(?: (?:(?:this|the|it|that)(?: (?:window|app|screen))?|window))?|make (?:this|the) window (?:bigger|larger|full(?: size)?)", lambda: Command("arrange_windows", {"windows": [{"app": "this", "place": "full"}]})),
    (r"maximi[sz]e (?:the |my )?(.+?)(?: (?:window|app))?", lambda name: Command("arrange_windows", {"windows": [{"app": name, "place": "full"}]})),
    (r"(?:press|hit) (?:the )?(.+)", keys),
    (r"(?:show|give) (?:me )?(?:the |all )?(?:numbers|labels)(?: again)?|number (?:the |all )?(?:buttons|controls|everything)", lambda: Command("show_numbers", {})),
    (r"(?:hide|remove) (?:the )?(?:numbers|labels)", lambda: Command("hide_numbers", {})),
    (r"(?:(click|press|tap|choose|select|double click|right click)(?: on)? )?(?:number )?(\w+)", numbered),
    (r"(double|right)[ -]click(?: on)? (?:the )?(.+?)(?: button| link| tab| icon| file| folder)?", lambda how, name: Command("click", {"name": name, **({"double": True} if how == "double" else {"button": "right"})}, shows=True) if name not in NUMBERS and not name.isdigit() else None),
    (r"(?:click|press|tap|hit|choose|select|pick)(?: on)? (?:the )?(.+?)(?: button| link| tab| icon| checkbox| menu)?", lambda name: Command("click", {"name": name}, shows=True)),
    (rf"(?:turn )?(?:the )?(?:volume|sound)(?: it)? (up|down){SIZE}", louder),
    (rf"turn (up|down) (?:the )?(?:volume|sound){SIZE}", louder),
    (rf"(increase|raise|decrease|reduce|lower) (?:the )?(?:(?:system|laptop|computer|pc|windows) )?(?:volume|sound){SIZE}", louder),
    (rf"(louder|quieter){SIZE}", louder),
    (rf"(increase|raise|decrease|reduce|lower|turn up|turn down|set|turn|put|make|change|bring) {LOUD} ?(?:(?:back |up |down )?(to|at|by) )?(?:the )?{AMOUNT}", loud),
    (rf"(increase|raise|decrease|reduce|lower) {LOUD}(?: {LOUD})?", louder),
    (r"(?:(?:set|turn|put) )?(?:the )?volume (?:to |at )?(\d{1,3}) ?(?:%|percent)?",
     lambda level: sound("set", early=False, volume=int(level)) if int(level) <= 100 else None),
    (r"(?:(?:set|turn|put) )?(?:the )?(?:volume|sound) (?:to |at |up to |down to |all the way )?(?:the )?(full|max|maximum|half|minimum|lowest|highest)|turn (?:the )?(?:volume|sound) all the way (up|down)",
     lambda how, way: sound("set", early=False, volume={"half": 50, "minimum": 5, "lowest": 5, "down": 5}.get(how or way, 100))),
    (rf"turn (?:it|this|that|the music|the video) (up|down){SIZE}", louder),
    (rf"(mute|unmute)(?: (?:it|(?:the |my )?(?:sound|laptop|speakers?|volume|system|audio|computer|video|music|{SYSTEM}(?:sound|volume))))?", lambda what: sound(what)),
    (r"(?:turn|switch) (?:off (?:the )?(?:sound|audio)|(?:the )?(?:sound|audio) off)", lambda: sound("mute")),
    (r"(?:turn|switch) (?:on (?:the )?(?:sound|audio)|(?:the )?(?:sound|audio) (?:back )?on)", lambda: sound("unmute")),
    (rf"stop (?:playing(?: (?:the |this )?{pick.VIDEO})?|(?:the |this |that )?(?:music|{pick.VIDEO}))", lambda: sound("pause")),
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
    (r"(?:switch|go|move|come|get) back to (?:the |my )?(.+?)(?: app| window| screen)?", lambda name: Command("open", {"verb": "switch to", "name": name}) if not re.search(r"\b(?:page|start|top|beginning|email|mail|from|where|what|desktop|before)\b", name) else None),
    (r"put (?:on )?(?:the |my )?(.+? (?:profile|button|option|tab|link|icon))", lambda name: Command("click", {"name": name.removesuffix(" profile")}, shows=True)),
    (r"(?:play|put on) (?:the |that |this )?(.+)", titled),
    (r"(open|launch|start|go to|switch to) (?:up )?(?:the )?(.+?)(?: app| website)?", lambda verb, name: Command("open", {"verb": verb, "name": name})),
]
RULES = [(re.compile(pattern), make) for pattern, make in RULES]
_BEGIN = r"start|run|do|open|play|use|activate|go into|go to|go with|switch to|turn on|put on|switch on|begin|launch|set up|get|have|i want|i need|i'd like|time for|it's|it is|it's time for|ready for"
LEADS = re.compile(rf"(?:let's|let us|okay|now|and|so|i want to|time to|{_BEGIN}|the|my|our|a) ")
TAILS = re.compile(r" (?:on|now|thing|routine|again|mode|please|for me|time|once more|today)$")
AGAIN = re.compile(r"(?:do (?:it|that) )?(?:again|once more|one more time)|(?:(?:a )?(?:little )?(?:bit )?)?more|keep going")
FILLERS = re.compile(r"^(?:(?:no|nope|yeah|yes|yep|oh|ah|um+|uh+|so|well|(?:that|it) (?:was|is) me|you know|hey|okay|now|just|please|and|can you|could you|you(?= (?:full|open|close|click|scroll|play|pause)\b)|(?:open|close|click|scroll|play|pause|minimi[sz]e) (?:it|this|that)(?= (?:open|close|click|scroll|play|pause|minimi[sz]e) (?!it\b|this\b|that\b))|actually|alright|all right|then|hello|hi|bro|buddy|i (?:said|mean|meant)|i want you to|i want to|you (?:have|need) to|let's|go ahead and|try to)\s+)+"
                     r"|(?:\s+(?:also|too|as well|right|right now|at once|quickly|you know|(?:that|it) was me|(?:on|in) (?:the|my|this) (?:screen|page)|then|bro|buddy|okay|ok|yeah))+$")
TYPE = re.compile(r"(?:please |now |and |okay |ok |can you |could you )*type (?:in |out )?(.+?)( (?:and|then|and then) (?:press|hit) enter)?[.]?", re.I)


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


# "Yes it opened, can you click the bots": what counts comes behind it. "How can you open it" is a question.
AFTER_TALK = re.compile(r"(?!.*\b(?:how|why|what|when|where|which|who|if|until|after|before|don't|not|never|tell|ask|say|write|type|says|said|search|remind)\b.* can you\b)(?:[\w'.]+ ){1,6}(?:can|could) you (?=(?:please )?(?:open|close|click|scroll|play|pause|full ?screen|minimi[sz]e|maximi[sz]e|mute|switch|go)\b)")
THERE = re.compile(r"(?P<what>.+?) (?:in|on|of) (?:the |my )?(?P<where>brave|chrome|google chrome|edge|firefox|browser|youtube)(?: (?:browser|window|page|app))?")
BY_PLACE = {"click", "scroll", "press_keys", "full_screen", "close_tab"}
# A second request, not the rest of a name: "bread and butter" has none of these behind the "and".
SECOND = re.compile(r"\s*,?\s+(?:and then|and|then)\s+(?=(?:(?:please|now|also|just)\s+)*(?:open|close|click|double click|right click|scroll|play|pause|go|switch|type|press|hit|mute|unmute|maximi[sz]e|minimi[sz]e|full ?screen|turn|set|increase|decrease|"
                    r"reduce|lower|raise|search|select|refresh|reload|zoom|exit|make|put|create|launch|start|resume|skip|swap|google)\b)", re.I)
IN_A_ROW = {"open", "open_url", "click", "scroll", "press_keys", "sound", "type_text", "full_screen", "arrange_windows", "minimize_window", "close_apps", "close_tab", "search_here", "desktops", "leave_video"}
COMES_SECONDS = 3  # how long the second part waits until the first one has opened something


def one(text: str) -> Command | None:
    """What to do, also with "no no", "also" and "in the Brave" around it."""
    plainly, shorter = understand(text), understand(bare) if (bare := without_fillers(text)) else None
    if shorter and (not plainly or plainly.tool == shorter.tool in ("open", "close_apps", "click", "minimize_window")):
        plainly = shorter
    if not plainly and (talk := AFTER_TALK.match(said := tidy(text.replace("’", "'")))) and (rest := one(said[talk.end():])):
        return replace(rest, early=False)
    if (there := THERE.fullmatch(bare or tidy(text.replace("’", "'")))) and (not plainly or plainly.tool == "click") and (command := understand(there["what"])) and command.tool in BY_PLACE:
        fits, where = command.fits, there["where"]
        here = on_youtube if where == "youtube" else in_browser if where == "browser" else lambda d: d.window().process == browser_called(where)
        return replace(command, fits=lambda d: here(d) and fits(d), early=False)
    return plainly


def begun(text: str) -> str:
    """The first part of a longer request, once you are saying the second one: "open Notepad" in "open Notepad and type"."""
    found = SECOND.search(text)
    return text[:found.start()].strip() if found else ""


def several(text: str) -> Command | None:
    """ "Open Notepad and type hello": each part is plain, so they are done one after the other."""
    said = SECOND.split(text.strip())
    if not 1 < len(said) < 5:
        return None
    parts = [one(s) for s in said]
    if not all(p and p.tool in IN_A_ROW and not p.then for p in parts) or any(p.tool in ("search_here", "type_text") for p in parts[:-1]):
        return None
    return Command("several", {"what": text.strip()}, parts=tuple(zip(parts, said)))


def without_fillers(text: str) -> str:
    """ "No no can you scroll down also" is "scroll down". Nothing if there is nothing to leave out."""
    said = tidy(text.replace("’", "'"))
    once = re.sub(r"^((?:scroll|zoom|go|page) \w+)(?: \1)+$", r"\1", said)  # "scroll up scroll up"
    once = re.sub(r"\b(pause|play|mute|unmute|stop|it|this|that|full screen|select|minimi[sz]e|maximi[sz]e)(?: \1\b)+", r"\1", once)
    bare = re.sub(r"\b((?:can|could|would) you|open|close|scroll|click|go|no|the)(?: \1\b)+", r"\1", once)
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


AHEAD = {"open", "minimize_window", "full_screen", "arrange_windows", "sound"}  # these are done while you are still saying what comes next
AHEAD_SECONDS = 20  # how long it counts for the sentence that you are saying
SOON = {"open", "click", "sound", "full_screen", "arrange_windows", "minimize_window"}  # nothing is lost if you do go on after a moment: then the whole of it is done


class Instant:
    def __init__(self, tools: Tools, name: str):
        self.tools = tools
        self.name = re.compile(rf"\s*(?:(?:hey|ok|okay)\s+)?{re.escape(name)}\b[\s,]*", re.I)
        self.name_last = re.compile(rf"[\s,]+{re.escape(name)}[\s.!?]*$", re.I)
        self.done: list[str] = []  # what the AI hasn't been told about yet
        self._last: tuple[Command | None, float] = (None, 0.0)
        self.ahead: tuple[str, float] = ("", 0.0)  # the part that was done while you were still speaking, and when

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
        if last and last.tool == "sound" and time.monotonic() - when < REMEMBERED_SECONDS and (level := re.fullmatch(rf"(?:make|set|put|turn|bring|get) (?:it|that) (?:up |down |back )?(?:to |at )?{AMOUNT}", said)) and int(level[1]) <= 100:
            return sound("set", early=False, volume=int(level[1]))
        plainly = one(text)
        return plainly if plainly and (plainly.tool not in ("open", "click", "minimize_window", "arrange_windows") or not SECOND.search(text)) else several(text)

    def went_ahead(self, text: str) -> bool:
        """Is this the part that is done already, because you were still speaking then?"""
        done, when = self.ahead
        return bool(done) and time.monotonic() - when < AHEAD_SECONDS and tidy(self.name.sub("", text, count=1)) == done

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
        if timed := {bare(n.removesuffix(" time")) + "mode" for n in begins if n.endswith(" time") and len(n.split()) == 2}:  # "work time" is the work mode
            modes |= timed
        ready = self.tools.memory.ready()
        fits = [r for r in ready if bare(r["name"]) in heard | modes]
        if not fits and len(begins) > 1:  # "it's what time" for "it's work time": one word of the name is right, and the other begins the same
            fits = [r for r in ready if any(nearly_called(n, r["name"]) for n in begins[1:])]
        return fits[0] if len(fits) == 1 else None

    def forget(self) -> None:
        """The AI knows about it and has done something since, so "again" is about that."""
        self.done, self._last = [], (None, 0.0)

    async def _in_a_row(self, command: Command, said: str) -> tuple[bool, str]:
        """One part after the other. What doesn't work out is left to the AI, with what is done already."""
        done: list[str] = []
        result = True, ""
        for part, words in command.parts:
            if not done and self.went_ahead(words):
                self.ahead = "", 0.0
                if words in self.done:
                    self.done.remove(words)
                done.append(words)
                continue
            end = time.monotonic() + COMES_SECONDS * bool(done)
            while not (result := await self.do(part, words))[0] and not result[1] and time.monotonic() < end and not self.tools.halted:
                await asyncio.sleep(0.1)
            if not result[0]:
                return False, f"\n[Done already, without you: {', then '.join(done)}. Don't do that again, only the rest: {words}]{result[1]}" if done else result[1]
            done.append(words)
        self.done = [d for d in self.done if d not in done]
        self.done.append(said)
        self._last = (command, time.monotonic())
        return result

    async def do(self, command: Command, said: str) -> tuple[bool, str]:
        """Whether it is done. If so, what you should hear about it, and otherwise what the AI should know when it takes over."""
        if command.parts:
            return await self._in_a_row(command, said)
        note = ""
        tool, args = command.tool, command.args
        if tool == "open":
            if not (found := await self._what_to_open(**args)):
                return False, ""
            tool, args = found
        elif tool == "arrange_windows" and args.get("swap") and not self.tools.arranged_lately():  # then "switch it" is about something else
            return False, ""
        elif tool == "leave_video":  # "exit the video": unless it fills the screen, the AI has to look what is meant
            if not await self.tools.hands(self.tools.desktop.fills_screen):
                return False, ""
            tool, args = "full_screen", {"on": False}
        elif tool == "close_tab":  # the one in front. Another one has to be looked for
            front = await self.tools.hands(self.tools.desktop.window)
            if front.process not in BROWSERS or f" {plain(args['name'])} " not in f" {plain(re.split(r' [-–—] (?=[^-–—]*$)', front.title)[0])} ":
                return False, ""
            tool, args = "press_keys", {"keys": "ctrl+w"}
        elif tool == "tell_coder":  # with the capitals and commas that you said
            if meant := re.search(r"(?:\bto\s+|(?:prompt|task|job|instruction):?\s+|(?=\b(?:yes|no|yeah|okay|ok|sure|please|go ahead|go on)\b))(.+?)(?:\s+(?:in|on|inside)\s+(?:the\s+)?(?:vs\s?code|visual studio(?: code)?|editor))?[\s.]*$", said, re.I | re.S):
                args = {**args, "text": meant[1][:1].upper() + meant[1][1:]}
        elif tool == "write_message":
            if not (meant := re.search(r"\b(?:that|saying)\s+((?:i|we)\b.+?)[\s.]*$", said, re.I | re.S)):
                return False, ""
            args = {**args, "text": meant[1][:1].upper() + meant[1][1:]}
        elif tool == "other_code":
            windows, front = await self.tools._editors(), (await self.tools.hands(self.tools.desktop.in_front)).handle
            if not (others := [t for h, t in windows if h != front]):
                return False, ""
            tool, args = "switch_window", {"title": others[0]}
        elif tool == "open_project":  # only one that is known by just this name
            want = plain(args["name"]).replace(" ", "")
            if [p for p in await asyncio.to_thread(projects.recent) if plain(p.name).replace(" ", "") == want] == []:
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
        elif tool == "scroll" and "part" in args:  # "the left side" is that of the screen, where another window can be
            wide, high = self.tools.scale
            args = {"direction": args["direction"], "amount": args["amount"], "x": round(wide * PARTS.get(args["part"], 0.5)), "y": high // 2}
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
            nothing = (command.shows or tool == "click") and "nothing on the screen changed" in result["result"]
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
            how = re.sub(r"([^.]+)'s window is closed, but it goes on running in the background, so its memory isn't free\. Offer to end it", r"\1 is closed", how)  # that is what you wanted to see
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

    async def _what_to_click(self, name: str = "", number: int = 0, video: bool = False, **how) -> dict | None:
        """The control with this number on the screen, or the only one that can be meant by this name."""
        if number and not name:
            chosen = self.tools.numbered[number - 1:number]
        else:
            await self.tools.hands(self.tools.desktop.step_aside)
            there = await self.tools.hands(self.tools.desktop.read_controls)
            listed = [e for e in there if plain(e.name) == plain(name)] if not video else []
            if not listed and (meant := pick.pick(name, there, only_videos=video)):
                listed = [meant]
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
            both = next((one + rest for i in range(len(words) - 1, 0, -1) if (one := those(" ".join(words[:i]))) and (rest := those(" ".join(words[i:])))), [])
            return both or (those(once) if (once := unstutter(name)) != name else [])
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
            fitting = [a for a in apps if plain(a) == want][:1] or [a for a in apps if plain(a).endswith(f" {want}") and want not in THINGS]
            if len(fitting) == 1:
                title = next((t for _, t in await self.tools.hands(d.windows) if t != d.own_title and plain(t).endswith(plain(fitting[0]))), None)
                if title:
                    return "switch_window", {"title": title}
                return ("open_app", {"name": fitting[0]}) if verb != "switch to" else None
        if (own := name.removeprefix("my ")) in SITES:
            name = own
        if verb != "switch to" and (name in SITES or ADDRESS.fullmatch(name)):
            return "open_url", {"url": "https://" + SITES.get(name, name)}
        if verb != "go to" and name != "settings" and not again and plain(name) not in THINGS:  # "open the cloud"
            open_now = [re.split(r" [-–—] ", t)[-1] for _, t in await self.tools.hands(d.windows) if t != d.own_title]
            if near := by_sound(name, apps) or by_sound(name, open_now, nearly=True):
                return await self._what_to_open(verb, near.lower(), again=True)
            if (once := unstutter(name)) != name:  # "open the brick brave"
                return await self._what_to_open(verb, once, again=True)
        if verb in ("open", "go to") and not again and name != "settings" and plain(name) not in THINGS and (there := await self._what_to_click(name)):  # "open season 2" is something on the screen
            return "click", there
        return None


def nearly_called(said: str, name: str) -> bool:
    """Two words, of which one is right and the other begins with the same letter. A mode may be called a time."""
    a, b = said.split(), re.sub(r"^(\w+) mode$", r"\1 time", name.lower()).split() if said.endswith(" time") else name.lower().split()
    if not len(a) == len(b) == 2 or a == b:
        return False
    [(heard, right), *more] = [(x, y) for x, y in zip(a, b) if x != y]
    return not more and heard[0] == right[0] and abs(len(heard) - len(right)) < 2 and len(right) > 3


def same(one: str, other: str) -> bool:
    """The browser may still correct a letter after you have finished."""
    return SequenceMatcher(None, tidy(one), tidy(other)).ratio() > 0.8
