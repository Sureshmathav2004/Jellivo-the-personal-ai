"""A big job: you tell the assistant all of it at once. It says back what it has understood, does nothing before your yes, then does the whole job on
its own, step by step, and tells you what is done and what isn't. A job that was stopped is kept, also when the laptop is turned off."""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from .messages import NO, YES

LONGEST_SECONDS = 3600  # for one job. Other requests get 20 minutes
IDLE = 2  # so many times in a row it may stop without getting any further, until you hear that it's stuck
MORE_SECONDS = 20  # so long after your last words it asks whether that was all
TELL_SECONDS = 120  # so long it waits for you to begin
FRESH_SECONDS = 1800  # so long after it has stopped, what you say may be about the job
LONG_SECONDS = 60  # after a job that took longer, your iPhone gets a message too
MOST_ALOUD = 6  # a longer plan is shown, not read out
OPEN, DONE, FAILED, SKIPPED, WAITS = "open", "done", "failed", "skipped", "waits"
# While the plan waits for your yes, only these are allowed: they change nothing.
LOOKING = {"research", "read_sheet", "look_at_screen", "find_files", "selected_files", "open_apps", "laptop_status", "recall", "reminders", "weather", "brief", "watches", "project_changes",
           "remember", "forget", "note_mistake", "not_me", "claude_limit"}

_HELLO = r"(?:(?:ok(?:ay)?|so|now|well|right|please|listen(?: carefully| up| to me)?|hey|jellivo|nova|and|this time|today)\W+)*"
_BIG = r"(?:really|very|quite|pretty|new|big|bigger|large|huge|long|longer|serious|important|major|complex|complicated|difficult|hard|whole|special|full|proper|next)"
_THING = r"(?:task|job|work|project|assignment|mission)s?"
_WITH = r"(?:\W+(?:to do|now|with\W+(?:\w+\W+){0,3}?instructions?))*"
_WILL = r"(?:i(?:['’]?m| am|['’]?ll|['’]?d| will)?|we(?:['’]?re| are|['’]?ll| will)?)\W+(?:just\W+)?(?:(?:going to|gonna|gunna|about to|will|want to|wanna|would like to|like to|need to|have to|have got to|have|got)\W+)?(?:to\W+)?"
_ANNOUNCED = re.compile(
    rf"\W*{_HELLO}(?:"
    rf"{_WILL}(?:give|giving|tell|explain|assign|hand)\W+(?:(?:to\W+)?you\W+)?(?:about\W+)?(?:an?|one|some|the|another|my|this|your)?\W*(?:{_BIG}\W+(?:and\W+)?)*{_THING}(?:\W+(?:for|to) you)?{_WITH}"
    rf"|(?:i(?:['’]ve| have)?(?: got)?|we have|here(?:['’]s| is| comes)|there(?:['’]s| is))\W+(?:an?|one|some|the|another|my|your)\W+(?:(?:{_BIG}\W+(?:and\W+)?)+{_THING}(?:\W+for you)?|{_THING}\W+for you){_WITH}"
    rf"|(?:new\W+)?(?:big|serious|long)\W+{_THING}(?: for you)?{_WITH}"
    rf")(?:\W+(?:please|ok(?:ay)?|ready|jellivo|nova|so|listen(?: carefully| up)?|are you ready|here (?:it is|you go|we go)|it is|this is it)\b)*(?=(?P<ends>[\s.,:;!?…-]*))", re.I)
_ALL = (r"(?:(?:and|so|ok(?:ay)?|now|right|well)\W+)*(?:(?:that(?:['’]?s| is| was| will be| would be)|this is|it(?:['’]?s| is))\W+(?:it|all|everything|the end|the (?:whole |full )?(?:task|job|thing))(?:\W+(?:for now|from me|i want|i need|you need(?: to know)?))?"
        r"|(?:i(?:['’]?m| am)\W+)?(?:done|finished)|nothing (?:else|more)|no more|you can (?:start|begin|go ahead)(?: now)?|(?:now )?(?:start|begin|go ahead)(?: now)?)(?:\W+(?:jellivo|nova|thanks|thank you|please|now))*")
