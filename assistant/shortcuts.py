"""The short way: web addresses that lead straight to the result, so that a job is one step instead of five, and the keys of the app in front.

Claude gets the keys of an app only when that app is in front, and only once in a conversation, so they cost next to nothing.
"""

from __future__ import annotations

import re
from urllib.parse import quote, quote_plus

SHOPS = {"GB": "co.uk", "DE": "de", "FR": "fr", "IT": "it", "ES": "es", "IN": "in", "CA": "ca", "JP": "co.jp", "NL": "nl", "PL": "pl", "SE": "se", "AU": "com.au", "BR": "com.br", "MX": "com.mx"}
EBAY = {"GB": "co.uk", "DE": "de", "FR": "fr", "IT": "it", "ES": "es", "CA": "ca", "AU": "com.au", "NL": "nl", "PL": "pl"}
SITES = {
    "google": "https://www.google.com/search?q={}", "youtube": "https://www.youtube.com/results?search_query={}", "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "amazon": "https://www.amazon.{amazon}/s?k={}", "ebay": "https://www.ebay.{ebay}/sch/i.html?_nkw={}", "google maps": "https://www.google.com/maps/search/?api=1&query={}",
    "maps": "https://www.google.com/maps/search/?api=1&query={}", "google images": "https://www.google.com/search?udm=2&q={}", "reddit": "https://www.reddit.com/search/?q={}",
    "github": "https://github.com/search?q={}", "gmail": "https://mail.google.com/mail/#search/{}", "google drive": "https://drive.google.com/drive/search?q={}", "netflix": "https://www.netflix.com/search?q={}",
    "linkedin": "https://www.linkedin.com/search/results/all/?keywords={}", "linkedin jobs": "https://www.linkedin.com/jobs/search/?keywords={}", "indeed": "https://{indeed}.indeed.com/jobs?q={}"}
JOBS = re.compile(r"(?:(?:search|look) for|find|show|get|search)(?: me| for)? (?:an? |some |the )?(?P<words>.+? (?:jobs?|internships?|roles?|vacanc(?:y|ies))(?: for \w+)?)(?: (?:in|near|around) (?P<place>.+?))? (?:on|in) (?P<site>linkedin|indeed)|"
                  r"(?:search|look)(?: on| in)? (?P<site2>linkedin|indeed) for (?:an? |some )?(?P<words2>.+? (?:jobs?|internships?|roles?|vacanc(?:y|ies))(?: for \w+)?)(?: (?:in|near|around) (?P<place2>.+))?")
_site = "|".join(sorted(map(re.escape, SITES), key=len, reverse=True))
MORE = re.compile(r"\b(?:then|and (?:then|open|click|play|show|tell|draw|find|download|save|send|write|put|copy|read|close|buy|order|add|compare|make|give|take|sum))\b")  # more than one thing
_THIS = {"it", "this", "that", "them", "one", "something", "him", "her"}
SEARCH = [re.compile(p) for p in (
    rf"(?:search|look|check) (?:on |in )?(?P<site>{_site}) for (?P<words>.+)", rf"(?:search for|look for|look up|find|search|show me|get me) (?P<words>.+?) (?:on|in|at) (?P<site>{_site})", r"(?P<site>wikipedia) (?P<words>.+)")]
PLAIN = re.compile(r"(?:search|look(?= (?:on )?(?:the (?:web|internet)|online)))(?: (?:on |in )?(?:the (?:web|internet)|online))? for (?P<words>.+)")  # "look for the end" is something in the window
VAGUE = _THIS | {"a job", "jobs", "my keys", "my phone", "the file", "a file", "files"}
STOP = re.compile(r"(?:please )?(?:stop|cancel|end|forget)(?: about)? (?:the |that |your |my )?(?:background )?(?:research|looking into (?:it|that))")
OWN = re.compile(r"\b(?:my|last|latest|new|newest|unread|recent|today|yesterday|from|about|the)\b")  # "the last mail from Sam" has to be looked up, not searched for
MAPS = [(re.compile(p), kind) for p, kind in (
    (r"(?:(?:show|give|get)(?: me)? |open )?(?:the )?(?:directions|way|route) (?:from (?P<start>.+?) )?to (?P<to>.+)", "dir"),
    (r"how (?:do|can) i (?:get|drive|walk) (?:from (?P<start>.+?) )?to (?P<to>.+)", "dir"),
    (r"(?:show(?: me)?|find|open) (?P<to>.+?) on (?:the |a )?(?:google )?maps?", "search"),
    (r"(?:(?:show|find|get)(?: me)?|search for|look for|are there any|is there an?) (?P<to>.+? (?:near me|nearby|near here|around here|close to me))", "search"))]
