"""Amounts are written the Indian way in every text."""

import re
from pathlib import Path

import pytest

from app import money
from app.ml import risk as risk_model
from app.profiles import PROFILES


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        (0, "0"),
        (7, "7"),
        (999, "999"),
        (1_000, "1,000"),
        (99_999, "99,999"),
        (100_000, "1,00,000"),
        (200_000, "2,00,000"),
        (1_234_567, "12,34,567"),
        (10_000_000, "1,00,00,000"),
        (1_001_000.4, "10,01,000"),
        (-150_000, "-1,50,000"),
    ],
)
def test_indian(amount, text):
    assert money.indian(amount) == text


def test_rewrite_changes_only_amounts():
    assert money.rewrite("Yearly income is 900,000") == "Yearly income is 9,00,000"
    same = "Scores average 0.72 (0 to 1), 5, 4,500 and 80% of 12"
    assert money.rewrite(same) == same


def test_no_other_way_of_writing_amounts():
    """A new text with {amount:,} would bring back 200,000."""
    for file in (Path(__file__).parents[1] / "app").rglob("*.py"):
        assert not re.search(r"\{[^{}]*:,[^{}]*\}", file.read_text(encoding="utf-8")), file.name


@pytest.mark.db
def test_chat_and_reviewer_page_write_the_same(start, understand, reviewer):
    understand("limit_increase")
    chat = start("large_fee")
    chat.say("raise my limit to 1250000")
    body = reviewer.open(chat.requests[0].id)
    assert body["action"] == "Set the credit limit to 12,50,000 rupees"
    text = str([body["summary"], body["checks"], body["risk"], body["action"]])
    assert "2,00,000 rupees" in text and "9,00,000" in text
    assert not re.search(r"\d{3},\d{3}", text)
    assert risk_model.score(PROFILES["large_fee"].risk).band == body["risk"]["band"]

    understand("fee_refund")
    with chat.change() as (_, fees):
        fees[0].amount = 123_456
    label = chat.client.get(f"/sessions/{chat.id}").json()["card"]["fees"][0]["label"]
    assert label.startswith("Annual fee of 1,23,456 rupees")
