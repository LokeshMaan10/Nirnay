"""The steps of one chat message: read it, look into the documents, decide.

Each step is a function that existed before, in service.py. LangGraph can run them as a graph
(AGENT_LAYER=langgraph); without it they are called one after the other. Both ways do the same,
and the tests run with both. No step here chooses an outcome: that is plain code in app/engine.
LangGraph needs about 21 MB of memory, so it is only imported when it is switched on.
"""

import logging
import uuid
from dataclasses import dataclass
from typing import TypedDict

from sqlalchemy.orm import Session

from app import answers, reader, service
from app.config import get_settings

log = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class Message:
    """What came in. The steps get it, but never change it."""

    db: Session
    session_id: uuid.UUID
    client_id: uuid.UUID
    text: str | None = None
    button: service.Button | None = None


class State(TypedDict, total=False):
    """What the steps have found out so far."""

    answer: reader.Answer  # what the language model read, if it was asked
    reply: answers.Reply | None  # what the documents say, if the text is a question


# ---------- the steps ----------


def read(state: State, message: Message) -> State:
    """May take seconds, so it runs before the database lock is taken."""
    m = message
    return {"answer": service.read_first(m.db, m.session_id, m.client_id, m.text)}


def documents(state: State, message: Message) -> State:
    m = message
    reply = service.answer_first(m.db, m.session_id, m.client_id, m.text, state["answer"])
    return {"reply": reply}


def decide(state: State, message: Message) -> State:
    """Takes the lock, looks at everything again, and does what the policy says. Not saved yet:
    the caller commits, so that all of it counts or nothing."""
    m = message
    service.handle(
        m.db, m.session_id, m.client_id, m.text, m.button, state.get("answer"), state.get("reply")
    )
    return {}


def first_step(message: Message) -> str:
    """A pressed button is clear. There is nothing to read and nothing to look up."""
    return "decide" if message.text is None else "read"


def after_read(state: State) -> str:
    """If the language model sees a request in the text, it is no question about the rules."""
    reading = state["answer"].reading
    return "decide" if reading is not None and reading.requests else "documents"


# ---------- running them ----------

_graph = None


def load() -> None:
    """Once, at startup. If LangGraph can't be loaded, the plain calls do the same."""
    global _graph
    _graph = None
    if get_settings().agent_layer != "langgraph":
        return
    try:
        _graph = _build()
    except Exception as exc:
        log.error("LangGraph could not be loaded: %s", type(exc).__name__)


def way() -> str:
    return "off" if _graph is None else "langgraph"


def _build():
    from langgraph.graph import END, START, StateGraph
    from langgraph.runtime import Runtime

    def node(step):
        def run(state: State, runtime: Runtime[Message]) -> State:
            return step(state, runtime.context)

        return run

    def begin(state: State, runtime: Runtime[Message]) -> str:
        return first_step(runtime.context)

    graph = StateGraph(State, context_schema=Message)
    for step in (read, documents, decide):
        graph.add_node(step.__name__, node(step))
    graph.add_conditional_edges(START, begin, ["read", "decide"])
    graph.add_conditional_edges("read", after_read, ["documents", "decide"])
    graph.add_edge("documents", "decide")
    graph.add_edge("decide", END)
    return graph.compile()  # no checkpointer: what must be kept is in our own database


def run(message: Message) -> None:
    if _graph is not None:
        from langsmith import tracing_context

        # LangSmith comes with LangGraph and could send every message to another company.
        # This keeps it off, also if somebody sets its environment variables.
        with tracing_context(enabled=False):
            _graph.invoke({}, context=message)
        return
    state: State = {}
    step = first_step(message)
    if step == "read":
        state |= read(state, message)
        step = after_read(state)
    if step == "documents":
        state |= documents(state, message)
    decide(state, message)
