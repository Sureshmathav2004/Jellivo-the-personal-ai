"""Finding your way in WhatsApp: whose chat is open, who has written something new, what they wrote, and where to write.

It goes by what WhatsApp tells screen readers and by where things are, so a new look of the app does little harm.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .desktop import Node, plain

BOX = re.compile(r"(?:type|write)(?: a)? (?:message|to\b).*|message", re.I)
BOX_OF = re.compile(r"type(?: a message)? to (?:group |chat )?(.+)", re.I)
SEARCH = re.compile(r"(?:search|ask).*(?:chat|search|name|number|input|textbox).*|search", re.I)
UNREAD = re.compile(r"(?:(\d+)\+? )?unread(?: messages?)?(?:, .*)?", re.I)
NEW_LINE = re.compile(r"(\d+) unread messages?", re.I)
TIME = re.compile(r"\d{1,2}[:.]\d{2}(?:\s?[ap]\.?m\.?)?|yesterday|today|(?:mon|tues|wednes|thurs|fri|satur|sun)day|\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}", re.I)
SECTIONS = {"chats", "contacts", "messages", "groups", "groups in common", "other contacts", "photos", "links", "documents", "not in your contacts"}
STATES = re.compile(r"\W*(sent|delivered|read|pending|message not sent|error)\W*", re.I)
NOT_WORDS = {"voice message": "a voice message", "play voice message": "a voice message", "open picture": "a photo", "photo": "a photo", "sticker": "a sticker", "play": "",
             "video": "a video", "gif": "a GIF", "open document": "a document", "document": "a document", "missed voice call": "a missed voice call",
             "missed video call": "a missed video call"}
ICONS = re.compile(r"(?:ic|wds|tail|default|status|msg|media|audio|x|chevron|down|forward|react|star|pinned|muted|lock)[a-z0-9]*(?:[-_ ][a-z0-9]+)+|(?:more|context menu|react|forward|reply)\b.*", re.I)
SIGNED_OUT = re.compile(r"(?:scan|log ?in|link).*(?:qr|phone|whatsapp|device)|steps to log in|use whatsapp on your (?:computer|phone)|get started", re.I)
OFFLINE = re.compile(r"(?:computer|phone|device|you.re|you are) (?:is )?(?:not connected|offline)|(?:trying to )?(?:re)?connect(?:ing)?\b(?: to whatsapp)?\W*|no internet.*|check your (?:internet )?connection.*", re.I)
NOTHING = re.compile(r"no (?:chats|results|contacts|messages).*|no .*found.*", re.I)
BESIDES = re.compile(r"quoted message|reactions?\b", re.I)  # parts of a message that aren't what somebody wrote now
FILTERS = re.compile(r"chat.?(?:list.?)?filters", re.I)
LISTED = ("listitem", "row", "gridcell")
FIELDS = ("Edit", "ComboBox")
MOST = 12  # messages of one chat to hand on


@dataclass
class Chat:
    name: str
    unread: int = 0  # -1: you have marked it as unread
    last: str = ""
    when: str = ""
    section: str = ""
    of: str = ""  # the community that it belongs to
    muted: bool = False
    node: Node | None = None


@dataclass
class Message:
    who: str
    text: str
    when: str = ""
    state: str = ""  # of yours: pending, sent, delivered or read
    new: bool = False


@dataclass
class View:
    """The window as it is now."""

    search: Node | None = None
    box: Node | None = None
    open: str = ""  # whose chat it is
    chats: list[Chat] = field(default_factory=list)
    messages: list[Message] = field(default_factory=list)
    filters: dict[str, Node] = field(default_factory=dict)
    signed_out: bool = False
    offline: bool = False
    found: bool = False  # these are the results of a search
    nothing: bool = False  # it has looked and says there are none
    draft: str = ""  # what is written in the box
    buttons: list[Node] = field(default_factory=list)


def lines(nodes: list[Node]) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Words that stand next to each other, put together, from top to bottom. A found name comes in pieces."""
    rows: list[list[Node]] = []
    for node in sorted(nodes, key=lambda n: (n.box[1] + n.box[3], n.box[0])):
        middle = (node.box[1] + node.box[3]) / 2
        if rows and abs(middle - sum(rows[-1][-1].box[1::2]) / 2) < 0.4 * (node.box[3] - node.box[1]):
            rows[-1].append(node)
        else:
            rows.append([node])
    out = []
    for row in rows:
        text, right, start = "", None, None
        for node in sorted(row, key=lambda n: n.box[0]):
            high = node.box[3] - node.box[1]
            if right is not None and node.box[0] - right > 1.2 * high:
                out.append((text, (start, node.box[1], right, node.box[3])))
                text, start = "", None
            gap = " " if text and right is not None and node.box[0] - right > 0.12 * high and not text.endswith(" ") else ""
            text, right, start = text + gap + node.name, node.box[2], node.box[0] if start is None else start
        if text:
            out.append((text, (start, row[0].box[1], right, row[0].box[3])))
    return [(" ".join(t.split()), b) for t, b in out if t.strip()]


