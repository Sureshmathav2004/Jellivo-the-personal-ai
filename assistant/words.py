"""What the browser makes of your words isn't always what you said. Names come out as ordinary words that sound like them ("cloud" for Claude), and when you
stop to think, the beginning of a sentence comes as if it were all of it. This puts right what can only mean one thing, and knows what still has to go on."""

from __future__ import annotations

import re
from typing import Iterable

from .heed import tidy

_VERB = r"(?:open|close|ask|tell|switch to|go to|wait for|wait until|start|launch|minimi[sz]e|maximi[sz]e|quit)"
_OTHER_CLOUD = r"(?! ?(?:storage|drive|backup|service|server|comput\w*|photos?|files?|folder|sync|account|provider|based|formation)\b)"
NAMES = [(re.compile(pattern, re.I), name) for pattern, name in (
    (r"\bc l a u d(?: e)?\b", "Claude"),
    (r"(?<![\w-])(?:clot|clod|klaud|claud|clawed|clawd|clad|clada|clauda)\b(?!-| in\b)", "Claude"),
    (r"^(\W*(?:(?:and|okay|ok|now|so|then|please|just|no|can you|could you)\W+)*)(?:kick|cook|clip|clique|klick|cleek|creek)(?= (?:on )?(?:the|this|that|on|it)\b)", r"\1click"),
    (r"^(\W*(?:(?:and|okay|ok|now|so|then|please|just|no|yes|can you|could you)\W+)*)(?:pass|paws|pose)(?= (?:it|this|that|(?:the |this |that )?(?:video|song|music|movie|film))\W*$)", r"\1pause"),
    (r"\b(?:loaf or|low for|loaf for|low par|low pow|low powered|slow power) (?:mode|more)\b(?! than)", "low power mode"),
    (r"\b(the|this|my) slap\b", r"\1 laptop"),
    (r"\b(?:flip|fool|fuel) ?screen\b", "full screen"),
    (r"\b(not (?:the )?(?:cloud|claude)\W+(?:as|ask|but)(?: to)?) the (?:judge|charge)\b", r"\1 ChatGPT"),
    (r"\b(ask)(?: the)? (?:tragic|tragedy|tragedies)\b(?=\W*$| (?:about|how|what|why|to|if|that)\b)", r"\1 ChatGPT"),
    (rf"(?<=\b)({_VERB}(?: the| my)?) cloud\b{_OTHER_CLOUD}", r"\1 Claude"),
    (r"^\W*(?:the )?cloud(?=(?:,? not .*)?\W*$)", "Claude"),
    (rf"^(\W*(?:(?:and|okay|ok|now|so|then|please|just|can you|could you)\W+)*)as (?:to )?(?:the )?(?:cloud|claude)\b{_OTHER_CLOUD}(?=\W+\w)", r"\1ask Claude"),
    (r"^(\W*(?:(?:and|okay|ok|now|so|then|please|just|can you|could you)\W+)*)(?:as|ask) (?:to )?the judge\b(?=\W+\w)", r"\1ask ChatGPT"),
    (rf"\b((?:type|write|paste|put) (?:(?:it|this|that) )?(?:in|into)) the cloud\b{_OTHER_CLOUD}", r"\1 Claude"),
    (r"\b(?:charge ?i?ti|chat ?i?ti|taggi ?bi?ti|chargi ?bi?ti|charge ?bity|chat ?bity)\b", "ChatGPT"),
    (r"\banthropi\w*[ -]?cloud\b", "Claude"),
    (r"\b(ask(?: the)?) (?:clock|clark|club)\b", r"\1 Claude"),
    (r"\bcloud(?= (?:app|code|chat|session|skill|task|(?:has |is |to |will )?(?:complete[sd]?|finish(?:es|ed)?|done|repl(?:y|ies|ied)|answer(?:s|ed)?|running))\b)", "Claude"),
    (r"\b(?:charge|chart|chat|chad|change|charged|chargy|jack|jet) ?(?:gpt|gbt|bt|gpd|gpta|apt|jpt|g p t|gp t)\b|\bcharg(?:bt|pt|ebt|ept)\b|\bchachi(?:bility|pt|bt)\b", "ChatGPT"),
    (r"\b(ask|open)(?: to)? the charge\b(?! (?:of the|for)\b)", r"\1 ChatGPT"),
    (r"\b(?:git|get|kit) hub\b", "GitHub"),
    (r"\b(?:link ring|linkering|linked ring|link din)\b|\blinked in\b(?! (?:the|a|an|my|this|that|your)\b)", "LinkedIn"),
    (r"\b(?:vs|v s|cs) (?:code|score|cord|court|card|core|coat)\b|\bv scores?\b|\bverses? (?:code|score)\b", "vs code"),
    (r"\b((?:click|play|open|press|choose|select|start)(?: on)?(?: the)? (?:first|second|third|fourth|fifth|next|last|previous)) (?:so for|so far|sofa|safa|sofar|sung)(?=\W*$)", r"\1 song"),
    (r"\bvisual studio (?:cord|court|card|score|coat)\b", "Visual Studio Code"),
)]
# Its own name is no word that a browser knows. These are nothing else, wherever they stand.
_ITSELF = re.compile(r"\b(?:[jg]el+[yiea]+[ -]?(?:v[oa]|voe|voh|vow|view|veo|vio)|jel+[iey]f+o|[jg]il+[iy][ -]?vo|jol+[iy][ -]?vo)(?P<s>'s)?\b(?! ?-)", re.I)
# These could be something else, so they only count after "hey", or where you also say its name: in front of a request.
_LIKE_IT = (r"(?:(?:jell?[yio]|gel+[iy]|jell-o|jolly|jilly|chelly|shelly|telly|deli|julie)[ -]?(?:votes?|vote|v|vol|volt|val|valve|bow|bo|boat|both|though|wo|woe|whoa|fo|foe|four|for|from|of|oh|o)"
            r"|jell[yio]|gel+[iy]|jealous|gelato|galileo|jolivo|julivo|julio|juleo)")