_FINISHED = re.compile(rf"\W*{_ALL}\W*", re.I)
_AND_FINISHED = re.compile(rf"(?:^|[.,;!?]\s*|\s+)(?:(?:and|so|ok(?:ay)?)\W+)*(?:that['’]?s|that is|that was)\W+(?:it|all|everything)(?:\W+(?:for now|from me))?(?:\W+(?:jellivo|nova|thanks|thank you|please))*\W*$", re.I)
_START = r"(?:start|begin|go|go on|go for it|proceed|please|now|please do|perfect|exactly|right|correct|great|good|absolutely|definitely|of course|that['’]?s (?:it|what i want|what i meant)|start (?:it|the (?:job|task)|now)|you can (?:start|begin|go ahead)|sounds (?:good|right|great|perfect)|looks (?:good|right|great|perfect)|all (?:good|right)|alright|fine|yes i do)"
_AGREED = re.compile(rf"\W*(?:(?:jellivo|nova|yes|yeah|yep|yup|ok|okay|sure|correct|(?:that['’]?s )?(?:right|good|fine|perfect)|go ahead|do it|{_START}|thanks|thank you)\W*)+", re.I)
_LATER = re.compile(r"\W*(?:(?:no|ok(?:ay)?|jellivo|nova|please|yes|but)\W+)*(?:not (?:now|yet|right now|today)|later(?: on)?|(?:do (?:it|that) )?(?:tonight|tomorrow|later)|wait(?: with (?:it|that))?|hold (?:on|it|that)|keep it(?: for later)?)(?:\W+(?:please|thanks|jellivo|nova))*\W*", re.I)
_REFUSED = re.compile(r"\W*(?:(?:no|jellivo|nova|please|ok(?:ay)?)\W+)*(?:no|(?:don['’]?t|do not)(?: (?:do|start|begin))?(?: (?:it|that|this|the (?:job|task)))?|drop (?:it|that|the (?:job|task))|forget (?:it|that|about it|the (?:job|task))|never ?mind)(?:\W+(?:please|thanks|thank you|jellivo|nova))*\W*", re.I)
_GO_ON = re.compile(r"\W*(?:(?:ok(?:ay)?|jellivo|nova|please|now|yes|and|can you|could you|you can)\W+)*(?:(?:go|carry|move) on|continue|carry on|resume|start|begin|do|finish|proceed|try)(?: with| again with)?\W+(?:the|that|this|my|your)\W+"
                    r"(?:(?:big|last|old|same|other|rest of the|whole|open|stopped)\W+)*(?:task|job|work|steps?|rest)(?:\W+(?:again|now|please|thanks))*\W*", re.I)
_FORGET = re.compile(r"\W*(?:(?:ok(?:ay)?|jellivo|nova|please|no)\W+)*(?:forget|drop|cancel|delete|remove|stop)(?: about)?\W+(?:the|that|this|my)\W+(?:(?:big|last|old|whole|open|stopped)\W+)*(?:task|job|work)(?:\W+(?:please|thanks))*\W*", re.I)
_BARE_GO_ON = re.compile(r"\W*(?:(?:ok(?:ay)?|jellivo|nova|please|now|yes)\W+)*(?:continue|go on|carry on|resume|proceed)(?:\W+(?:please|now|jellivo|nova))*\W*", re.I)

_DOING = ("search|find|look|google|research|write|type|draft|create|make|do|build|save|open|send|compare|summari[sz]e|collect|gather|download|put|copy|paste|move|rename|convert|translate|check|read|go|print|"
          "export|attach|email|upload|draw|install|fix|update|add|delete|remove|list|rank|sort|calculate|work out|fill|call it|name it|include|explain|analy[sz]e|plan|prepare|record|share|choose|pick|note")