ENDS_WITH_TIME = re.compile(rf"(?:(.*\S)\s+)?(?:edited\s+)?({TIME.pattern})", re.I | re.S)


def written(node: Node) -> list[Node]:
    """The pieces of text in it and the little faces, without the names of icons."""
    return [n for n in node.walk() if n.name.strip() and (n.kind == "Text" and not any(c.kind == "Text" for c in n.children) and not ICONS.fullmatch(n.name.strip())
                                                          or n.kind == "Image" and not re.search(r"\w", n.name))]


def said_in(box: Node) -> str:
    """What is written in a field, without what it says when it's empty."""
    return "\n".join(t for t, _ in lines(written(box)) if not BOX.fullmatch(t) and not SEARCH.fullmatch(t))


def look(root: Node) -> View:
    page = [(n, [c for c in n.walk() if c.kind in FIELDS]) for n in root.walk() if n.kind == "Document"]
    own = [n for n, some in page if any(BOX.fullmatch(c.name) or SEARCH.fullmatch(c.name) for c in some)] or [n for n, some in page if some]
    root = own[-1] if own else root  # without the window's own title and buttons
    view, everything = View(), list(root.walk())
    middle = lambda n: ((n.box[0] + n.box[2]) / 2, (n.box[1] + n.box[3]) / 2)
    shown = [n for n in everything if not n.hidden and n.box[2] > n.box[0] and n.box[3] > n.box[1]]
    fields = [n for n in shown if n.kind in FIELDS]
    view.box = max((n for n in fields if BOX.fullmatch(n.name)), key=lambda n: n.box[1], default=None)
    beside = lambda n: n is not view.box and (not view.box or n.box[2] <= view.box.box[0])  # searching in the open chat is something else
    view.search = min((n for n in fields if beside(n) and SEARCH.fullmatch(n.name)), key=lambda n: (n.box[0], n.box[1]), default=None)
    grid = min((n for n in shown if re.match(r"(?:chat list|search results)", n.name, re.I) and n.box[2] - n.box[0] > (0.8 * (view.search.box[2] - view.search.box[0]) if view.search else 150)),
               key=lambda n: n.box[0], default=None)
    if not view.search and (view.box or grid):  # it goes by another name today, but it is still the field above the list
        view.search = min((n for n in fields if beside(n) and (not grid or n.box[1] < grid.box[1] and n.box[0] < grid.box[2])), key=lambda n: n.box[1], default=None)
    if not (view.search or view.box):
        view.signed_out = any(SIGNED_OUT.search(n.name) for n in shown if n.kind in ("Text", "Button"))
        return view
    chat = min((n.box[0] for n in shown if n.role == "banner" or re.match(r"message list", n.name, re.I)), default=view.box.box[0] - 140 if view.box else 0)
    split = max(view.search.box[2], grid.box[2] if grid else 0) if view.search else grid.box[2] if grid else chat
    below = view.search.box[3] if view.search else grid.box[1] if grid else root.box[1]
    side, main = [n for n in shown if middle(n)[0] < split], [n for n in everything if middle(n)[0] > split]
    chips = {id(c) for n in side if FILTERS.fullmatch(n.name) for c in n.walk() if c.kind == "Button"}
    view.filters = {plain(re.sub(r"[\d+]+.*", "", n.name)): n for n in side if n.kind == "TabItem" or n.role == "tab" or id(n) in chips}

    # ---- the list of chats
    rows, inside = [], set()
    for n in (n for n in everything if n.role in LISTED and middle(n)[0] < split and id(n) not in inside):
        if n.box[1] >= below and written(n):
            rows += [n] * (not n.hidden and n.box[3] > n.box[1])
            inside.update(id(c) for c in n.walk())
    if grid:  # a long line in a row that is further down reaches far into the other half
        listed = {id(c) for c in grid.walk()}
        main = [n for n in main if id(n) not in listed]
    inside.update(id(c) for n in side if n.kind in ("TabItem", "Button", *FIELDS) for c in n.walk())  # "Groups" above the list isn't a heading in it
    titles = [(n.box[1], n.name.strip()) for n in side if n.kind == "Text" and id(n) not in inside and n.box[1] >= below]
    view.nothing = any(NOTHING.fullmatch(t) for _, t in titles)
    view.found = view.nothing or any(t.lower() in SECTIONS for _, t in titles) or bool(grid and grid.name.lower().startswith("search"))
    view.buttons = [n for n in shown if n.kind == "Button" and n.name]
    view.offline = any(OFFLINE.fullmatch(t) for _, t in titles)
    for n in sorted(rows, key=lambda n: n.box[1]):
        pieces, count = written(n), None
        for c in n.walk():  # "2 unread messages" is told by the green number, or comes first in the row, where nobody sees it
            if (c.kind != "Text" and c.role not in LISTED or pieces and c is pieces[0]) and (m := UNREAD.fullmatch(c.name.strip())):
                count, pieces = m, [p for p in pieces if p is not c]
                break
        when = min((p for p in pieces if TIME.fullmatch(p.name.strip()) and any(o.box[0] < p.box[0] for o in pieces)), key=lambda p: p.box[1], default=None)
        found = lines([p for p in pieces if p is not when])
        named = [t for t, _ in found]
        if not named:
            continue
        high = [max((p.box[3] - p.box[1] for p in pieces if p.kind == "Text" and b[1] <= p.center[1] <= b[3]), default=0) for _, b in found[:2]]
        of = named.pop(0) if len(high) == 2 and high[1] > 1.09 * high[0] > 0 else ""  # a group of a community: its own name comes below, larger
        n.box = (*n.box[:3], min(n.box[3], root.box[3])) if root.box[3] > n.box[1] else n.box  # the half of the last row that can be clicked
        above = [t for y, t in titles if y < n.box[1] and t.lower() in SECTIONS]
        view.chats.append(Chat(named[0], int(count[1] or -1) if count else 0, " ".join(t for t in named[1:] if not re.fullmatch(r"\d+", t)),
                               when.name.strip() if when else "", above[-1].lower() if above else "", of,
                               any(re.search(r"\bmuted\b", c.name, re.I) for c in n.walk() if c.kind != "Text" and c.role != n.role), n))

    # ---- the chat that is open
    if not view.box:
        return view
    view.draft = said_in(view.box)
    talk = [n for n in main if n.role == "row" or n.kind == "DataItem" and n.role != "gridcell"]
    top = min((n.box[1] for n in main if re.match(r"message list", n.name, re.I)), default=min((n.box[1] for n in talk), default=view.box.box[1]))
    head = [c for n in main if n.role == "banner" for c in n.walk() if c.kind == "Text" and not c.hidden] or [
        n for n in main if not n.hidden and n.kind == "Text" and n.box[3] <= top + 2 and n.box[1] >= root.box[1]]
    of, header = BOX_OF.fullmatch(view.box.name), lines([n for n in head if not n.children])
    view.open = of[1] if of else next((t for t, _ in header), "")
    line = next((n.box[1] for n in main if n.kind == "Text" and NEW_LINE.fullmatch(n.name.strip())), None)
    for n in sorted(talk, key=lambda n: n.box[1]):
        quoted = {id(c) for q in n.walk() if BESIDES.match(q.name) and q.kind != "Text" for c in q.walk()}
        pieces = [c for c in n.walk() if id(c) not in quoted]
        who = next((c.name.strip().rstrip(":") for c in pieces if c.kind != "Text" and c.name.strip().endswith(":") and len(c.name) < 60), "")
        words = [t for t, _ in lines([c for c in written(n) if id(c) not in quoted])]
        things = [NOT_WORDS[k] for c in pieces if c.kind != "Text" and (k := c.name.strip().lower()) in NOT_WORDS and NOT_WORDS[k]]
        when = ""
        if words and (m := ENDS_WITH_TIME.fullmatch(words[-1])) and any(c.name.strip() == m[2] for c in pieces):  # it may be on the same line as a short text
            words[-1:], when = [m[1]] if m[1] else [], m[2]
        state = next((m[1].lower() for c in pieces if c.kind != "Text" and (m := STATES.fullmatch(c.name))), "")
        text = " ".join(t for t in words if t.rstrip(":") != who and not (things and re.fullmatch(r"[\W\d]+", t)))
        mine = who.lower() == "you" or not who and bool(state)
        if not text and not things and (who or when):  # a map, a contact, or whatever else has no words
            opens = next((c.name.strip()[5:] for c in pieces if re.match(r"open \w", c.name, re.I)), "")
            things = [f"something without text{f', to open: {opens[:60]}' if opens else ''}"]
        if text or things:
            view.messages.append(Message("you" if mine else who or view.open, " ".join([*(f"[{t}]" for t in dict.fromkeys(things)), text]).strip(), when, state,
                                         line is not None and n.box[1] > line and not mine))
    return view


