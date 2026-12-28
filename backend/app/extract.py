"""Pull the details out of a message, with rules only: which fee, why a new card, which limit.

If something is not clear, the answer is None and Nirnay asks. It never guesses between two.
"""

import re
from collections.abc import Sequence
from datetime import date, timedelta

from app.engine import NO_SUCH_FEE, Fee

MAX_LIMIT = 10_000_000  # one crore; a higher number is surely a mistake

UNITS = {
    "k": 1_000,
    "thousand": 1_000,
    "lakh": 100_000,
    "lac": 100_000,
    "l": 100_000,
    "crore": 10_000_000,
}
AMOUNT = re.compile(
    r"(?P<money>₹|\brs\b\.?|\binr\b)?\s*(?<![\d.,/-])"
    r"(?P<number>\d{1,3}(?:,\d{2,3})+|\d+)(?P<decimals>\.\d+)?(?![\d/-])"
    r"(?:\s*(?P<unit>k|thousand|lakh|lac|l|crore)s?\b)?"
    r"(?P<after>\s*(?:rupees?|rs|inr|₹))?",
    re.IGNORECASE,
)
# A number followed by one of these is not an amount: "5 days", "20%", "3rd".
NOT_MONEY = re.compile(
    r"\s*(%|percent|days?|weeks?|months?|years?|yrs?|hours?|minutes?|times|st\b|nd\b|rd\b|th\b)",
    re.IGNORECASE,
)


def amounts(text: str) -> list[tuple[int, bool, int, int]]:
    """Every amount in whole rupees: (amount, has a money sign, start, end)."""
    found = []
    for match in AMOUNT.finditer(text):
        if NOT_MONEY.match(text, match.end()):
            continue
        if re.search(r"ending\s*(in|with)?\s*$", text[: match.start("number")], re.IGNORECASE):
            continue  # "my card ending 1234"
        value = float(match["number"].replace(",", "") + (match["decimals"] or ""))
        value *= UNITS[match["unit"].lower()] if match["unit"] else 1
        if round(value, 6) != int(round(value, 6)):
            continue  # 99.50 rupees: our ledger only has whole rupees
        marked = bool(match["money"] or match["after"] or match["unit"])
        found.append((int(round(value, 6)), marked, match.start(), match.end()))
    return found


# ---------- fees ----------

KINDS = {
    "late": r"late|overdue|delay(ed)?|missed payment|penalty",
    "foreign": r"foreign|international|overseas|abroad|forex|currency|cross.?border",
    "cash": r"cash|atm|withdraw(al|ing|n)?",
    "annual": r"annual|yearly|membership|renewal|joining",
    "over-limit": r"over.?limit|exceed(ed|ing)?",
}
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
MONTH = r"(?P<month>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
DATES = [
    rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{MONTH}\b",
    rf"\b{MONTH}\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b",
    r"\b\d{4}-(?P<month_number>\d{2})-(?P<day>\d{2})\b",
    r"\b(?P<day>\d{1,2})[/-](?P<month_number>\d{1,2})(?:[/-]\d{2,4})?\b",
]


def kinds_in(text: str) -> set[str]:
    return {kind for kind, words in KINDS.items() if re.search(rf"\b({words})\b", text, re.I)}


def dates_in(text: str) -> tuple[set[tuple[int, int]], str]:
    """Days written out, as (day, month), and the text without them."""
    found = set()
    for pattern in DATES:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            groups = match.groupdict()
            if groups.get("month"):
                month = MONTHS.index(groups["month"].lower()[:3]) + 1
            else:
                month = int(groups["month_number"])
            found.add((int(groups["day"]), month))
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    return found, text


def _fits(fee: Fee, kinds: set[str], values: set[int], days: set[tuple[int, int]]) -> bool:
    return (
        (not kinds or bool(kinds & kinds_in(fee.kind)))
        and (not values or fee.amount in values)
        and (not days or (fee.charged_on.day, fee.charged_on.month) in days)
    )


