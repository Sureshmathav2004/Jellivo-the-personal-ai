"""Which Claude does a request: the fast one, or the stronger one when a task needs more thought. The words often tell. If they don't, the fast
one hands over by itself, or the stronger one takes over after some steps that went wrong. The next request begins with the fast one again."""

from __future__ import annotations

import re

AUTO, FAST, STRONG = "auto", "haiku", "sonnet"
CHOICES = AUTO, FAST, STRONG
FAILED = 3  # after so many steps that went wrong in one request, the stronger one takes over
GOES_ON_SECONDS = 180  # for so long, "make it shorter" belongs to what the stronger one has just done
LONG, STEPS = 60, 4  # words and parts in a request that takes some planning

HAND_OVER = {
    "name": "think_harder",
    "description": "Let a stronger but slower Claude take over this request. Only for what really needs more thought than you can give it quickly: a difficult question or problem, "
                   "a long or important text, code, a plan with many parts, or when you have tried two ways and neither worked. Call it before you begin with such a thing, and say nothing "
                   "first. Not for everyday things: opening, clicking, typing, searching, messages, reminders, settings, copying a picture.",
    "inputSchema": {"type": "object", "properties": {"why": {"type": "string", "description": "In a few words"}}, "required": ["why"]}}
STOP_HERE = {"result": "Good. Stop here and say nothing more: the stronger one goes on now."}
GO_ON = ("[The stop just now was only the change to you, the stronger Claude, because this needs more thought. What was done and said above is done: don't repeat it, unless it went wrong. "
         "Go on with what I asked: “{asked}”]")

_KIND = "stronger|strongest|smarter|smartest|better|best|bigger|slower|careful"
_ASKED_FOR = re.compile(rf"\bthink (?:hard|harder|carefully|deeply|it through|this through)\b|\btake your time\b|\b(?:use|with|ask) (?:sonnet|the (?:{_KIND}) (?:model|claude|ai|one))\b", re.I)
_FAST_ONE = re.compile(r"\b(?:use|with|ask) (?:haiku|the (?:fast|faster|fastest|quick|quicker|small|smaller|light) (?:model|claude|ai|one))\b", re.I)
_BEGIN = r"(?:^|[.,;!?]\s*|\b(?:please|you|and|then|to|me|let's|let us|now)\s+)"
_TEXT = ("essay|report|letter|article|story|poem|song|speech|cv|resume|résumé|proposal|documentation|blog|script|chapter|presentation|assignment|homework|review|statement|contract|"
         "code|program|function|class|query|formula|macro|website|web ?page|app|game")
_WORK = [re.compile(p, re.I) for p in (
    rf"{_BEGIN}(?:write|draft|compose|rewrite|make|create|build|improve|correct|proofread|check|finish|translate)\s+(?:me\s+)?(?:an?|the|my|some|this|that|another)\s+(?:[\w'’-]+\s+){{0,4}}?(?:{_TEXT})\b",
    rf"{_BEGIN}(?:compare|analy[sz]e|evaluate|debug|refactor|solve|prove|research|work out|figure out|find out why|brainstorm|summari[sz]e)\b",
    rf"{_BEGIN}plan\s+(?:me\s+)?(?:an?|the|my|our|this)\b",
    rf"{_BEGIN}(?:fix|review|explain)\s+(?:me\s+)?(?:an?|the|my|this|that|these|those|all)\s+(?:[\w'’-]+\s+){{0,3}}?(?:bugs?|code|error|function|program|script|tests?|formula|pull request|pr|contract|theorem|proof)\b")]
_DRAW = re.compile(rf"{_BEGIN}(?:draw|sketch|paint|design|illustrate)\b(?P<what>.*)", re.I | re.S)
# With a picture to copy, the program does the drawing, so there is nothing to think about. "A picture of a cat" isn't there yet.
_COPY = re.compile(r"\b(?:th(?:is|at|ese|ose)|it|picture|photo|image|pic|reference|screenshot|same|copy|chrome|what(?:'s|’s| is| you see))\b", re.I)
_NEW_ONE = re.compile(r"\b(?:an?|some|another)\s+(?:[\w'’-]+\s+){0,3}?(?:pictures?|photos?|images?|pics?)\s+(?:of|with|showing)\b", re.I)
_THERE = re.compile(r"\b(?:picture|photo|image|pic|reference|screenshot|copy|exactly)\b", re.I)
# What somebody else gets to read, or you are to be told later, is no work for now.
_PASSED_ON = re.compile(r"\bremind(?:er)?\b|\b(?:write|text|reply|answer|say)\s+to\b|\b(?:tell|ask|text|message)\s+(?!me\b)\w+\s+(?:to|that|if|whether|about)\b|\bmessage\s+(?:to|for)\b", re.I)
_PARTS = re.compile(r"\b(?:then|after that|afterwards|next|finally|also|and)\b", re.I)
_GOES_ON = re.compile(r"\W*(?:(?:ok(?:ay)?|yes|no|now|and|but|so|please|great|good|can you|could you)\W+)*(?:make|change|add|remove|again|shorter|longer|more|less|fix|try|better|improve|rewrite|continue|go on|instead|"
                      r"it|the (?:first|second|third|last|end|beginning))\b", re.I)


def needs_thought(text: str) -> bool:
    """Whether the words alone show that this is a job for the stronger one."""
    if _FAST_ONE.search(text):
        return False
    if _ASKED_FOR.search(text):
        return True
    if _PASSED_ON.search(text):
        return False
    if any(p.search(text) for p in _WORK):
        return True
    if (drawing := _DRAW.search(text)) and drawing["what"].strip(" .!?") and not _COPY.search(_NEW_ONE.sub("", drawing["what"])):
        return True
    return len(text.split()) >= LONG or len(text.split()) >= LONG / 2 and len(_PARTS.findall(text)) >= STEPS


def a_picture_is_there(text: str) -> bool:
    """Whether they speak of a picture to copy, and not of a new one."""
    return bool(_THERE.search(_NEW_ONE.sub("", text)))


def goes_on(text: str) -> bool:
    """Whether this belongs to the request before it, such as "make it shorter"."""
    return len(text.split()) <= 20 and bool(_GOES_ON.match(text)) and not _FAST_ONE.search(text)
