"""The MCP server: three tools that only read."""

import sys
from pathlib import Path

import anyio
import pytest
from mcp import Client, StdioServerParameters

from app import config, db, service
from app.profiles import PROFILES

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "mcp_server"))
import server as mcp_server  # noqa: E402

KEYS = list(PROFILES)


@pytest.fixture(autouse=True)
def loaded(client):
    """The app has loaded the models and the policy already."""


def ask(tool, **values):
    async def run():
        async with Client(mcp_server.server) as c:
            return await c.call_tool(tool, values)

    return anyio.run(run)


def answer(tool, **values):
    result = ask(tool, **values)
    assert not result.is_error, result.content
    return result.structured_content


def test_exactly_three_tools_and_all_only_read():
    async def run():
        async with Client(mcp_server.server) as c:
            return (await c.list_tools()).tools

    tools = {tool.name: tool for tool in anyio.run(run)}
    assert set(tools) == {"search_rules", "list_demo_customers", "check_request"}
    for tool in tools.values():
        assert tool.annotations.read_only_hint and not tool.annotations.destructive_hint


def test_search():
    found = answer("search_rules", question="how old can a fee be?")
    assert found["answers_the_question"] and len(found["rules"]) <= 3
    assert found["rules"][0]["source"] == "Nirnay policy 2.4"
    assert "90 days" in found["rules"][0]["text"]
    assert not answer("search_rules", question="Who won the match?")["answers_the_question"]


def test_customers():
    customers = answer("list_demo_customers")["result"]
    assert [c["customer"] for c in customers] == list(range(1, 9))
    assert customers[0]["fees"][0]["rupees"] == 300
    # Income, debts and scores are only for the person who decides about a limit.
    assert not any(word in str(customers).lower() for word in ("income", "debt", "external"))


@pytest.mark.parametrize(
    ("customer", "values", "result", "source"),
    [
        ("small_fee", {"request": "fee_refund", "fee_number": 1}, "automatic", "2.1"),
        ("medium_fee", {"request": "fee_refund", "fee_number": 1}, "code", "2.2"),
        ("large_fee", {"request": "fee_refund", "fee_number": 1}, "person", "2.3"),
        ("old_fee", {"request": "fee_refund", "fee_number": 1}, "declined", "2.4"),
        ("recent_refund", {"request": "fee_refund", "fee_number": 1}, "declined", "2.5"),
        ("recent_refund", {"request": "fee_refund", "fee_number": 2}, "declined", "2.6"),
        ("two_fees", {"request": "fee_refund"}, "question", "2.7"),
        ("two_fees", {"request": "fee_refund", "fee_number": 9}, "question", "2.7"),
        ("small_fee", {"request": "card_replacement", "card_reason": "lost"}, "code", "3.1"),
        (
            "small_fee",
            {"request": "card_replacement", "card_reason": "compromised"},
            "person",
            "3.2",
        ),
        ("new_address", {"request": "card_replacement", "card_reason": "lost"}, "person", "3.3"),
        ("old_fee", {"request": "card_replacement", "card_reason": "lost"}, "person", "3.4"),
        ("small_fee", {"request": "card_replacement"}, "question", "3.6"),
        ("small_fee", {"request": "limit_increase", "new_limit": 90_000}, "person", "4.1"),
        ("small_fee", {"request": "limit_increase", "new_limit": 10_000}, "question", "4.2"),
        ("frozen", {"request": "fee_refund", "fee_number": 1}, "person", "5.2"),
    ],
)
def test_check(customer, values, result, source):
    check = answer("check_request", customer=KEYS.index(customer) + 1, **values)
    assert (check["result"], check["rule"]["source"]) == (result, f"Nirnay policy {source}")
    assert check["note"] == mcp_server.NOTHING_DONE
    assert "Done." not in check["explanation"]


@pytest.mark.parametrize(
    "values",
    [
        {"customer": 0, "request": "fee_refund"},
        {"customer": 9, "request": "fee_refund"},
        {"customer": 1, "request": "close_card"},
        {"customer": 1, "request": "limit_increase", "new_limit": -5},
        {"customer": 1, "request": "card_replacement", "card_reason": "bored"},
    ],
)
def test_wrong_values_are_refused(values):
    assert ask("check_request", **values).is_error


@pytest.mark.db
@pytest.mark.parametrize("profile", KEYS)
def test_the_check_says_the_same_as_the_chat(start, understand, profile):
    """A refund of the first fee: what the tool says is what then happens in the chat."""
    understand("fee_refund")
    fee = PROFILES[profile].fees[0]
    chat = start(profile)
    chat.say(f"refund my {fee.kind} of {fee.amount} rupees")
    row = chat.audit[-1]
    check = answer(
        "check_request", customer=KEYS.index(profile) + 1, request="fee_refund", fee_number=1
    )
    assert check["reason"] == row.reason
    steps = {"automatic": "confirm", "code": "ask_otp", "declined": "act", "person": "human"}
    assert steps[check["result"]] == row.next_step


def test_no_way_to_the_database_the_settings_or_the_service(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("not allowed")

    monkeypatch.setattr(config, "Settings", refuse)
    config.get_settings.cache_clear()
    monkeypatch.setattr(db, "get_engine", refuse)
    for name in ("handle", "perform", "start_session"):
        monkeypatch.setattr(service, name, refuse)
    try:
        answer("search_rules", question="how old can a fee be?")
        answer("list_demo_customers")
        answer("check_request", customer=1, request="fee_refund", fee_number=1)
    finally:
        config.get_settings.cache_clear()
    names = vars(mcp_server)
    assert not {"service", "review", "db", "agent"} & set(names)


def test_as_its_own_program():
    """Started the way an AI app starts it."""

    async def run():
        program = StdioServerParameters(
            command=sys.executable, args=[str(ROOT / "mcp_server" / "server.py")]
        )
        with anyio.fail_after(90):
            async with Client(program) as c:
                return await c.call_tool("search_rules", {"question": "how old can a fee be?"})

    result = anyio.run(run)
    assert result.structured_content["rules"][0]["source"] == "Nirnay policy 2.4"