# "How do I get to the settings" is no journey, "the way to make bread" neither, and where "home" is only they know.
NO_PLACE = re.compile(r"(?:the |my )?(?:next|previous|first|last|top|bottom|start|end|settings?|page|menu|sleep|bed|home|work|school|there|here|do|be|make|get|know|see|use|become|understand|say|write|have|stop|go|fix|open)\b|my\b|.*\b(?:page|website|settings|file|folder|app|level|button)$")
NEW = {"doc": "https://docs.new", "document": "https://docs.new", "sheet": "https://sheets.new", "spreadsheet": "https://sheets.new", "slides": "https://slides.new", "presentation": "https://slides.new", "form": "https://forms.new"}
FRESH = re.compile(r"(?:(?:open|create|make|start) )?(?:me )?(?:a )?(?:new |blank )*google (?P<kind>docs?|documents?|sheets?|spreadsheets?|slides|presentations?|forms?)")


def country() -> str:
    from .pc import country

    return country()


def on(site: str, words: str) -> str:
    there = SITES[site]
    return there.replace("{amazon}", SHOPS.get(where := country(), "com")).replace("{ebay}", EBAY.get(where, "com")).replace("{indeed}", {"GB": "uk", "US": "www"}.get(where, where.lower() if len(where or "") == 2 else "www")).format((quote if "#" in there else quote_plus)(words))


def fresh(said: str) -> str | None:
    """A new document from Google. "Open Google Docs" is only the page with the old ones."""
    if (new := FRESH.fullmatch(said)) and "new" in said.split() + ["new"] * said.startswith(("create", "make", "start")):
        return NEW.get(new["kind"]) or NEW.get(new["kind"].rstrip("s"))
    return None


def address(said: str) -> str | None:
    """Where "find a phone charger on Amazon" or "directions to Leeds station" leads. Nothing for all else."""
    if MORE.search(said):
        return None
    for pattern, kind in MAPS:
        if (found := pattern.fullmatch(said)) and found["to"] not in _THIS and not NO_PLACE.match(found["to"]):
            if kind == "search":
                return on("maps", found["to"])
            start = found["start"] if "start" in found.re.groupindex else None
            return f"https://www.google.com/maps/dir/?api=1&destination={quote_plus(found['to'])}" + (f"&origin={quote_plus(start)}" if start and start != "here" else "")
    if (found := JOBS.fullmatch(said)) and OWN.search(found["words"] or found["words2"]) is None:
        site, place = found["site"] or found["site2"], found["place"] or found["place2"]
        words = re.sub(r" (?:jobs?|vacanc(?:y|ies))(?: for (\w+))?$", lambda m: f" {m[1]}" if m[1] else "", found["words"] or found["words2"])
        return on("linkedin jobs" if site == "linkedin" else site, words) + (f"&{'location' if site == 'linkedin' else 'l'}={quote_plus(place)}" if place else "")
    for pattern in SEARCH:
        if (found := pattern.fullmatch(said)) and found["words"] not in _THIS:
            return None if found["site"] in ("gmail", "google drive", "github") and OWN.search(found["words"]) else on(found["site"], found["words"])
    return None


# "Search for jazz" on YouTube is meant there. The end of the title says where they are.
HERE = {"youtube": r"(?:^|- |\) )YouTube(?= [-–—] |$)", "amazon": r"\bAmazon\.", "ebay": r"\beBay\b", "wikipedia": r"- Wikipedia\b", "reddit": r"\bReddit\b", "google maps": r"(?:^|- )Google Maps\b", "netflix": r"\bNetflix\b", "gmail": r"- Gmail\b", "google drive": r"- Google Drive\b", "linkedin": r"\bLinkedIn\b", "indeed": r"\bIndeed\b"}