_STEP = re.compile(rf"(?:^|[.,;:!?]\s*|\b(?:please|you|to|and|then|also|next|finally|after that|afterwards|first|now|it|that|in the end)\s+)(?:{_DOING})\b", re.I)
_REPORT = re.compile(r"\b(?:report|essay|article|presentation|research|comparison|study|paper|assignment|dissertation|review|overview|analysis|documentation|business plan)\b", re.I)
_MAKING = re.compile(r"\b(?:write|type|draft|create|make|build|compare|summari[sz]e|research|collect|gather|convert|translate|fill|fix|prepare|analy[sz]e|report|list|rank|calculate)\b", re.I)
# What you want to be told, or to have passed on to somebody, is one thing, however many parts it has.
_ONE_THING = re.compile(r"\bremind(?:er)?\b|\b(?:write|text|reply|answer|say|message|tell)\s+(?:to\s+)?(?!(?:me|it|a|an|the|down|in|up)\b)[\w']+\s+(?:that|to|if|whether|about|saying)\b", re.I)


def announced(text: str) -> str | None:
    """What you say after "I'm going to give you a big task", or None if you don't announce one."""
    if not (m := _ANNOUNCED.match(text)):
        return None
    rest = text[m.end("ends"):].strip()
    return rest if not rest or m["ends"].strip() or _STEP.match(rest) else None  # "I have a big project in my folder" announces nothing


def big(text: str) -> bool:
    """Whether this is a whole job, so that a misunderstanding would cost you a lot of time."""
    parts = len(_STEP.findall(text))
    return not _ONE_THING.search(text) and (parts >= 4 and bool(_MAKING.search(text)) or parts >= 3 and bool(_REPORT.search(text)))


AGREE = {
    "name": "agree_job",
    "description": "For a big job: several parts that take more than about two minutes, such as sorting many things, or research and then a mail about it. Finding something out and writing it up is research alone, which needs no agreement. Say here what you have understood, before you do anything. The program shows it, "
                   "reads it out and asks for their yes. Until then you can only look. When they change something, call it again with the whole plan as it is then. Not for everyday requests of one to three steps.",
    "inputSchema": {"type": "object", "properties": {
        "goal": {"type": "string", "description": "What they get in the end, in one short phrase with the names they gave, such as “a report on electric cars, saved as Cars in Documents”"},
        "steps": {"type": "array", "items": {"type": "string"}, "description": "Two to ten steps in the order in which you do them. Each is short and goes on after the words “I'll”: “search for the best electric cars of this year”. "
                                                                               "Everything they asked for is in one of them. No steps for checking or for telling them"},
        "guesses": {"type": "array", "items": {"type": "string"}, "description": "What they didn't say and you decided, or a word you may have misheard, each as a short sentence they can correct: “I take MS as Microsoft Word.” At most three, only what matters"},
        "question": {"type": "string", "description": "Only if something is missing that nobody could guess, such as a person or a file: one short question. Then they answer it before they agree"},
        "done_when": {"type": "string", "description": "How you can see in the end that all of it is right"},
        "aside": {"type": "boolean", "description": "Only this, and nothing else: they want something other than the job now. It is kept, and you can act again"}},
        "required": []}}
STEP = {
    "name": "job_step",
    "description": "For the big job that they agreed to: mark a step as soon as it is settled. You get the next one back.",
    "inputSchema": {"type": "object", "properties": {
        "number": {"type": "integer", "description": "Which step"},
        "state": {"type": "string", "enum": [DONE, FAILED, SKIPPED, WAITS], "description": "done: you have seen that it worked. failed: you tried two ways. skipped: not needed any more. waits: only they can do what is missing, such as signing in or saying “send it”"},
        "note": {"type": "string", "description": "In a few words for them. done: what shows it, such as the name of the file. failed or skipped: why. waits: what they have to do"}},
        "required": ["number", "state", "note"]}}