_BEFORE = r"(?:innova|in nova|enova|inova|no va|nova's|novo|nover|noah|noa|nova(?! (?:scotia|launcher|scotian)))"  # it was called Nova, and you may go on saying that
_YES_NO = r"(?:hey|hi|ok|okay|yes|no)"
_CALLED = re.compile(rf"(\W*(?:hey|hi)\W+)(?:{_LIKE_IT}|{_BEFORE})\b(?! (?:is|was|has|and|said|will|bean|beans|baby|babies|fish)\b)|(\W*(?:{_YES_NO}\W+)?)(?:{_BEFORE}|jelly (?:vote|vol|volt|though|war|wo|woe|whoa|fo|bow))\b(?! (?:is|was|has|and|said|will)\b)", re.I)
_CALLED_LAST = re.compile(rf"^((?:(?:yes|yeah|no|okay|ok|stop|done|cancel|allow|deny|wait|thanks|thank you|go on|send it|stop listening|don't listen)\W+)+)(?:{_BEFORE}|jelly(?: (?:vote|vol|volt|though|war|wo|woe|whoa|fo|bow|for|four))?|jello)(\W*)$", re.I)


def put_right(text: str, name: str = "Jellivo") -> str:
    """The names that were heard as something that nobody says."""
    for wrong, right in NAMES:
        text = wrong.sub(right, text)
    if name == "Jellivo":
        text = _ITSELF.sub(rf"{name}\g<s>", text) if _ITSELF.search(text) else text
        if called := _CALLED.match(text):
            text = f"{called[1] or called[2] or ''}{name}{text[called.end():]}"
        text = _CALLED_LAST.sub(rf"\1{name}\2", text)
    return text


# ---- the rest is still to come ------------------------------------------------------
_LEAD = r"(?:(?:and|now|then|so|okay|ok|yes|yeah|no|please|just|also|hey|jellivo|nova|can you|could you|will you|would you|i want you to|i want to|you have to) )*"
# These say nothing without a thing. "Copy", "send" and "close" can be about what is in front.
_NEEDS = r"(?:(?:open|type|write|search|look|click|tap|select|switch|go|find|show me|remind me|tell|ask|say|rename|put|draw|play)(?: (?:in|on|for|to|the|up|at|about|like))*)"
_SURELY = re.compile(rf"{_LEAD}{_NEEDS}|(?:(?:and|now|then|so|okay|ok|yes|yeah|no|please|just|also|hey|jellivo|nova) )*(?:can|could|will|would) you|{_LEAD}i (?:want|said|mean|need)(?: you)?(?: to)?|"
                     r"(?:.* )?(?:the|an?|my|your|and|or|because|between|called|named)", re.I)
_MAYBE = re.compile(r".* (?:to|in|on|at|of|for|from|with|into|before|after|than|then|like|if|but|is|are|as|about|until|by)", re.I)
_CLOSED = re.compile(r".+ (?:from now|later|early|and so) on|.*\b(?:what|who|whose|where|which|how|when)\b.*|.*\b(?:turn|turned|switch|switched|log|logged|sign|signed|zoom|go|come|keep|carry|move|hold|plug|check|stay|lock|leave|put|play)\b(?: \w+){0,4} (?:in|on)|"
                     # "go back to the page before", "have I seen this before", "is the wifi on", and "the dentist is at three, remind me an hour before"
                     r".*\b(?:page|day|night|week|month|year|one|like|as|than) before|(?:have|has|did|was|were)\b.* before|(?:is|are) .+ on|"
                     r".*\b(?:at|on|i have|i've|there's|there is|tomorrow|today|tonight)\b.* (?:remind|tell|wake|call|warn) me .*\b(?:seconds?|minutes?|hours?|days?|weeks?) (?:before|after)", re.I)
