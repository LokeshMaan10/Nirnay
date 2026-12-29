"""How amounts are written in every text: 2,00,000. Only for writing, never for reading."""

import re


def indian(amount: float) -> str:
    """The last three digits together, then groups of two: 1234567 becomes 12,34,567."""
    digits = str(abs(round(amount)))
    front, groups = digits[:-3], [digits[-3:]]
    while front:
        front, groups = front[:-2], [front[-2:], *groups]
    return ("-" if amount < 0 else "") + ",".join(groups)


def rewrite(text: str) -> str:
    """For finished sentences from risk/explain.py, which writes 200,000."""
    return re.sub(r"\d{1,3}(,\d{3})+", lambda found: indian(int(found[0].replace(",", ""))), text)