PLAN = ("\n[This is a big job. If the screen or my files matter for it, look first. Then call agree_job with everything I asked for, and do nothing of the job before my yes. But if all of it is finding something out and writing it up, call research at once instead, with everything I said, and no agree_job.]")
SHOWN = {"result": "They hear and see it now, and are asked. Say nothing more. Stop here."}
KEPT = {"result": "The job is kept for later. Now do what they want instead."}
NOT_YET = {"result": "not done", "first": "the job isn't agreed yet. Until their yes you can only look. Call agree_job with the plan. If they want something other than the job now, call it with aside only"}
CHANGED = ("\n[Your plan for the job “{goal}” waits for my yes, and this wasn't it. If I change or add something, or answer your question, call agree_job again with the whole plan. If I only ask something, answer it. "
           "If I want something else done first, call agree_job with aside only, and then do it.]")
START = """[Yes, I agree to the job. Now do all of it on your own, without asking whether to go on. In my words it was: “{asked}”
What you said you'd do: {goal}.
{steps}
{done_when}Rules:
- Go through the steps in this order. After each one see that it really worked, and then call job_step. Say nothing between the steps.
- If something doesn't work, try another way before you mark it as failed. Then go on with the steps that are still possible.
- If I'm needed for something, mark that step as waits and do everything else first. Sending, deleting for good, paying and pushing still need my own yes for each.
- When no step is open any more, look once more whether the whole result is right, and put right what isn't. Then tell me in at most three sentences what I have now and where it is, and honestly what didn't work and why.]"""
RESUME = """[Go on with the job. It isn't finished: these steps are still open. What is marked as done is done, so don't do it again, but look first how things stand on the screen now.
In my words it was: “{asked}”
{goal}.
{steps}
{done_when}The same rules as before: do it on your own, step by step, call job_step after each one, try another way when something doesn't work, and tell me at the end in at most three sentences what I have now, and what didn't work.]"""
NUDGE = """[You have stopped, but these steps of the job are still open:
{steps}
Go on with them now, on your own. If one really can't be done, mark it as failed and say why. If you need me for it, mark it as waits.]"""
GOING_ON = ("\n[The job “{goal}” isn't finished. Open:\n{steps}\nIf this has to do with it, go on with the job now, on your own, and call job_step for each step. If not, do only what I say here.]")


@dataclass
class Job:
    asked: str
    goal: str
    steps: list[dict]  # what: text, state, note
    guesses: list[str] = field(default_factory=list)
    question: str = ""
    done_when: str = ""
    state: str = "asks"  # asks for your yes, aside: kept for later, runs, stopped, over
    began: float = 0.0
    changed: float = 0.0

    def listed(self, only_open: bool = False) -> str:
        return "\n".join(f"{n}. {s['what']}" + (f" ({s['state']}: {s['note']})" if s["state"] != OPEN else "") for n, s in enumerate(self.steps, 1)
                         if not only_open or s["state"] in (OPEN, WAITS))


def _sentence(text: str) -> str:
    text = " ".join(str(text).split()).strip(" ,;")
    return text if text[-1:] in ".!?…" else text + "."


def _phrase(text: str) -> str:
    text = re.sub(r"^(?:\d+[.)]\s*|(?:then|i(?:['’]ll| will)|and)\s+)+", "", " ".join(str(text).split()), flags=re.I).strip(" .,;")
    return text if text[1:2].isupper() or text[:2] == "I " else text[:1].lower() + text[1:]