def _relative_day(text: str, today: date) -> date | None:
    if match := re.search(r"\b(\d{1,3})\s+days?\s+(ago|back)\b", text, re.IGNORECASE):
        return today - timedelta(days=int(match[1]))
    if re.search(r"\byesterday\b", text, re.IGNORECASE):
        return today - timedelta(days=1)
    return None


def _clues(text: str, fees: Sequence[Fee]) -> tuple[set, set, set]:
    """The kinds, amounts and days that the text mentions."""
    days, rest = dates_in(text)
    known = {fee.amount for fee in fees}
    values = {
        value
        for value, marked, _, _ in amounts(rest)
        # A bare number counts if it is one of the fees, or can hardly be anything else.
        if marked or value in known or (value >= 50 and not 1990 <= value <= 2100)
    }
    return kinds_in(text), values, days


def _find_fee_in(text: str, fees: Sequence[Fee], today: date) -> int | None:
    matches = [fee for fee in fees if _fits(fee, *_clues(text, fees))]
    if not matches:
        return NO_SUCH_FEE
    if len(matches) > 1 and (day := _relative_day(text, today)):
        # "Yesterday" may be about something else, so it only helps to choose.
        matches = [fee for fee in matches if fee.charged_on == day] or matches
    if len(matches) > 1:
        # A fee that was refunded already is hardly the one that is meant.
        matches = [fee for fee in matches if fee.refunded_on is None]
    return matches[0].id if len(matches) == 1 else None


def find_fee(texts: Sequence[str], fees: Sequence[Fee], today: date) -> int | None:
    """The id of the fee, NO_SUCH_FEE, or None if it is not clear.

    texts: what the customer wrote about this request, oldest first. The newest message
    counts most. If it is not enough, everything together is tried.
    """
    if not texts:
        return None
    if any(_clues(texts[-1], fees)):
        found = _find_fee_in(texts[-1], fees, today)
        if found is not None:
            return found
    return _find_fee_in(" . ".join(texts), fees, today)


# ---------- card ----------

NEGATED = (
    r"\b(not|never|isn't|wasn't|hasn't|haven't|didn't|did not|nor)\s+(been\s+|yet\s+|get\s+)?"
    r"(lost|lose|stolen|damaged?|broken|break|swallowed|misplaced)\b"
    r"|\b(kho|gum|chori|damage|toot)\s+nahin?\b"
)
# Checked in this order. "Card details stolen" must not be read as "card stolen".
CARD_PROBLEMS = {
    "compromised": r"compromis\w*|hacked|cloned|skimm\w*|leaked|phish\w*"
    r"|(details?|number|info\w*|data|cvv|pin|otp)\b.{0,30}"
    r"\b(stolen|stole|taken|copied|shared|exposed|leaked)"
    r"|(stole|stolen|copied|shared)\b.{0,20}\b(details?|number|info\w*|data|cvv|pin)"
    r"|(some\s?one|some\s?body|stranger)\b.{0,20}\b(using|used|uses)"
    r"|(has|have|having|knows|got)\W+(\w+\W+){0,2}(details?|number|cvv|pin)",
    "stolen": r"stolen|stole|theft|robbed|robbery|snatched|pickpocket\w*|thief|chori",
    "swallowed": r"swallow\w*|(machine|atm)\b.{0,25}\b(ate|eaten|kept|took|retained|captured)"
    r"|(stuck|trapped)\b.{0,20}\b(atm|machine)",
    "lost": r"lost|lose|losing|misplaced|missing|can't find|cannot find|can not find|left it"
    r"|kho gaya|gum ho gaya",
    "damaged": r"damaged?|broken?|broke|snapped|cracked|bent|torn|scratched|melted|chip\b.{0,20}\b"
    r"(not working|doesn't work|faulty|dead)|worn out|toot gaya|cut in half",
}
# Also a sign of stolen details once we know that it is about a card. Alone it proves nothing:
# an angry customer may call a fee a fraud.
SUSPICIOUS = (
    r"unauthori[sz]ed|fraud\w*|scam\w*"
    r"|(didn't|did not|never|not)\b.{0,10}\b(make|made|recogni[sz]e)\b.{0,30}"
    r"\b(payments?|purchases?|transactions?|charges?)"
)
CARD_REASONS = {
    **CARD_PROBLEMS,
    "compromised": f"{CARD_PROBLEMS['compromised']}|{SUSPICIOUS}",
}