def same_text(one: str, other: str) -> bool:
    """WhatsApp makes pictures out of some signs, such as :)"""
    one, other = ("".join(re.findall(r"\w", t.casefold())) for t in (one, other))
    return one == other or min(len(one), len(other)) > 12 and SequenceMatcher(None, one, other).ratio() > 0.95


# ---- names -----------------------------------------------------------------------
TOGETHER = re.compile(r"&|\+|\b(?:and|group|family|team|chat|club|trip|party|class|project|birthday|working|gang|squad)\b", re.I)


def words(name: str) -> list[str]:
    return re.findall(r"\w+(?:['’]\w+)*", name.casefold())


def fitting(said: str, names: list[str]) -> list[str]:
    """The chats that this name can mean, going by whole words."""
    want, names = words(said), list(dict.fromkeys(names))
    begins = [n for n in names if want and words(n)[:len(want)] == want]
    exact = [n for n in begins if words(n) == want]
    if exact and all(TOGETHER.search(n) for n in begins if n not in exact):  # "Mum" isn't "Mum & Dad"
        return exact
    return begins or [n for n in names if want and all(w in words(n) for w in want)]


def close_to(said: str, names: list[str], least: float = 0.45) -> list[tuple[float, str]]:
    """Chats whose name sounds a bit like it, the closest first."""
    want = "".join(words(said))

    def alike(name: str) -> float:
        parts = words(name)
        return max((SequenceMatcher(None, want, "".join(parts[:n])).ratio() for n in range(1, len(parts) + 1)), default=0.0)
    return sorted(((round(alike(n), 2), n) for n in dict.fromkeys(names) if alike(n) >= least), reverse=True)
