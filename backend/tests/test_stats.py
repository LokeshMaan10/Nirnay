"""The four counters of the reviewer page, the customer in the queue, and the bars."""

from datetime import timedelta

import pytest
from sqlalchemy import text

from app import facts
from app.db import get_engine
from app.schemas import FactView


def test_the_counters_need_a_login(client_without_db, on):
    assert client_without_db.get("/review/stats").status_code == 401


def test_limit_change_only_with_a_known_limit():
    assert facts.limit_change([]) is None
    lines = [
        FactView(label="Limit now", value="40,000 rupees"),
        FactView(label="Limit wanted", value="90,000 rupees"),
    ]
    assert facts.limit_change(lines) is None
    lines.append(FactView(label="Difference", value="50,000 rupees, 2.25 times as high"))
    change = facts.limit_change(lines)
    assert (change.text, change.times) == ("40,000 → 90,000 rupees", "2.25 times as high")


pytest_db = pytest.mark.db


def move(request_id, **columns):
    """Set times back, as if it had happened earlier."""
    names = ", ".join(f"{name} = now() - :{name}" for name in columns)
    with get_engine().begin() as db:
        db.execute(
            text(f"UPDATE service_requests SET {names} WHERE id = :id"),
            {"id": request_id, **columns},
        )


@pytest_db
def test_what_counts(start, understand, reviewer):
    def stats():
        response = reviewer.client.get("/review/stats", headers=reviewer.headers)
        return response.json()

    def change(before):
        now = stats()
        names = ("waiting", "decided_by_person", "without_person", "handled")
        return tuple(now[name] - before[name] for name in names)

    understand("fee_refund")
    before = stats()
    chat = start("small_fee")
    chat.say("refund the late fee")
    assert change(before) == (0, 0, 0, 0)  # the customer still has to answer
    chat.press("yes")
    assert change(before) == (0, 0, 1, 1)  # approved with nobody
    old = chat.requests[0].id

    before = stats()
    chat = start("small_fee")
    chat.say("refund the late fee")
    chat.press("no")
    assert change(before) == (0, 0, 0, 0)  # stopped by the customer

    before = stats()
    chat = start("old_fee")
    chat.say("refund the late fee")
    assert change(before) == (0, 0, 1, 1)  # declined with nobody
    chat.press("person")
    assert change(before) == (1, 0, 0, 1)  # but now a person has to look
    reviewer.act(chat.requests[0].id, "decline", decline_reason="fee_too_old")
    assert change(before) == (0, 1, 0, 1)

    before = stats()
    move(old, created_at=timedelta(hours=25), finished_at=timedelta(hours=25))
    assert change(before) == (0, 0, -1, -1)  # older than a day
    before = stats()
    move(chat.requests[0].id, created_at=timedelta(hours=25))
    assert change(before) == (0, 0, 0, -1)  # an old request, decided today
    move(chat.requests[0].id, finished_at=timedelta(hours=25))
    assert change(before) == (0, -1, 0, -1)


@pytest_db
def test_longest_wait_and_customer_like_the_queue(start, build, understand, reviewer):
    understand("limit_increase")
    demo, own = start("new_address"), build()
    for chat in (demo, own):
        chat.say("raise my limit to 90,000")
    queue = {item["id"]: item for item in reviewer.queue()}
    assert queue[demo.requests[0].id]["customer"] == demo.view["customer"]
    assert queue[own.requests[0].id]["customer"] == "New customer, built by a visitor"
    stats = reviewer.client.get("/review/stats", headers=reviewer.headers).json()
    assert stats["waiting"] == len(queue)
    assert stats["oldest_waiting_since"] == min(i["waiting_since"] for i in queue.values())


@pytest_db
def test_bars_and_large_text(start, build, understand, reviewer):
    understand("limit_increase")
    demo, own = start("new_address"), build()
    for chat in (demo, own):
        chat.say("raise my limit to 90,000")
    body = reviewer.open(demo.requests[0].id)
    assert body["limit_change"] == {"text": "40,000 → 90,000 rupees", "times": "2.25 times as high"}
    bars = {f["label"]: f["share"] for f in body["summary"] if f["share"] is not None}
    assert bars == {
        "Share of card limits in use": pytest.approx(0.9),
        "Payments": pytest.approx(8 / 12),
    }
    # A finished request keeps the text and the bars that the reviewer saw.
    after = reviewer.act(demo.requests[0].id, "approve").json()
    assert after["limit_change"] == body["limit_change"] and after["summary"] == body["summary"]
    # Somebody new to credit: nothing is known, so there is no bar.
    assert all(f["share"] is None for f in reviewer.open(own.requests[0].id)["summary"])

    understand("fee_refund")
    chat = start("large_fee")
    chat.say("refund the annual fee")
    body = reviewer.open(chat.requests[0].id)
    assert body["limit_change"] is None
    assert [f["label"] for f in body["summary"] if f["share"] is not None] == ["Payments"]
