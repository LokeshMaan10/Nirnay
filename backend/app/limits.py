"""Basic limits for a public demo. Counted in memory, so a restart clears them.

This slows down a careless script. It is not real protection against an attack.
"""

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

SESSIONS_A_DAY = 500  # for everyone together, counted in the database


class Limit:
    def __init__(self, count: int, seconds: int):
        self.count, self.seconds = count, seconds
        self.times: dict[str, deque[float]] = defaultdict(deque)

    def is_full(self, key: str) -> bool:
        now = time.monotonic()
        if len(self.times) > 10_000:  # don't let the memory grow without end
            self.times = defaultdict(
                deque, {k: t for k, t in self.times.items() if t and now - t[-1] < self.seconds}
            )
        times = self.times[key]
        while times and now - times[0] >= self.seconds:
            times.popleft()
        return len(times) >= self.count

    def add(self, key: str) -> None:
        self.times[key].append(time.monotonic())

    def check(self, key: str) -> None:
        if self.is_full(key):
            raise too_many()
        self.add(key)

    def clear(self) -> None:
        self.times.clear()


def too_many() -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Try again later.")


messages = Limit(30, 60)  # for each address
sessions = Limit(10, 3600)  # for each address
wrong_passwords = Limit(5, 60)  # for everyone together, so a new address doesn't help


def address(request: Request) -> str:
    """The visitor's address. On Render the connection itself comes from a proxy, so everybody
    would look the same. Cloudflare, which sits in front of it, puts the address in this header."""
    header = request.headers.get("cf-connecting-ip")
    return header or (request.client.host if request.client else "unknown")
