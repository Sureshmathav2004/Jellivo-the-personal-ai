"""What counts as an instruction. The microphone hears more than that: "oh nice", half a word, somebody's name, the end of another talk.
None of it is worth starting Claude for, let alone a drawing, so it is left alone, and the window shows what was left. Said once more, it counts."""

from __future__ import annotations

import re

POLITE = re.compile(r"^(?:(?:hey|ok|okay|and|just|now|please|can you|could you|would you)\s+)+|(?:\s+(?:please|now|for me|thanks|thank you))+$")
QUICK = re.compile(r"\s+(?:quick|quickly|fast|real quick)$")

AGAIN_SECONDS = 15  # the same words once more within this time are meant for the assistant
QUESTION_SECONDS = 90  # after a question of the assistant's own, everything can be the answer
_CHAT = ("ok|okay|yeah|yes|yep|yup|ya|oh|ah|aha|wow|nice|good|great|cool|perfect|super|awesome|amazing|lovely|beautiful|fine|right|alright|all right|well|so|very|really|hello|hi|hey|bye|hmm+|mm+|"
         "um+|uh+|thanks|thank you|thank you so much|got it|i see|that's|it's|that is|it is|working|sure|exactly|interesting|haha|lol|bro|man|buddy|just|wait|(?:can you |please )?(?:hold|hang) on|sorry|excuse me|actually|then|now|please")
CHAT = re.compile(rf"(?:(?:{_CHAT})(?:\s+|$))+", re.I)
# With one of these, even two words can be an instruction, or the rest of one.
MEANT = re.compile(r"\b(?:open|close|quit|exit|start|launch|run|go|goto|show|hide|click|press|tap|hit|type|write|draw|paint|sketch|make|create|add|delete|remove|clear|erase|discard|save|send|reply|answer|call|"
                   r"read|find|search|look|google|play|pause|resume|continue|skip|turn|set|put|take|move|drag|drop|copy|paste|cut|select|choose|pick|use|try|check|tell|say|explain|translate|sum|summari[sz]e|"
                   r"scroll|zoom|minimi[sz]e|maximi[sz]e|switch|change|rename|share|download|upload|install|print|book|order|buy|remind|remember|forget|learn|watch|listen|stop|cancel|wait|undo|redo|reload|refresh|"
                   r"restart|shut|lock|log|sign|join|leave|mute|unmute|record|dictate|fix|help|finish|hurry|repeat|keep|give|get|bring|fill|enter|submit|accept|decline|allow|commit|push|pull|merge|test|build|code|"
                   r"hear|box|field|new line|full stop|comma|question mark|paragraph|what|what's|who|who's|when|where|where's|why|how|how's|which|whose|is|are|was|were|do|does|did|can|could|will|would|should|have|has|"
                   r"no|nope|not|don't|wrong|instead|again|more|less|bigger|smaller|louder|quieter|faster|slower|higher|lower|brighter|darker|longer|shorter|next|previous|back|forward|up|down|left|"
                   r"one|two|three|four|five|six|seven|eight|nine|ten|first|second|third|last|other|another|both|all|none|everything|this|that|it|them|these|those|him|her|"
                   r"weather|news|time|date|battery|emails?|mails?|messages?|calendar|reminders?|timer|alarm|volume|brightness|settings|notifications?|download|wi-?fi|bluetooth|"
                   r"red|blue|green|yellow|black|white|orange|purple|pink|brown|gr[ae]y)\b|\d", re.I)
# These need something to be done to, so on their own they are only the beginning of a sentence.
BARE = re.compile(r"(?:open|close|start|launch|run|go|show|click|press|type|write|draw|make|create|add|find|search|look|turn|set|put|move|change|use|try|tell|say|give|get|is|are|was|were|do|does|did|can|could|will|"
                  r"would|should|have|has|it|this|that|these|those|one|all|left|date|her|him|them|what|when|who|which)", re.I)