def search_from(title: str, words: str) -> str:
    return on(next((site for site, sign in HERE.items() if re.search(sign, title)), "google"), words)


# ---- what Claude gets when this is in front ------------------------------------------
STRAIGHT = """Straight there, instead of clicking through pages: one open_url with everything in it. Gmail, a new mail: mail.google.com/mail/?view=cm&to=…&su=…&body=…, a search: mail.google.com/mail/#search/…. \
Google Calendar, a new event: calendar.google.com/calendar/render?action=TEMPLATE&text=…&dates=20260131T150000/20260131T160000. A way: google.com/maps/dir/?api=1&origin=…&destination=…. Most shops and sites have an address for a search too."""
KEYS = [
    (r"- Gmail\b|\bGmail\b", "Gmail", "a mail that is open: reply, archive and delete are buttons in the list, use their numbers. A new mail and a search: the addresses above. Ctrl+Enter sends (only when they want that)"),
    (HERE["youtube"], "YouTube", "k pause, f full screen, m mute, j and l ten seconds, shift+n next, c subtitles, 0 to the beginning, shift+. and shift+, speed. Click no box first"),
    (r"- Google (?:Docs|Slides)\b", "Google Docs", "ctrl+f find, ctrl+h replace, ctrl+alt+1 to 3 heading, ctrl+alt+0 plain text, ctrl+shift+8 list, ctrl+k link, alt+/ any menu by its name, such as download"),
    (r"- Google Sheets\b", "Google Sheets", "ctrl+j or F5 goes to a cell, type =SUM(B2:B5) and enter, ctrl+shift+v only the values, alt+/ any menu by its name"),
    (r"- (?:Microsoft )?Word\b", "Word", "ctrl+h replace, ctrl+home the beginning, ctrl+end the end, f12 save as, ctrl+b i u, ctrl+alt+1 to 3 heading, ctrl+shift+l list, ctrl+e centred, ctrl+enter new page, alt+q any command by its name"),
    (r"- (?:Microsoft )?Excel\b", "Excel", "for reading, writing and colouring cells read_sheet and change_sheet are far quicker. Else f5 goes to a cell, alt+= the sum, ctrl+t table, ctrl+shift+l filter, ctrl+1 format of the cell, f12 save as, alt+f1 chart, ctrl+; today, alt+q any command by its name. Several cells: type, tab, type, enter"),
    (r"- (?:Microsoft )?PowerPoint\b", "PowerPoint", "ctrl+m new slide, ctrl+d copy of it, f5 present, f12 save as, alt+q any command by its name"),
    (r"- (?:File Explorer|Datei-Explorer)\b", "File Explorer", "alt+d the path, ctrl+shift+n new folder, f2 rename, alt+up the folder above, ctrl+f search, alt+enter properties. arrange_files is quicker for moving and renaming"),
    (r"^Spotify\b", "Spotify", "ctrl+k search, enter plays the first, space pause, ctrl+right next, ctrl+left previous, ctrl+s shuffle"),
    (r"Visual Studio Code\b", "Visual Studio Code", "ctrl+p file, ctrl+shift+p any command by its name, ctrl+shift+f search everywhere, ctrl+` terminal, ctrl+g line, ctrl+shift+h replace everywhere"),
    (r"\bOutlook\b", "Outlook", "ctrl+n new, ctrl+r reply, ctrl+shift+r to all, ctrl+f forward, ctrl+e search, ctrl+1 mail, ctrl+2 calendar"),
]


def keys_for(title: str, told: set[str]) -> str:
    """The keys of the app in front, the first time that it is in front in a conversation."""
    for sign, app, keys in KEYS:
        if re.search(sign, title):
            if app in told:
                return ""
            told.add(app)
            return f"\n[Keys in {app}: {keys}. One press_keys is quicker and surer than clicks]"
    return ""
