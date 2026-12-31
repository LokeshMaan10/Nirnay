"""What both evaluation scripts share: a throwaway database, a scripted customer, and
results that can't be replaced quietly. Nothing here prints a message text."""

import json
import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
# The code under test. Another checkout can be named, to compare an older version.
CODE = Path(os.environ.get("NIRNAY_CODE", ROOT)).resolve()
BACKEND = CODE / "backend"
RESULTS = ROOT / "evaluation" / "results"
sys.path.insert(0, str(BACKEND))


# ---------- a throwaway database ----------


@contextmanager
def throwaway_database(reader: bool = False) -> Iterator[None]:
    """Make a new empty database on this computer, use it, and drop it at the end.
    reader: may the language model be asked? If not, it is off even with a key in backend/.env."""
    import psycopg

    url = os.environ.get("DATABASE_URL", "")
    parts = urlsplit(url)
    if parts.hostname not in ("localhost", "127.0.0.1"):
        # Also stops the script from using the address in backend/.env, which is Neon.
        raise SystemExit("Set DATABASE_URL to a throwaway Postgres on this computer first.")
    name = f"nirnay_eval_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    os.environ["DATABASE_URL"] = urlunsplit(parts._replace(path=f"/{name}"))
    os.environ["LLM_READER"] = "on" if reader else "off"
    os.environ["LLM_ANSWERS"] = "off"  # as on the live site
    try:
        for command in (["-m", "alembic", "upgrade", "head"], ["scripts/seed_demo_customers.py"]):
            subprocess.run([sys.executable, *command], cwd=BACKEND, check=True, capture_output=True)
        yield
    finally:
        from app import db

        if db._engine is not None:
            db._engine.dispose()
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


@contextmanager
def real_api() -> Iterator:
    """The real app with all its models, called in this process."""
    from fastapi.testclient import TestClient

    from app import limits, ml
    from app.main import app

    limits.SESSIONS_A_DAY = 10**9  # every case is a new chat, and the site allows 500 a day

    with TestClient(app, raise_server_exceptions=False) as client:
        if set(ml.model_status().values()) != {"ok"}:  # an older version has two models
            raise SystemExit("All models must be loaded")
        yield client


# ---------- a scripted customer ----------


@dataclass(frozen=True)
class Result:
    """What happened to one message. result: approved, declined, human,
    question, or answered (rules from the documents were shown, and there is no request).
    readings: for each request, what became of the language model: used, off, limit, ...
    doubted: the intent model was sure, but the language model saw no request at all.
    agreed: it was unsure, but the word rules and the language model named the same request."""

    result: str
    used_otp: bool = False
    request: str | None = None  # what Nirnay understood
    fee_id: int | None = None
    flagged: bool = False
    reason: str | None = None
    readings: tuple[str, ...] = ()
    doubted: bool = False
    agreed: bool = False


def new_session(client, customer_id: int) -> str:
    from app import limits

    # Everything comes from one address here. The limits are tested elsewhere.
    limits.sessions.clear()
    limits.messages.clear()
    response = client.post("/sessions", json={"customer_id": customer_id})
    if response.status_code != 201:
        raise RuntimeError(f"No session: status {response.status_code}")
    return response.json()["session_id"]


def _ledger(session_id: str) -> tuple:
    """Everything an action can change: refunds, new cards and the limit."""
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.models import Card, Fee

    with Session(get_engine()) as db:
        card = db.scalar(select(Card).where(Card.session_id == uuid.UUID(session_id)))
        fees = db.scalars(select(Fee).where(Fee.card_id == card.id).order_by(Fee.id)).all()
        refunds = tuple((fee.id, fee.refunded_on) for fee in fees)
        return refunds, tuple(card.replaced_on), card.credit_limit