# While it is busy with something else, this puts an end to that. "And make it red" doesn't.
INSTEAD = re.compile(r"\W*(?:(?:oh|ok|okay|hey|please|sorry)\W+)*(?:no\b|nope\b|don['’]?t\b|do not\b|not (?:that|this|there|like)\b|wrong\b|wait\b(?!\s+(?:for|until))|actually\b|instead\b|(?:just |can you )?(?:hold|hang) on\b|forget (?:it|that|about)\b|"
                     r"never ?mind\b|leave (?:it|that)\b|stop\b|cancel\b|i (?:said|meant|didn['’]?t (?:say|ask|mean|want))\b|that['’]?s not\b)|.*\binstead\W*$", re.I | re.S)
DRAWN = re.compile(r"\b(?:draw\w*|drew|paint\w*|sketch\w*|pictures?|photos?|images?|pics?|copy|copie[ds]|illustrat\w*|doodle\w*|art\w*|logos?|design\w*|colou?r\w*|cartoons?|portraits?)\b", re.I)
HOW_FAR = re.compile(r"(?:and |so )?(?:(?:is|are) (?:it|you|the (?:drawing|picture|painting)|that) (?:done|finished|ready|complete|over|still (?:drawing|going|working))(?: yet)?|(?:are )?you done(?: yet)?|done yet|"
                     r"how (?:far|long|much)(?: .*)?|what are you (?:doing|drawing|painting|making|working on)(?: .*)?|what(?:'s| is) (?:happening|going on|this|that|it)|(?:are you |still )?(?:drawing|working)|"
                     r"what(?:'s| is) (?:the )?(?:status|progress))", re.I)
UNSAVED = re.compile(r"\b(?:without saving|(?:don['’]?t|do not|not|never|no need to|nothing to|didn['’]?t|not going) (?:want to |to |have to |need to )?(?:be )?sav(?:e|ed|ing)|discard|unsaved|throw (?:it|that|them) away)\b", re.I)
# Then a long answer is what you want.
AT_LENGTH = re.compile(r"\b(?:explain|describe|summari[sz]e|sum up|read|tell me (?:about|more|a|the|all|everything)|why|how (?:do|does|did|can|could|would|to)|story|joke|details?|detailed|everything|list|compare|"
                       r"difference|brief|briefing|report|news|recipe|steps|translate|teach|more about|what (?:do you know|did|have|does .* mean)|messages?|e?mails?)\b", re.I)


def tidy(text: str) -> str:
    said = " ".join(re.sub(r"[^\w\s.+%/:'-]", " ", text.lower()).split()).strip(" .")
    while said != (said := POLITE.sub("", said).strip()):
        pass
    return said


def stray(text: str, known: tuple[str, ...] | list[str] = ()) -> bool:
    """Is this nothing that anybody could do something about? known: apps and other names that count on their own."""
    said = tidy(text.replace("’", "'"))
    whole = " ".join(re.sub(r"[^\w\s']", " ", text.lower().replace("’", "'")).split())
    if not text.isascii() and any(ord(c) > 0x24F and c not in "’‘“”…–—" for c in text):  # another script, whose words these lists don't know
        return False
    if CHAT.fullmatch(whole + " "):
        return True
    if re.fullmatch(r"(?:can|could|are|did|do|will|would|have|is|was) (?:you|it|i|that|this|the)", whole):  # the rest never came
        return True
    words = re.sub(r"^(?:(?:the|an?|i|my|and|or|of|to)\s+)+|(?:\s+(?:the|an?|my|to|and|or|of))+$", "", said).split()
    if len(words) > 2 or not words:
        return False
    if any(re.fullmatch(re.escape(" ".join(words)) + "|" + re.escape(QUICK.sub("", " ".join(words))), name.lower()) for name in known):  # "the calculator, quick"
        return False
    if len(words) == 1 and BARE.fullmatch(words[0]):
        return True
    return not MEANT.search(said) and not any(re.search(rf"\b{re.escape(said)}\b", name.lower()) for name in known)

