"""LangGraph runs the same steps as the plain calls. The other tests can run with it too:
AGENT_LAYER=langgraph pytest"""

import os
import subprocess
import sys

import pytest
from langsmith import utils as langsmith

from app import agent, service
from app.config import get_settings
from app.reader import OFF, Answer, Reading

BUTTON = service.Button("yes")
ROUTES = {
    "a button": (None, BUTTON, OFF, ["handle"]),
    "a text": ("hello", None, OFF, ["read_first", "answer_first", "handle"]),
    "nothing read": (
        "hello",
        None,
        Answer("used", Reading()),
        ["read_first", "answer_first", "handle"],
    ),
    "a request read": (
        "refund it",
        None,
        Answer("used", Reading(requests=("fee_refund",))),
        ["read_first", "handle"],
    ),
}


@pytest.fixture(params=["off", "langgraph"])
def way(request, monkeypatch):
    before = agent._graph
    monkeypatch.setattr(get_settings(), "agent_layer", request.param)
    agent.load()
    assert agent.way() == request.param
    yield request.param
    agent._graph = before


@pytest.fixture
def calls(monkeypatch):
    """The three functions of the service only write down how they are called."""
    seen = []

    def fake(name, result):
        def call(*args):
            seen.append((name, args))
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(service, name, call)

    fake("handle", None)
    fake("answer_first", "a reply")
    return seen, fake


@pytest.mark.parametrize("case", ROUTES)
def test_the_steps(way, calls, case):
    text, button, answer, steps = ROUTES[case]
    seen, fake = calls
    fake("read_first", answer)
    agent.run(agent.Message("db", "session", "client", text, button))
    assert [name for name, _ in seen] == steps
    given = answer if text else None
    reply = "a reply" if "answer_first" in steps else None
    assert seen[-1][1] == ("db", "session", "client", text, button, given, reply)


@pytest.mark.parametrize("name", ["read_first", "answer_first", "handle"])
@pytest.mark.parametrize("error", [service.NotFound(), service.NotPossible("no"), OSError("x")])
def test_an_error_comes_out_unchanged_and_ends_everything(way, calls, name, error):
    seen, fake = calls
    fake("read_first", OFF)
    fake(name, error)
    with pytest.raises(type(error)) as caught:
        agent.run(agent.Message("db", "session", "client", "hello"))
    assert caught.value is error and seen[-1][0] == name


def test_nothing_goes_to_langsmith(calls, monkeypatch):
    for key in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_API_KEY"):
        monkeypatch.setenv(key, "true")
    langsmith.get_env_var.cache_clear()
    monkeypatch.setattr(agent, "_graph", agent._build())
    try:
        assert langsmith.tracing_is_enabled()  # it would be on
        inside = []
        monkeypatch.setattr(
            service, "handle", lambda *args: inside.append(langsmith.tracing_is_enabled())
        )
        agent.run(agent.Message("db", "session", "client", None, BUTTON))
        assert inside == [False]
    finally:
        monkeypatch.undo()
        langsmith.get_env_var.cache_clear()


def test_if_langgraph_is_missing_the_plain_calls_do_it(calls, monkeypatch):
    seen, fake = calls
    monkeypatch.setattr(agent, "_graph", None)
    monkeypatch.setattr(get_settings(), "agent_layer", "langgraph")
    monkeypatch.setitem(sys.modules, "langgraph.graph", None)
    agent.load()
    assert agent.way() == "off"
    agent.run(agent.Message("db", "session", "client", None, BUTTON))
    assert len(seen) == 1


@pytest.mark.parametrize(("value", "loaded"), [("", False), ("off", False), ("langgraph", True)])
def test_off_means_that_it_is_not_even_imported(value, loaded):
    code = (
        "import sys; from app import agent; import app.main; agent.load();"
        "print(any(name.startswith(('langgraph', 'langchain')) for name in sys.modules))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "AGENT_LAYER": value},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.stdout.strip() == str(loaded), done.stderr


@pytest.mark.db
def test_a_whole_request(way, start, understand):
    understand("fee_refund")
    chat = start("small_fee")
    chat.say("refund my late fee")
    assert chat.prompt["kind"] == "confirm" and chat.requests[0].outcome is None
    chat.press("yes")
    assert chat.requests[0].outcome == "approved"
    assert chat.post(button={"action": "yes"}).status_code == 409