class BigJob:
    """The one big job there is, and how far it has come."""

    def __init__(self, folder: Path, show=lambda message: None):
        self.file, self.show = Path(folder) / "job.json", show
        self.telling: list[str] | None = None  # you are telling it what to do
        self.told = ""  # your words, until there is a plan
        self.planning = False  # this request is one, and Claude has to say first what it has understood
        self.now: Job | None = None
        self.warning: Callable[[], str] = lambda: ""  # what you should know before you say yes
        self.spent = ""  # how much of your Claude limit the last one took
        self.marks = 0
        try:
            saved = json.loads(self.file.read_text("utf-8"))
            self.now = Job(**saved)
            if self.now.state == "runs":
                self.now.state = "stopped"
        except (OSError, ValueError, TypeError):
            pass

    # ---- what you say ----------------------------------------------------------
    def listen(self) -> None:
        self.telling = []

    def hear(self, text: str, asked_whether_all: bool = False, typed: bool = False) -> str | None:
        """The next part of what you tell. When that was all, the whole of it comes back."""
        if _FINISHED.fullmatch(text) or asked_whether_all and YES.fullmatch(text):
            if not self.telling:
                return None
            whole, self.telling = " ".join(self.telling), None
            return whole
        rest = _AND_FINISHED.sub("", text)
        if rest.strip() and not (asked_whether_all and NO.fullmatch(text)):
            self.telling.append(_sentence(rest))
        if typed or rest != text and self.telling:
            whole, self.telling = " ".join(self.telling), None
            return whole
        return None

    @property
    def asks(self) -> bool:
        return self.now is not None and self.now.state == "asks"

    @property
    def runs(self) -> bool:
        return self.now is not None and self.now.state == "runs"

    @property
    def unfinished(self) -> bool:
        return self.now is not None and self.now.state in ("asks", "aside", "stopped", "runs")

    @property
    def closed(self) -> bool:
        """Whether Claude may only look for now."""
        return self.planning or self.asks

    def answer(self, text: str) -> str:
        """What your words mean for the plan: yes, no, later or something else. Also "go on" with a job that was stopped."""
        if self.asks:
            if self.now.question:  # a yes would only answer that
                return "no" if _REFUSED.fullmatch(text) and not re.fullmatch(r"\W*no\W*", text, re.I) else "later" if _LATER.fullmatch(text) else ""
            return "yes" if _AGREED.fullmatch(text) or _GO_ON.fullmatch(text) else "later" if _LATER.fullmatch(text) else "no" if _REFUSED.fullmatch(text) else ""
        if self.unfinished and (_GO_ON.fullmatch(text) or self.now.state == "stopped" and _BARE_GO_ON.fullmatch(text)):
            return "yes"
        return "no" if self.unfinished and _FORGET.fullmatch(text) else ""

    @property
    def fresh(self) -> bool:
        """Whether what you say now may well be about the job that isn't finished."""
        return self.now is not None and self.now.state in ("runs", "stopped") and (any(s["state"] == WAITS for s in self.now.steps) or time.time() - self.now.changed < FRESH_SECONDS)

    # ---- what Claude does ------------------------------------------------------
    def agree(self, args: dict) -> tuple[dict, str]:
        """The plan. Comes back: what Claude gets, and what you hear."""
        if args.get("aside"):
            self.planning = False
            if self.now and self.now.state == "asks":
                self._turn("aside")
            return KEPT, ""
        steps = [p for step in args.get("steps") or [] if (p := _phrase(step))]
        if not steps or not str(args.get("goal", "")).strip():
            return {"error": "give the goal and the steps"}, ""
        if self.runs:
            old = {s["what"]: s for s in self.now.steps}
            self.now.steps = [old.get(p) or {"what": p, "state": OPEN, "note": ""} for p in steps]
            self._turn("runs")
            return {"result": "The plan is changed. Go on"}, ""
        asked = self.told if self.planning or not self.asks else f"{self.now.asked} … {self.told}"
        self.now = Job(asked[:6000], _phrase(args["goal"]), [{"what": p, "state": OPEN, "note": ""} for p in steps[:12]],
                       [_sentence(g) for g in args.get("guesses") or [] if str(g).strip()][:3], str(args.get("question") or "").strip(), str(args.get("done_when") or "").strip())
        self.planning = False
        self._turn("asks")
        return SHOWN, self.aloud()

    def aloud(self) -> str:
        job, what = self.now, [s["what"] for s in self.now.steps]
        plan = f"I do that in {len(what)} steps. You can see them on the page." if len(what) > MOST_ALOUD else \
            f"I’ll {what[0]}." if len(what) == 1 else f"I’ll {', '.join(what[:-1])}, and then {what[-1]}."
        return " ".join([f"This is what I understood: {_sentence(job.goal)}", plan, *job.guesses, *[w for w in [self.warning()] if w], job.question or "Shall I start?"])

    def start(self) -> str:
        """You have said yes. What Claude gets."""
        job, fresh = self.now, self.now.state in ("asks", "aside")
        for step in job.steps:
            if step["state"] in (WAITS, FAILED) and not fresh:
                step.update(state=OPEN)
        job.question, job.began, self.spent = "", time.time(), ""
        self._turn("runs")
        return self.brief(fresh)

    def brief(self, fresh: bool = False) -> str:
        job = self.now
        done_when = f"It is right when: {_sentence(job.done_when)}\n" if job.done_when else ""
        return (START if fresh else RESUME).format(asked=job.asked, goal=job.goal, steps=job.listed(), done_when=done_when)

    def mark(self, args: dict) -> dict:
        if not self.now or self.now.state not in ("runs", "stopped"):
            return {"error": "there is no job that they agreed to"}
        steps, number = self.now.steps, int(args.get("number") or 0)
        if not 1 <= number <= len(steps) or args.get("state") not in (DONE, FAILED, SKIPPED, WAITS):
            return {"error": f"the steps go from 1 to {len(steps)}, and are done, failed, skipped or waits"}
        steps[number - 1].update(state=args["state"], note=" ".join(str(args.get("note") or "").split())[:200])
        self.marks += 1
        self._turn("runs")
        if left := [f"{n}. {s['what']}" for n, s in enumerate(steps, 1) if s["state"] == OPEN]:
            return {"result": "noted", "next": left[0], "open_after_that": len(left) - 1}
        return {"result": "noted. No step is open any more. Look once whether the whole result is right" + (f": {self.now.done_when}" if self.now.done_when else "") + ". Then tell them"}

    def left(self) -> str:
        """The open steps, if Claude has stopped too early."""
        if not self.runs or not any(s["state"] == OPEN for s in self.now.steps):
            return ""
        return "\n".join(f"{n}. {s['what']}" for n, s in enumerate(self.now.steps, 1) if s["state"] == OPEN)

    def rest(self) -> dict | None:
        """Claude has stopped working on it. If that was the end: what there is to say about it."""
        if not self.runs:
            return None
        states = [s["state"] for s in self.now.steps]
        missing = [s for s in self.now.steps if s["state"] not in (DONE, SKIPPED)]
        self._turn("stopped" if missing else "over")
        title = ("Your job is done" if not missing else "Your job needs you" if WAITS in states else "Your job is not quite done") + f": {self.now.goal}"
        note = " ".join(_sentence(f"{s['what'][:1].upper()}{s['what'][1:]}: {s['note'] or 'still open'}") for s in missing) or f"All {len(states)} steps are done."
        return {"title": title[:120], "note": note[:300], "took": time.time() - self.now.began}

    def halt(self) -> None:
        """You pressed stop."""
        self.telling, self.planning = None, False
        if self.runs:
            self._turn("stopped")
        elif self.asks:
            self.drop()

    def drop(self) -> None:
        self.now, self.planning = None, False
        self.file.unlink(missing_ok=True)
        self.show(self.card())

    def later(self) -> None:
        self._turn("aside")

    def _turn(self, state: str) -> None:
        self.now.state, self.now.changed = state, time.time()
        try:
            if state == "over":
                self.file.unlink(missing_ok=True)
            else:
                self.file.write_text(json.dumps(asdict(self.now), ensure_ascii=False), "utf-8")
        except OSError as error:
            print("job:", error)
        self.show(self.card())

    def card(self) -> dict:
        if not self.now:
            return {"t": "job", "state": ""}
        return {"t": "job", "state": self.now.state, "goal": self.now.goal, "steps": self.now.steps, "guesses": self.now.guesses, "question": self.now.question,
                "limit": self.warning() if self.asks else f"This took {self.spent}." if self.spent and self.now.state in ("over", "stopped") else ""}