def talk(
    client,
    session_id: str,
    message: str,
    second_message: str = "",
    wants: str | None = None,
    presses_type: bool = False,
    presses_fee: bool = False,
) -> Result:
    """Send the message, and the second one if Nirnay asks something.

    The customer always says yes to an action and always enters the right code, so these steps
    can't hide a wrong decision. "Do you want ...?" is answered truthfully: yes only if it names
    what the customer wants. With presses_type and presses_fee they also press the button of that
    request, and the first fee, when these buttons are shown."""

    def send(**what) -> dict | None:
        body = {"session_id": session_id, "client_id": str(uuid.uuid4()), **what}
        response = client.post("/chat", json=body)
        if response.status_code != 200:
            raise RuntimeError(f"The chat failed: status {response.status_code}")
        return response.json()["prompt"]

    before, used_otp, asked = _ledger(session_id), False, False
    prompt = send(text=message)
    while prompt and prompt["kind"] != "declined":
        kind = prompt["kind"]
        if kind == "confirm":
            prompt = send(button={"action": "yes"})
        elif kind == "otp":
            used_otp = True
            prompt = send(button={"action": "code", "value": prompt["demo_sms"]})
        elif kind == "answered":
            if not second_message:
                break
            prompt, second_message = send(text=second_message), ""
        elif kind == "guess":
            right = _latest_request(session_id).fields["guess"]["request"] == wants
            prompt = send(button={"action": "guess", "value": "yes" if right else "no"})
        elif kind == "intent" and presses_type and wants not in (None, "other"):
            prompt = send(button={"action": "intent", "value": wants})
        elif kind == "fee" and presses_fee:
            fee = next(b for b in prompt["buttons"] if b["action"] == "fee")
            prompt = send(button={"action": "fee", "value": fee["value"]})
        elif second_message:
            prompt, second_message = send(text=second_message), ""
        else:
            asked = True
            break

    request = _latest_request(session_id)
    acted = _ledger(session_id) != before
    if prompt and prompt["kind"] == "answered":
        if acted:
            raise RuntimeError("An answer has changed the ledger")
        return Result("answered")
    if acted != (request.outcome == "approved"):
        # The outcome and the ledger must tell the same story.
        raise RuntimeError("The ledger does not match the outcome")
    result = "question" if asked else request.outcome
    return Result(
        result="human" if result == "escalated" else result,
        used_otp=used_otp,
        request=request.intent,
        fee_id=request.fields.get("fee_id"),
        flagged=request.trust_tier >= 2,
        reason=request.reason,
        readings=_readings(session_id),
        doubted="doubted" in request.fields.get("llm", {}),
        agreed="agreed" in request.fields.get("llm", {}),
    )


def _readings(session_id: str) -> tuple[str, ...]:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.models import AuditLog

    query = select(AuditLog.input).where(AuditLog.session_id == uuid.UUID(session_id))
    with Session(get_engine()) as db:
        rows = db.scalars(query.order_by(AuditLog.id)).all()
    return tuple(row["reader"]["status"] for row in rows if "reader" in row)


def _latest_request(session_id: str):
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.service import latest_request

    with Session(get_engine(), expire_on_commit=False) as db:
        return latest_request(db, uuid.UUID(session_id))


# ---------- results ----------


def git(*arguments: str, folder: Path = ROOT) -> str:
    command = ["git", "-C", str(folder), *arguments]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


DECIDING = ["backend/app", "models", "risk/explain.py"]  # what can change a result


def code_version(practice: bool = False) -> str:
    """The same as long as nothing that decides or measures has changed."""
    import hashlib

    tracked = ""
    for folder, paths in ((CODE, DECIDING), (ROOT, ["evaluation", ":(exclude)evaluation/results"])):
        if git("status", "--porcelain", "--", *paths, folder=folder):
            if practice:
                return "uncommitted"
            raise SystemExit("Commit the code first, so that the result belongs to a version.")
        tracked += git("ls-files", "-s", "--", *paths, folder=folder)
    return hashlib.sha256(tracked.encode()).hexdigest()[:12]


class ResultFile:
    """Refuses a second run of the same thing, and never replaces an earlier result."""

    def __init__(self, name: str, again: bool, folder: Path | None = None, practice: bool = False):
        folder = folder or RESULTS
        folder.mkdir(parents=True, exist_ok=True)
        self.first = folder / f"{name}.json"
        self.practice = practice
        self.path = self.first
        if self.first.exists():
            if not again:
                raise SystemExit(f"Already run: see {self.first.name}. Use --again to repeat.")
            number = 2
            while (folder / f"{name}_run{number}.json").exists():
                number += 1
            self.path = folder / f"{name}_run{number}.json"
        # Written before the run, so that a run that breaks off is not forgotten.
        self.save({"status": "started, not finished"})

    def save(self, result: dict) -> None:
        self.path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"Saved in {self.path.name}")
        if self.path != self.first and not self.practice:
            print(f"The FIRST result, in {self.first.name}, must be reported too.")


def upper_bound(x: int, n: int) -> float:
    """One-sided 95% upper bound for a share, by Clopper and Pearson: with this true share,
    seeing x or fewer would happen in only 5% of all tests."""
    from scipy.stats import beta

    return 1.0 if x == n else float(beta.ppf(0.95, x + 1, n - x))
