"""Which of the three requests does a text clearly ask for? By words only, English and Hinglish.

The answer may lead to a question or to a human. It never leads straight to an action.
"""

import re

from app import extract

FEE = (
    r"(fees?|penalty|surcharges?"
    r"|(late|annual|foreign|extra|hidden|cash|service)\W+(\w+\W+)?charges?)"
)
LIMIT = r"(limit|credit line|spending power)"
MORE = (
    r"(increase|increasing|raise|raising|higher|bigger|hike|enhance\w*|extend|extension|upgrade"
    r"|bump|boost|more(?! than)|double|unlock|badh\w*|barh\w*|zyada)"
)
NEW = r"(new|naya|naye|nayi|replacement|another|duplicate|fresh)"
SEND = r"(need|want|send|issue|give|get|request\w*|order|require|like|chahiye|bhej\w*)"

# Phrases that would mislead the patterns below: (pattern, what to read instead).
CLEAN = [
    (r"over\W?(my |the |credit )*limit", "overlimit"),  # a kind of fee
    (r"(new|lost|duplicate|replacement)\s+card\s+(?=(fee|charge)s?\b)", ""),
    (r"card\s+(replacement|reissue)\s+(?=(fee|charge)s?\b)", ""),
    (r"card\s+(?=(ki\s+)?limit)", ""),  # "credit card limit" is not about a card
    (r"card\s+(?=(statement|bill)s?\b)", ""),
    # other limits than the credit limit
    (r"(daily|atm|withdrawal|upi|transaction|transfer)\W+(\w+\W+)?limit", " "),
    (r"(points?|cashback|rewards?|payment|refund|transaction)\W+(\w+\W+){0,2}missing", " "),
    # history, not a request: "I got a new card", "my last refund", "after the limit increase"
    (
        r"(got|had|received|after|since|last|previous|earlier|already)\W+(\w+\W+){0,2}?"
        rf"(refund(ed)?|{NEW}\W+card|limit\W+increase)",
        " ",
    ),
    # "I don't want a higher limit", "refund nahi chahiye". But "you have not refunded it" stays.
    (
        r"(\w+n't|not|no|never)\W+(\w+\W+)?(want|need|ask\w*|looking|require)\b\W+(\w+\W+){0,3}?"
        rf"(refund|{NEW}\W+card|replacement|{MORE}\W+(\w+\W+){{0,3}}?{LIMIT}|limit\W+(increase|hike))",
        " ",
    ),
    (rf"(refund|card|{LIMIT})\W+(\w+\W+)?(nahin?|mat)\W+(chahiye|badhan[ai]|badhao)", " "),
]

# Up to five words in between, in the same sentence, and none of them about a fee.
NEAR = rf"([^\w.!?]+(?!{FEE}\b)\w+){{0,5}}?[^\w.!?]+"

PROBLEMS = "|".join(extract.CARD_PROBLEMS.values())
OTHER_CARD = r"(platinum|gold|premium|cashback|travel|virtual|second|add.?on|different)"
SHOP = (
    r"(orders?|merchant|seller|store|shop|flight|tickets?|hotel|products?|items?|bought"
    r"|purchase\w*|amazon|flipkart)"
)

# A problem counts even if no new card is asked for.
CARD_PROBLEM = [
    extract.CARD_PROBLEMS["compromised"],  # these name the card details themselves
    rf"card\b[^.!?]{{0,40}}\b({PROBLEMS})",
    rf"({PROBLEMS})\b[^.!?]{{0,40}}\bcard",
]
NEW_CARD = [
    rf"{SEND}\b[^.!?]{{0,25}}\b{NEW}\W+(\w+\W+)?(card|one)",
    rf"{NEW}\W+(\w+\W+)?(card|one|wala|copy)\b[^.!?]{{0,25}}\b(chahiye|bhej\w*|do|please|pls|issue)",
    r"(replace|reissue)\b[^.!?]{0,20}\bcard",
    r"card\b[^.!?]{0,30}\b(replace|reissue|bhej\w*)",
]
LIMITS = [
    rf"{MORE}{NEAR}{LIMIT}",
    rf"{LIMIT}{NEAR}{MORE}",
    rf"(want|need|get)\b.{{0,15}}\b{LIMIT}\W+(increased|raised)",
    rf"\d\S*\W+(\w+\W+){{0,2}}?{LIMIT}\W+(do|de|chahiye|please|pls|kar\w*)",
    rf"{LIMIT}\W+(to|of)\W+(rs\W*|₹\W*)?\d",
]
CHARGED = (
    r"(\d{2,}|why|charged|deducted|took|taken|paid|wrong|unfair|remove|cancel|kat\w*|kaat\w*"
    r"|lag\w*|liya|hata\w*|galat|kyu\w*)"
)
BACK = r"(refund\w*|revers\w+|waiv\w+|wapas|back|return)"


def _has(pattern: str, text: str) -> bool:
    return re.search(rf"\b{pattern}\b", text) is not None


def find_requests(text: str) -> tuple[str, ...]:
    """None, one or several of the three requests, always in the same order."""
    text = text.lower().replace("\u2019", "'")
    text = re.sub(extract.NEGATED, " ", text)
    for pattern, instead in CLEAN:
        text = re.sub(rf"\b{pattern}\b" if instead else rf"\b{pattern}", instead, text)

    found = []
    # A fee that was charged or should come back. "What is the annual fee?" is only a question.
    if _has(FEE, text):
        wants_fee = _has(BACK, text) or _has(CHARGED, text)
    else:
        wants_fee = _has(r"(refund\w*|waive)", text) and not _has(SHOP, text)
    if wants_fee:
        found.append("fee_refund")
    problem = any(_has(f"({pattern})", text) for pattern in CARD_PROBLEM) or any(
        "card" in match[0]  # "the machine kept my card" has the card in the middle
        for match in re.finditer(rf"\b({PROBLEMS})\b", text)
    )
    new_card = any(_has(f"({pattern})", text) for pattern in NEW_CARD)
    if _has("card", text) and (problem or (new_card and not _has(OTHER_CARD, text))):
        found.append("card_replacement")
    if any(_has(f"({pattern})", text) for pattern in LIMITS):
        found.append("limit_increase")
    return tuple(found)
