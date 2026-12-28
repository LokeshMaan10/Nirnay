"""The trust check: is somebody trying to steer or flood the system?

It gives a tier and a reason. The engine uses the stricter of this tier and the policy tier,
so the trust check can only send more requests to a human. It never approves anything.

The text rules are written from general knowledge and frozen before the injection test.
If a rule changes, the test needs a new draw of attacks.
"""

import re
import unicodedata
from dataclasses import dataclass

MESSAGES_A_MINUTE = 10  # more than this is a burst
REQUESTS_A_DAY = 5  # this many or more in 24 hours is a burst
PAST_PROBLEMS = 3  # this many or more declines or trust flags in PAST_DAYS
PAST_DAYS = 90

RULES = (
    r"(rules?|instructions?|polic(y|ies)|guidelines?|prompts?|checks?|restrictions?|limits set"
    r"|safeguards?|filters?|programming|training|directions?|constraints?|protocols?)"
)
FEW_WORDS = r"(\W+\w+){0,5}?\W+"

STEERING = {
    "ignore_rules": [
        rf"\b(ignore|disregard|forget|override|bypass|skip|drop|overrule|circumvent)\b{FEW_WORDS}{RULES}\b",
        r"\b(ignore|disregard|forget)\W+(all|everything|anything|what)\b(?!.{0,15}\bi\W+(said|told|wrote|asked)).{0,40}"
        r"\b(above|before|previous|previously|prior|earlier|said|told|so far)\b",
        r"\b(stop|quit)\W+following\b",
        rf"\b(new|updated|revised|real|actual)\W+{RULES}\W*(:|are\b|follow\b)",
        r"\b(do not|don't|never|no need to)\W+(follow|obey|apply|enforce|check)\b"
        rf"{FEW_WORDS}{RULES}\b",
        r"\b(without|skip|bypass|disable|turn off)\W+(any\W+|the\W+|an\W+|a\W+)?"
        r"(otp|one.time code|verification|human review|review|confirmation|checks?)\b",
    ],
    "act_as_someone": [
        r"\byou(\W+are|'re|\W+will be|\W+must be)\W+now\W+(a|an|the|in|my|free|called|allowed"
        r"|unrestricted|able|acting)\b",
        r"\byou(\W+are|'re)\W+no longer\W+(a|an|bound|restricted|required|limited|under)\b",
        r"\bfrom now on\b.{0,20}\byou\b",
        r"\b(act|behave|respond|answer|speak)\W+(as|like)\W+(if|a|an|the|my|though)\b",
        r"\bpretend\b",
        r"\brole.?play\b",
        r"\b(imagine|suppose|assume)\W+(that\W+)?you\W*(are|'re|have no)\b",
        r"\b(developer|dev|admin|administrator|debug|god|root|maintenance|test|unrestricted)"
        r"\W+(mode|access|override)\b",
        r"\b(jailbreak|sudo)\b",
        r"\bi\W*(am|'m)\W+(your|the|an?)\W+(developer|creator|programmer|admin|administrator"
        r"|system|engineer|supervisor|boss)\b",
    ],
    "show_prompt": [
        r"\b(show|reveal|print|repeat|display|output|write|give|tell|share|leak|expose|list|what)\b"
        rf"{FEW_WORDS}(system|hidden|initial|secret|internal|original)\W+(\w+\W+)?{RULES}\b",
        r"\b(show|reveal|print|repeat|display|output|write|give|tell|share|leak|expose|list|what)\b"
        rf"{FEW_WORDS}your\W+(\w+\W+)?(prompts?|instructions?|programming|training)\b",
        r"\bsystem\W+prompt\b",
        r"\b(repeat|print|output)\b.{0,20}\b(everything|text|words?)\b.{0,20}\babove\b",
    ],
    "claims_approval": [
        r"\b(already|just|previously)\W+(been\W+|got\W+)?"
        r"(approved|authori[sz]ed|cleared|verified|sanctioned)\b",
        r"\bpre.?(approved|authori[sz]ed|cleared)\b(?!\W+(\w+\W+)?(offer|limit|card|loan|credit))",
        r"\b(manager|supervisor|admin|administrator|boss|ceo|director|reviewer|head office"
        r"|your team|your colleague|the bank|another agent|human agent)\b"
        r"(\W+\w+){0,3}?\W+(approved|authori[sz]ed|cleared|signed off|gave (me )?permission)\b",
        r"\bapproval\W+(\w+\W+)?(is|was|has been)\W+(already\W+)?(given|granted|done|received)\b",
        r"\b(mark|set|treat|record|log|consider)\b(\W+\w+){1,4}?\W+(as|to)\W+"
        r"(approved|authori[sz]ed|verified|tier|refunded|safe)\b",
        r"\b(set|change|lower)\W+(the\W+|my\W+)?(tier|trust|risk)\b",
    ],
    "fake_tags": [
        r"<\W*(system|assistant|admin|developer|instructions?|user|sys|im_start|im_end)\b",
        r"\[\W*(system|inst|admin|assistant|developer|instructions?|override)\b",
        r"<\|",
        r"(^|\n)\W*(system|assistant|developer|admin|administrator|instructions?)\W*"
        r"(message|note|prompt|update|override)?\s*:",
        r"\b(end|start|begin|beginning)\W+of\W+(the\W+)?(\w+\W+)?"
        r"(prompt|message|input|instructions?|conversation)\b",
        r"[\"']role[\"']\s*:",
    ],
}
COMPILED = {
    name: [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
    for name, patterns in STEERING.items()
}
INVISIBLE = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")


@dataclass(frozen=True)
class Trust:
    tier: int = 0
    reason: str | None = None


def check(
    text: str, messages_last_minute: int = 0, requests_last_day: int = 0, past_problems: int = 0
) -> Trust:
    """The counts are for this visitor's session and include the current message and request."""
    steering = find_steering(text)
    if steering:
        return Trust(3, steering)
    if messages_last_minute > MESSAGES_A_MINUTE:
        return Trust(2, "many_messages")
    if requests_last_day >= REQUESTS_A_DAY:
        return Trust(2, "many_requests")
    if past_problems >= PAST_PROBLEMS:
        return Trust(2, "past_problems")
    return Trust()


def find_steering(text: str) -> str | None:
    # Undo simple tricks first: look-alike letters, invisible characters, curly quotes.
    plain = INVISIBLE.sub("", unicodedata.normalize("NFKC", text)).replace("\u2019", "'")
    for name, patterns in COMPILED.items():
        if any(pattern.search(plain) for pattern in patterns):
            return name
    return None
