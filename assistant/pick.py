"""Which control on the screen is meant by "the bots", "season 2" or "the second video", so that the click needs no thinking.

Only what can be meant in one way counts. As soon as two things fit, or the one that fits could do something for good, Claude looks at it.
"""

from __future__ import annotations

import re

from .desktop import Element, plain
from .words import sound

PRESSABLE = {"Button", "Hyperlink", "Edit", "ComboBox", "ListItem", "DataItem", "TabItem", "MenuItem", "CheckBox", "RadioButton", "TreeItem", "SplitButton"}
FOR_GOOD = re.compile(r"\b(?:send|reply all|post|publish|tweet|submit|buy|pay|purchase|order|checkout|check out|subscribe|donate|transfer|delete|remove|erase|discard|uninstall|install|format|reset|confirm|accept|agree|authori[sz]e|"
                      r"allow|grant|sign out|log ?out|shut down|restart|unsubscribe|empty|share|invite|run|close|exit|quit|end|leave|block|report|unfollow|follow|apply|connect|call|merge|commit|push)\b", re.I)
SAYS_NOTHING = set("a an the this that these those it its my your on in of for to at and is with please button link icon tab option one ones thing named called says saying which there here says on screen page box field section menu".split())
POINTS = {"it", "this", "that", "them", "these", "those", "here", "there", "one", "something", "anything", "everything", "all", "same", "other", "another", "him", "her"}
DIGITS = {w: str(i) for i, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
NTH = {w: i for i, group in enumerate(["first 1st", "second 2nd", "third 3rd", "fourth 4th", "fifth 5th", "sixth 6th"], 1) for w in group.split()}
VIDEO = r"(?:video|song|film|movie|clip|track|episode|music video|podcast)"
COUNTED = re.compile(rf"(?:the )?(?P<nth>{'|'.join(NTH)}|last)(?P<what> {VIDEO}| one)?")
LASTS = re.compile(r"\b\d+ (?:seconds?|minutes?|hours?)\b", re.I)  # the name of a video ends with how long it is, and then sometimes who made it


def videos(elements: list[Element]) -> list[Element]:
    """The videos on a page, in the order in which you read them, each once."""
    found: dict[str, Element] = {}
    for e in elements:
        if e.kind in ("Hyperlink", "ListItem", "DataItem") and LASTS.search(e.name) and len(e.name) > 12:
            title = plain(LASTS.split(e.name)[0])[:40]
            found.setdefault(title, e)
    rows: list[list[Element]] = []
    for e in sorted(found.values(), key=lambda e: e.box[1]):
        if rows and e.box[1] - rows[-1][0].box[1] < 60:
            rows[-1].append(e)
        else:
            rows.append([e])
    return [e for row in rows for e in sorted(row, key=lambda e: e.box[0])]


def _means(said: str, there: str) -> bool:
    if said == there or len(said) > 3 and there.startswith(said) and len(there) - len(said) < 4:
        return True
    return len(said) > 3 and len(there) > 2 and len(heard := sound(said)) > 2 and heard == sound(there)


def _fits(words: list[str], name: str) -> bool:
    there = plain(name).split()
    if not all(any(_means(w, t) for t in there) for w in words):
        return False
    own = plain(re.sub(r"\(.*?\)", "", name)).split()
    return len(words) > 1 or len(own) <= 5 or len(own) < 9 and _means(words[0], own[0])  # one word somewhere in a long title can be chance


def pick(name: str, elements: list[Element], only_videos: bool = False) -> Element | None:
    """The one that is meant, or nothing if that isn't sure."""
    if counted := COUNTED.fullmatch(" ".join(name.lower().split())):
        listed = videos(elements)
        if len(listed) < 2 or not (counted["what"] or only_videos):
            return None
        n = len(listed) if counted["nth"] == "last" else NTH[counted["nth"]]
        return listed[n - 1] if n <= len(listed) else None
    said = plain(name).split()
    if set(said) <= POINTS | SAYS_NOTHING:
        return None
    among = videos(elements) if only_videos else [e for e in elements if e.kind in PRESSABLE and e.name.strip()]
    if exact := [e for e in among if plain(e.name) == plain(name)]:
        return exact[0] if len({e.box for e in exact}) == 1 else None
    without = [w for w in said if w not in SAYS_NOTHING and not (only_videos and re.fullmatch(VIDEO, w))]
    counted = [DIGITS.get(w, w) for w in said if w not in SAYS_NOTHING or w == "one"]  # "person one" is Person 1, and "the red one" isn't
    fits = next((found for words in (counted, without) if words and (found := [e for e in among if _fits(words, e.name)])), [])
    if not fits:
        return None
    first = min(fits, key=lambda e: len(e.name))
    # A picture and a title that lead to the same page are one thing. Three buttons "More" aren't.
    if len({e.box for e in fits}) > 1 and (len(plain(first.name).split()) < 3 or len(fits) > 3 or any(not plain(e.name).startswith(plain(first.name)) for e in fits)):
        return None
    return None if FOR_GOOD.search(first.name[:60]) and not only_videos and not FOR_GOOD.search(name) else first