# ---- your answer to "may I?" -----------------------------------------------------
_PRESS = r"(?:(?:click|press|tap|hit|choose|select)(?: on)? (?:the )?)?"
_ALLOW = (rf"(?:yes|yeah|yep|yup|ok|okay|sure|go ahead|do it|do that|{_PRESS}(?:allow|aloud|allowed)(?: button)?(?: it| that| this)?|(?:approve|accept|confirm)(?:d| it| that)?|"
          r"(?:that is|that's|it is|it's|thats|its) (?:ok|okay|fine|right|correct)|you (?:can|may)|i allow (?:it|that|this))")
ALLOW = re.compile(rf"(?:please )?{_ALLOW}(?: (?:{_ALLOW}|please|now|thanks|thank you))*")
_DENY = (rf"(?:no|nope|{_PRESS}(?:deny|denied)(?: button)?(?: it| that| this)?|(?:reject|refuse)(?: it| that)?|(?:do not|don't|dont)(?: (?:allow|do|send|run|click|press|type|delete|close|push))?(?: (?:it|that|this))?|"
         r"not now|never mind|nevermind|forget it|leave it)")
DENY = re.compile(rf"(?:please )?{_DENY}(?: (?:{_DENY}|please|thanks|thank you))*")
_DOES = re.compile(r"(?:(?:yes|yeah|ok|okay|please) )*(send|type|click|press|run|close|end|delete|move|copy|zip|push|undo|save|post)(?: (?:it|this|that|the message))?(?: (?:now|please))?")


def answer(text: str, title: str) -> bool | None:
    """Is this your yes or no to a question such as "Click “Send”?", and nothing else? None if it is about something else."""
    said, asked = (re.sub(r"[^\w' ]+", " ", t.lower().replace("’", "'")) for t in (text, title))
    said, asked = " ".join(said.split()), " ".join(asked.split())
    label = re.search(r"“(.+?)”", title)
    if label and said == " ".join(re.sub(r"[^\w' ]+", " ", label[1].lower().replace("’", "'")).split()):  # "don't save" is a button as well
        return True
    if DENY.fullmatch(said):
        return False
    does = _DOES.fullmatch(said)
    if ALLOW.fullmatch(said) or does and does[1] in asked.split() and not re.search(r"\b(?:don't|not)\b", asked):
        return True
    return None


ENOUGH = re.compile(r"(?:(?:stop|pause|hold|end|finish|quit|(?:turn|switch) off|no more) )(?:the |your |with the )?(?:listening|microphone|mic)(?: to (?:me|us|this))?|(?:listening|microphone|mic) off|"
                    r"(?:turn|switch) (?:the |your )?(?:listening|microphone|mic) off|(?:don't|do not) listen(?: to (?:me|us|this|anything))?(?: any ?more)?|stop hearing(?: me)?|hold|go to sleep", re.I)
_BEFORE_ENOUGH = re.compile(rf"^(?:(?:{_CHAT}|no|nope|i|don't(?= (?:don't|do not)))\s+)+(?=(?:stop|don't|do not|turn|switch) )", re.I)
WHILE_WRITING = re.compile(r"listen|\bmic", re.I)


def enough(text: str, name: str, writing: bool = False) -> bool:
    """Does it have to stop listening? writing: you dictate, so a mere "hold" is a word like any other."""
    called = re.compile(rf"\s*(?:(?:hey|ok|okay)\s+)?{re.escape(name)}\b[\s,]*", re.I)
    plainly = re.sub(rf"[\s,]+{re.escape(name)}[\s.!?]*$", "", called.sub("", text, count=1), flags=re.I)
    said = re.sub(r"(?: (?:for|for now|for a while|for a moment)| (?:jell[yio]\w*|gelly|julio|julie|nova))$", "", tidy(plainly))
    if not writing or plainly != text:  # "yeah don't don't listen", "no no I don't listen"
        said = _BEFORE_ENOUGH.sub("", said)
    return bool(ENOUGH.fullmatch(said)) and (not writing or plainly != text or bool(WHILE_WRITING.search(said)))