_AWAY = re.compile(r"\W*(?:no|nope|not|sorry|i mean|i said|never ?mind|forget it|stop|cancel|wait|leave it)\b", re.I)
_VERBS = r"(?:open|close|type|write|search|look|click|double click|right click|tap|select|switch|go|find|show|remind|tell|ask|rename|put|draw|play|pause|scroll|minimi[sz]e|maximi[sz]e|copy|paste|send|delete|full screen|exit|stop|press)"
_BEGINS = re.compile(rf"{_LEAD}({_VERBS})\b", re.I)


def _bare(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", text.lower().replace("’", "'")).split())


def unfinished(text: str) -> str:
    """ "surely" for "click the" and "can you search for", "maybe" for "paste it in", nothing for a whole sentence."""
    said = _bare(text)
    if not said or tidy(said) in ("play", "say", "go", "go on", "go up", "play on", "look up", "zoom in", "draw on"):
        return ""
    if _SURELY.fullmatch(said):
        return "surely"
    return "maybe" if _MAYBE.fullmatch(said) and not _CLOSED.fullmatch(said) else ""


def go_on(begun: str, text: str) -> str:
    """The beginning and what came after the pause, as one request. If you have begun anew instead, only that."""
    first, then = _BEGINS.match(_bare(begun)), _BEGINS.match(_bare(text))
    if _AWAY.match(text):
        return text
    if then and not re.search(r"\b(?:and|then|to|or|but|you|if|before|after|when|until|like|because)$", _bare(begun)) and not re.search(r"\b(?:button|icon|link|tab|one|menu)$", _bare(text)):
        return text  # "click the ... open Chrome"
    if first and then and first[1] == then[1]:
        return text  # "search for ... search for the weather"
    a, b = begun.split(), text.split()
    for n in range(min(len(a), len(b), 5), 0, -1):  # "can you close the ... close the extension"
        if _bare(" ".join(a[-n:])) == _bare(" ".join(b[:n])):
            b = b[n:]
            break
    return " ".join([*a, *b])


# ---- a name that sounds like this ----------------------------------------------------
_NEAR = set("fnktp")  # at the end of a short word these are easily mistaken for each other


def sound(word: str) -> str:
    """The consonants, as they sound: "claude", "cloud" and "clot" are all klt."""
    w = re.sub(r"[^a-z]", "", word.lower())
    for wrong, right in (("tch", "c"), ("sch", "sk"), ("ck", "k"), ("ph", "f"), ("gh", ""), ("wh", "w"), ("th", "t"), ("dg", "j"), ("x", "ks"), ("q", "k"), ("z", "s"), ("v", "f"), ("g", "k"), ("d", "t")):
        w = w.replace(wrong, right)
    w = re.sub(r"c(?=[eiy])", "s", w.replace("ch", "C").replace("sh", "S")).replace("c", "k")
    first, rest = w[:1], re.sub(r"[aeiouywh]", "", w[1:])
    return re.sub(r"(.)\1+", r"\1", ("A" if first in "aeiou" else first) + rest) if w else ""


def _short(name: str) -> str:
    return re.sub(r"^(?:microsoft|google|windows|mozilla) | (?:browser|desktop|app|launcher)$", "", " ".join(name.lower().split()))


def unstutter(name: str) -> str:
    """ "Brick brave" and "room chrome": a first try at the name came along as a word of its own."""
    words = name.split()
    if len(words) != 2:
        return name
    first, last = sound(words[0]), sound(words[1])
    return words[1] if len(last) > 2 and len(first) > 1 and (first[:2] == last[:2] or last.endswith(first)) else name


def by_sound(said: str, names: Iterable[str], nearly: bool = False) -> str | None:
    """The one of these names that sounds like it. nearly: also with another last consonant, such as "brain" for Brave: for what is open anyway."""
    want = sound(_short(said))
    if len(want) < 3 or len(said) > 24:
        return None
    heard = {name: sound(_short(name)) for name in dict.fromkeys(names)}
    fits = {_short(n): n for n, s in heard.items() if s == want}
    if not fits and nearly and len(want) == 3:
        fits = {_short(n): n for n, s in heard.items() if len(s) == 3 and s[:2] == want[:2] and {s[2], want[2]} <= _NEAR}
    return next(iter(fits.values())) if len(fits) == 1 else None
