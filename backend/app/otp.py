"""The mock one-time code. The database only gets a hash; the code itself stays in memory for
five minutes, because the page has to show it as a "Demo SMS"."""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta

from app.config import get_settings

VALID_FOR = timedelta(minutes=5)
TRIES = 3

_no_secret = secrets.token_hex(32)  # used when SESSION_SECRET is not set
_sent: dict[int, tuple[str, datetime]] = {}  # request id: the code, and until when


def _hash(request_id: int, code: str) -> str:
    # A key is needed: with only a million possible codes, a plain hash could be reversed.
    key = get_settings().session_secret or _no_secret
    return hmac.new(key.encode(), f"{request_id}:{code}".encode(), hashlib.sha256).hexdigest()


def create(request_id: int, now: datetime) -> tuple[str, datetime]:
    """Make a code and "send" it. Returns what the database may know: hash and expiry."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    expires = now + VALID_FOR
    for old in [i for i, (_, until) in _sent.items() if until < now]:
        del _sent[old]
    _sent[request_id] = (code, expires)
    return _hash(request_id, code), expires


def demo_sms(request_id: int, now: datetime) -> str | None:
    code, expires = _sent.get(request_id, (None, now))
    return code if now < expires else None


def forget(request_id: int) -> None:
    _sent.pop(request_id, None)


def is_right(request_id: int, code: str, saved_hash: str) -> bool:
    return hmac.compare_digest(_hash(request_id, code), saved_hash)


def hide(text: str, requests: list[tuple[int, str]]) -> str:
    """Remove a real code from a text before it is saved. requests: (id, hash) with a code."""
    if not requests:
        return text
    # Every run of six digits, also with spaces or dashes in between, and inside longer numbers.
    found = {match[1] for match in re.finditer(r"(?=(\d(?:[\s.\-]*\d){5}))", text)}
    for written in found:
        digits = re.sub(r"\D", "", written)
        if any(is_right(request_id, digits, saved) for request_id, saved in requests):
            text = text.replace(written, "[code]")
    return text
