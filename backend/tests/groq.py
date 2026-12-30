"""Plays Groq in the tests. conftest.py makes every real call fail."""

import json

import httpx
import pytest
from pydantic import SecretStr

from app import reader
from app.config import get_settings

KEY = "invented-key-123"
BIG, SMALL = reader.MODELS
QUOTES = dict.fromkeys(reader.Quotes.model_fields)
EMPTY = {
    "requests": [],
    "fee_kind": None,
    "fee_amount": None,
    "card_reason": None,
    "new_limit": None,
}


def form(quotes=None, **values):
    return {**EMPTY, **values, "quotes": {**QUOTES, **(quotes or {})}}


GOOD = form(
    {"fee_refund": "reverse the late fee", "fee_kind": "late fee", "fee_amount": "300 rupees"},
    requests=["fee_refund"],
    fee_kind="late",
    fee_amount=300,
)


def answer(content, status=200, **headers):
    text = content if isinstance(content, str) else json.dumps(content)
    body = {"choices": [{"message": {"content": text}}]}
    return httpx.Response(status, json=body, headers=headers)


class Groq:
    """Plays Groq. reply: a response, an error, or a function of the model."""

    def __init__(self):
        self.reply, self.requests = answer(GOOD), []

    def __call__(self, transport, request):
        body = json.loads(request.read())
        self.requests.append((request, body))
        reply = self.reply
        if callable(reply) and not isinstance(reply, httpx.Response):
            reply = reply(body["model"])
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply.status_code, content=reply.content, headers=reply.headers)

    @property
    def models(self):
        return [body["model"] for _, body in self.requests]


@pytest.fixture
def groq(monkeypatch):
    monkeypatch.setattr(get_settings(), "groq_api_key", SecretStr(KEY))
    fake = Groq()
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda self, request: fake(self, request)
    )
    return fake