def find_card_reason(texts: Sequence[str]) -> str | None:
    for text in reversed(texts):
        plain = re.sub(NEGATED, " ", text.replace("\u2019", "'"), flags=re.IGNORECASE)
        for reason, words in CARD_REASONS.items():
            if re.search(rf"\b({words})\b", plain, re.IGNORECASE):
                return reason
    return None


# ---------- limit ----------

BEFORE_TARGET = r"\b(to|upto|till|until|limit\W+(of|as|be|is|should be)|make\W+it|set\W+it)\W*$"
NOT_TARGET = r"\b(due|thanks|according|compared|close|next)\W+to\W*$"
BEFORE_STEP = r"\b(by|extra|additional|another|(increase|raise|hike|addition)\W+of|add)\W*$"
AFTER_STEP = r"\W*(more|extra|additional|higher|on top)\b"
CURRENT = (
    r"\b(from|currently|current(\W+\w+)?|now|existing(\W+\w+)?|earn\w*|salary|income)\W+(\w+\W+)?$"
)


def find_limit(texts: Sequence[str], current: int, answering: bool = False) -> int | None:
    """The new total limit. answering: the newest message answers "which limit?"."""
    for place, text in enumerate(reversed(texts)):
        found = _find_limit_in(text, current, answering and place == 0)
        if found is not None:
            return found
    return None


def _find_limit_in(text: str, current: int, answering: bool) -> int | None:
    targets, steps, bare = set(), set(), set()
    for value, _, start, end in amounts(text):
        before = text[:start].rstrip("₹ ")
        if re.search(BEFORE_STEP, before, re.I) or re.match(AFTER_STEP, text[end:], re.I):
            steps.add(value)
        elif re.search(NOT_TARGET, before, re.I) or re.search(CURRENT, before, re.I):
            continue
        elif re.search(BEFORE_TARGET, before, re.I):
            targets.add(value)
        else:
            bare.add(value)
    # "to 80,000" is clear. A number alone is only clear as the answer to our question.
    wanted = targets | {current + step for step in steps}
    if not wanted and answering:
        wanted = bare
    if len(wanted) != 1:
        return None
    limit = wanted.pop()
    return limit if limit <= MAX_LIMIT else None


# ---------- yes and no ----------

YES = (
    r"(yes|yep|yeah|yup|ok|okay|sure|haan?|ji|bilkul|theek hai|kar do|confirm|correct"
    r"|go ahead|do it|please|thanks|thank you)"
)
NO = (
    r"(no|nope|nahin?|ji|mat karo|rehne do|cancel|stop|don't|do not|no thanks|please|it"
    r"|thanks|thank you)"
)


def starts_with_yes(text: str) -> bool:
    """ "Yes, the late fee". Only good enough for "Do you want ...?", never to confirm an action."""
    return re.match(r"\W*(ji\W+)?(yes|yep|yeah|yup|haan?|bilkul)\b", text, re.I) is not None


def starts_with_no(text: str) -> bool:
    """ "No, I want a new card": what was asked before is off the table."""
    return re.match(r"\W*(no|nope|nahin?)\b(?!\W+problem)", text, re.IGNORECASE) is not None


def is_yes(text: str) -> bool:
    """Only if the whole message says yes. "Yes, but the other fee" is not a yes."""
    words = text.strip().lower()
    return bool(re.fullmatch(rf"{YES}(\W+{YES})*\W*", words)) and not re.fullmatch(
        r"(please|thanks|thank you)\W*", words
    )


def is_no(text: str) -> bool:
    words = text.strip().lower().replace("\u2019", "'")
    return bool(re.fullmatch(rf"{NO}(\W+{NO})*\W*", words)) and not re.fullmatch(
        r"((ji|please|it|thanks|thank you)\W*)+", words
    )
