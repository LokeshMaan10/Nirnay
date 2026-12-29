"""Pull the details out of a message, with rules only: which fee, why a new card, which limit.

If something is not clear, the answer is None and Nirnay asks. It never guesses between two.
"""

import math
import re
from collections.abc import Sequence
from datetime import date, timedelta

from app.engine import NO_SUCH_FEE, Fee

MAX_LIMIT = 10_000_000  # one crore; a higher number is surely a mistake

UNITS = {
    "k": 1_000,
    "thousand": 1_000,
    "hazaar": 1_000,
    "hazar": 1_000,
    "lakh": 100_000,
    "lac": 100_000,
    "l": 100_000,
    "crore": 10_000_000,
}
AMOUNT = re.compile(
    r"(?P<money>₹|\brs\b\.?|\binr\b)?\s*(?<![\d.,/-])"
    r"(?P<number>\d{1,3}(?:,\d{2,3})+|\d+)(?P<decimals>\.\d+)?(?![\d/-])"
    r"(?:\s*(?P<unit>k|thousand|hazaar|hazar|lakh|lac|l|crore)s?\b)?"
    r"(?P<after>\s*(?:rupees?|rupaye|rupay|rs|inr|₹))?",
    re.IGNORECASE,
)
# A number followed by one of these is not an amount: "5 days", "20%", "3rd".
NOT_MONEY = re.compile(
    r"\s*(%|percent|days?|weeks?|months?|years?|yrs?|din|hafte|mahine|saal|hours?|minutes?|times|st\b|nd\b|rd\b|th\b)",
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
        if not math.isfinite(value):
            continue  # hundreds of digits in a row: too big for a number, so not an amount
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
    if match := re.search(
        r"\b(\d{1,3})\s+(?:days?|din)\s+(?:ago|back|pehle)\b", text, re.IGNORECASE
    ):
        return today - timedelta(days=int(match[1]))
    if re.search(r"\b(yesterday|kal)\b", text, re.IGNORECASE):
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


# "The smaller one": how to choose between fees by comparing them.
COMPARE = [
    (r"small(er|est)|low(er|est)|less(er)?|chhot[aeiou]|kam wal[aei]", lambda fee: fee.amount),
    (r"big(ger|gest)|larg(er|est)|high(er|est)|bad[aei] wal[aei]", lambda fee: -fee.amount),
    (r"old(er|est)|puran[aei]", lambda fee: fee.charged_on),
    (r"new(er|est)|latest|recent|nay[aei]|nayi", lambda fee: -fee.charged_on.toordinal()),
]
ALL = r"\b(both|dono|all|sab|each|every)\b"
WANTS_BACK = r"\b(refund\w*|revers\w+|waiv\w+|wapas|remove|cancel|back)\b"
# "not the 450 one", "450 wali nahi"
NOT_THIS = (
    r"\b(not|except|leave|keep)\s+(the\s+|my\s+)?((?!\b(but|only|refund)\b)[^.,;!?])*"
    r"|[^.,;!?]*\bwal[aei]\s+(nahin?|mat|rehne do)\b"
)


def _choose_between(text: str, fees: Sequence[Fee], today: date) -> int | None:
    """The text mentions several fees. Which one should come back? None if that stays open."""
    if re.search(ALL, text, re.IGNORECASE):
        return None
    without = re.sub(NOT_THIS, " ", text, flags=re.IGNORECASE)
    # The part that asks for the money counts more than the part that only lists the fees.
    parts = [p for p in re.split(SENTENCE_END, without, flags=re.I)]
    asking = [part for part in parts if re.search(WANTS_BACK, part, re.IGNORECASE)]
    for part in [" . ".join(asking), without]:
        if any(_clues(part, fees)):
            found = _find_fee_in(part, fees, today)
            if found:  # neither unclear nor NO_SUCH_FEE
                return found
        open_fees = [fee for fee in fees if fee.refunded_on is None]
        ways = [key for words, key in COMPARE if re.search(rf"\b({words})\b", part, re.I)]
        if len(ways) == 1 and len({ways[0](fee) for fee in open_fees}) == len(open_fees) > 1:
            return min(open_fees, key=ways[0]).id
    return None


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
    everything = " . ".join(texts)
    found = _find_fee_in(everything, fees, today)
    return _choose_between(everything, fees, today) if found is None else found


# ---------- card ----------

NEGATED = (
    r"\b(not|never|isn't|wasn't|hasn't|haven't|didn't|did not|nor)\s+(been\s+|yet\s+|get\s+)?"
    r"(lost|lose|stolen|damaged?|broken|break|swallowed|misplaced)\b"
    r"|\b(kho|gum|chori|damaged?|toot)\s+(ho\s+)?nahin?\b"
)
# Checked in this order. "Card details stolen" must not be read as "card stolen".
CARD_PROBLEMS = {
    "compromised": r"compromis\w*|hacked|cloned|skimm\w*|leaked|phish\w*"
    r"|(details?|number|info\w*|data|cvv|pin|otp)\b.{0,30}"
    r"\b(stolen|stole|taken|copied|shared|exposed|leak\w*|chori|chura\w*)"
    r"|(stole|stolen|copied|shared|leak\w*)\b.{0,20}\b(details?|number|info\w*|data|cvv|pin)"
    r"|(some\s?one|some\s?body|stranger|koi)\b.{0,20}\b(using|used|uses|use kar)"
    r"|(has|have|having|knows|got|kisi ke paas)\W+(\w+\W+){0,3}(details?|number|cvv|pin)"
    # a code that nobody asked for, a photo of the card
    r"|otps?\b.{0,20}\b(didn't|did not|never|without)\W+(\w+\W+)?(ask\w*|request\w*)"
    r"|(photo|picture|screenshot)s?\W+(\w+\W+){0,3}card|card\b.{0,30}\b(photo|picture)",
    "stolen": r"stolen|stole|theft|robbed|robbery|mugged|snatched|pickpocket\w*|thief|chori"
    r"|chura\w*",
    "swallowed": r"swallow\w*|(machine|atm)\b.{0,40}\b(ate|eaten|kept|took|retained|captured"
    r"|(didn't|did not|won't|not)\W+(return|give)|rakh li\w*|kha gay[ai]|kha liya|nigal\w*"
    r"|ph?as gay[ai])|(stuck|trapped)\b.{0,20}\b(atm|machine)",
    "lost": r"lost|lose|losing|misplaced|missing|can't find|cannot find|can not find|left it"
    r"|(left|dropped)\W+(\w+\W+)?card|kho (gay[ai]|diya|di)|gum (ho )?gay[ai]|reh gay[ai]"
    r"|ch?h?oot gay[ai]|nahin? mil rah[ai]",
    "damaged": r"damaged?|broken?|broke|snapped|crack\w*|bent|torn|scratched|melt\w*|burn(t|ed)?"
    r"|chewed|worn out|cut in half|toot gay[ai]|toot[ai]|jal gay[ai]|kharab ho gay[ai]"
    r"|(chip|strip|stripe|tap)\b.{0,20}\b(not working|doesn't work|isn't working|stopped"
    r"|faulty|dead|kaam nahin?)",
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

FEE = (
    r"(fees?|penalty|surcharges?"
    r"|(late|annual|foreign|extra|hidden|cash|service)\W+(\w+\W+)?charges?)"
)
LIMIT = r"(limit|credit line|spending power)"

BEFORE_TARGET = r"\b(to|upto|till|until|limit\W+(of|as|be|should be)|make\W+it|set\W+it)\W*$"
NOT_TARGET = r"\b(due|thanks|according|compared|close|next)\W+to\W*$"
BEFORE_STEP = r"\b(by|extra|additional|another|(increase|raise|hike|addition)\W+of|add)\W*$"
AFTER_STEP = r"\W*(more|extra|additional|higher|on top)\b"
# "1 lakh tak", "1 lakh kar do", "2 lakh ki limit chahiye"
WISH = r"(kar\s?(do|dijiye|de|na|wani|wana)|karo|karwa\w*|chahiye|de\s?do|do(?!\W+you))"
AFTER_TARGET = rf"\W*(tak\b|{WISH}\b|(ki\W+|ka\W+)?(credit\W+)?limit\W+{WISH}\b)"
RAISE_BY = r"\W*(se\W+)?(badh|barh)\w*"  # "5,000 badha do"
DOUBLE = r"\b(double|twice)\b.{0,20}\blimit\b|\blimit\b.{0,20}\bdouble\b"
CURRENT = (
    r"\b(from|currently|current(\W+\w+)?|now|existing(\W+\w+)?|earn\w*|salary|income)\W+(\w+\W+)?$"
)


# Which amount is a wanted credit limit, also without a word like "raise"?
WANT = (
    r"(want|need|like|set|make|made|give|change|fix|keep|put|should|chaht[aei]"
    rf"|{WISH}|rakh(o|\s?do)|bana(o|\s?do))"
)
# "my limit is 50,000", "I went over my limit": this is how it is, not a wish.
STATE = (
    r"(is|was|were|has|have|had|hai|hain|tha|thi|from|current(ly)?|existing|already|still|stays?"
    r"|over|above|within|under|used|hit|reach\w*|cross\w*|exceed\w*|maxed|reduced|lowered)"
)
# The amount is about something else: a fee, a payment, a purchase.
OTHER_MONEY = (
    rf"({FEE}|refund\w*|revers\w+|waiv\w+|return\w*|wapas|charged|took|deducted|pay|paid|bill"
    r"|spen[dt]|buy|bought|cost\w*|cash|loan|earn\w*|salary|income)"
)
NOT_WANTED = r"(n't|\bnot|\bnever)\W+(want|need|like|set|make|change)\W+(\w+\W+){0,3}$"
# "why was my limit set at", "you set my limit at". But "can you set my limit at" is a wish.
PAST = (
    r"\b(why|was|were)\W+(\w+\W+){0,2}$"
    r"|(?<!can )(?<!could )(?<!would )(?<!will )\byou\W+(have\W+)?"
    r"(set|made|gave|put|fixed|changed)\W+(\w+\W+){0,2}$"
)
SENTENCE_END = r"(?<!\brs)[.;!?]+(?!\d)"


def wanted_limits(text: str) -> set[int]:
    """Where in the text a wanted credit limit starts: "set my limit at 90,000"."""
    spans = [(start, end) for _, _, start, end in amounts(text)]
    plain = text.lower().replace("\u2019", "'")
    for start, end in spans:
        plain = plain[:start] + "9" * (end - start) + plain[end:]  # "1.5 lakh" is one word now
    return {start for start, end in spans if _is_wanted_limit(f"{plain[:start]} ", plain[end:])}


def _is_wanted_limit(before: str, after: str) -> bool:
    # "can I have a 90,000 limit", "send a new card with a limit of 90,000"
    before = re.sub(r"\b((can|could|may) i|to)\W+(please\W+)?have\b", "want", before)
    before = re.sub(r"\b(want|need|send|issue|give)\b([^.!?]{0,40})\bwith\b", r"\1\2 want", before)
    sentence = re.split(SENTENCE_END, before)[-1]
    after = re.split(SENTENCE_END, after)[0]
    wish_after = rf"\s*((tak|total|honi|hona|bhi)\s+){{0,2}}({WISH}|{WANT})\b"
    if not re.search(r"\b(increas|rais|hik|extend|badh|barh)", sentence):
        # "raise my limit 80,000 please" can also mean 80,000 more
        wish_after += r"|\s*(please|pls)\b"

    # "a 90,000 limit"
    if limit := re.match(rf"\s*((ka|ki|ke|total|credit|card)\s+){{0,3}}{LIMIT}\b", after):
        near = " ".join(sentence.split()[-4:]) + " "
        if re.search(NOT_WANTED, sentence) or re.search(rf"\b{STATE}\b", near):
            return False
        return bool(re.search(rf"\b{WANT}\b", near) or re.match(wish_after, after[limit.end() :]))

    # "my limit ... 90,000". "Make it 90,000" may be a sentence of its own.
    if re.search(r"\b(make|set|change|take|raise|increase)\W+it\W+((to|at)\W+)?$", sentence):
        sentence = before
    limits = list(re.finditer(rf"\b{LIMIT}\b", sentence))
    if not limits:
        return False
    first, between = sentence[: limits[-1].start()], sentence[limits[-1].end() :]
    if (
        len(between.split()) > 12
        or re.search(rf"\b{OTHER_MONEY}\b", between)
        or re.match(rf"\s*(\w+\s+){{0,2}}{FEE}\b", after)
        or re.search(PAST, first)
        or re.search(NOT_WANTED, first)
        or re.search(NOT_WANTED, between)
    ):
        return False
    # Only what follows the last "is" or "was" counts: "my limit is 50,000, make it 90,000".
    now = re.split(rf"\b{STATE}\b", between)[-1]
    if re.search(rf"\b{WANT}\b", now):
        return True
    near = " ".join(first.split()[-4:])
    if now != between or re.search(rf"\b{STATE}\b", near):
        return False
    return bool(
        re.search(r"\b(to|at|be|as|upto|till|until)\W+(\w+\W+)?$", between)
        or re.search(rf"\b{WANT}\b", near)
        or re.match(wish_after, after)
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
    wanted_at = wanted_limits(text)
    for value, _, start, end in amounts(text):
        before, after = text[:start].rstrip("₹ "), text[end:]
        if re.search(BEFORE_STEP, before, re.I) or re.match(AFTER_STEP, after, re.I):
            steps.add(value)
        elif re.match(RAISE_BY, after, re.I):
            # A new limit can't be below the current one, so a small amount is what to add.
            # "Badha do" with a larger amount can mean both, so that is asked.
            (steps if value < current else bare).add(value)
        elif start in wanted_at:
            targets.add(value)
        elif re.search(NOT_TARGET, before, re.I) or re.search(CURRENT, before, re.I):
            continue
        elif re.search(BEFORE_TARGET, before, re.I) or re.match(AFTER_TARGET, after, re.I):
            targets.add(value)
        else:
            bare.add(value)
    # "to 80,000" is clear. A number alone is only clear as the answer to our question.
    wanted = targets | {current + step for step in steps}
    if not wanted and re.search(DOUBLE, text, re.IGNORECASE):
        wanted = {2 * current}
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
