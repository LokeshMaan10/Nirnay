"""An MCP server with three tools, so that another AI app can ask Nirnay about its rules.

The tools only read. None of them approves, declines, refunds or changes anything, and there is
no way from here to the chats, the database or a key: it uses the search and the decision engine,
and nothing else. It runs on the computer of the person who uses it, not on the website's server.

python mcp_server/server.py     # the AI app starts this and talks to it over stdin and stdout
"""

import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Literal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from app import search  # noqa: E402
from app.engine import policy  # noqa: E402
from app.engine.decide import decide  # noqa: E402
from app.engine.types import NO_SUCH_FEE, Account, Decision, Fee, Request  # noqa: E402
from app.ml import meaning  # noqa: E402
from app.profiles import PROFILES, Profile, full_label  # noqa: E402

NOTHING_DONE = "This was only a check. Nothing was approved, declined or changed."

# The section of the policy behind each reason of the engine
SECTIONS = {
    "account_blocked": "5.2",
    "card_address_changed": "3.3",
    "card_compromised": "3.2",
    "card_many_replacements": "3.4",
    "card_ok": "3.1",
    "card_reason_unclear": "3.6",
    "fee_already_refunded": "2.6",
    "fee_large": "2.3",
    "fee_medium": "2.2",
    "fee_not_found": "2.7",
    "fee_recent_refund": "2.5",
    "fee_small": "2.1",
    "fee_too_old": "2.4",
    "fee_unclear": "2.7",
    "limit_human": "4.1",
    "limit_unclear": "4.2",
}

server = MCPServer(
    "nirnay",
    instructions="Nirnay is a demo of a card company's service desk with invented customers. "
    "These tools only read. They can't approve, decline or change anything, so never tell "
    "anybody that a request was made or decided.",
)
ONLY_READS = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


class Rule(BaseModel):
    source: str
    title: str
    text: str


class Rules(BaseModel):
    answers_the_question: bool = Field(description="False: these are only the closest rules")
    rules: list[Rule]


class DemoFee(BaseModel):
    fee_number: int
    kind: str
    rupees: int
    charged_days_ago: int
    refunded_days_ago: int | None


class DemoCustomer(BaseModel):
    customer: int
    about: str
    card_status: str
    credit_limit: int
    fees: list[DemoFee]
    address_changed_days_ago: int | None
    new_cards_days_ago: list[int]


class Check(BaseModel):
    result: Literal["automatic", "code", "declined", "person", "question"]
    explanation: str
    reason: str
    rule: Rule
    policy_version: str
    note: str = NOTHING_DONE


@server.tool(annotations=ONLY_READS)
def search_rules(question: Annotated[str, Field(min_length=1, max_length=300)]) -> Rules:
    """Find the rules that answer a question about fees, new cards or credit limits. Returns up to
    three passages word for word, with their source."""
    found = search.search(question, first=3)
    return Rules(answers_the_question=found.is_found, rules=[_rule(p) for p in found.passages])


@server.tool(annotations=ONLY_READS)
def list_demo_customers() -> list[DemoCustomer]:
    """The eight invented customers of the demo, with the facts that the rules look at."""
    return [
        DemoCustomer(
            customer=number,
            about=full_label(key),
            card_status=p.status,
            credit_limit=p.credit_limit,
            fees=[
                DemoFee(
                    fee_number=i,
                    kind=fee.kind,
                    rupees=fee.amount,
                    charged_days_ago=fee.days_ago,
                    refunded_days_ago=fee.refunded_days_ago,
                )
                for i, fee in enumerate(p.fees, 1)
            ],
            address_changed_days_ago=p.address_changed_days_ago,
            new_cards_days_ago=list(p.replaced_days_ago),
        )
        for number, (key, p) in enumerate(PROFILES.items(), 1)
    ]


@server.tool(annotations=ONLY_READS)
def check_request(
    customer: Annotated[int, Field(ge=1, le=len(PROFILES))],
    request: Literal["fee_refund", "card_replacement", "limit_increase"],
    fee_number: Annotated[int | None, Field(ge=1, description="for fee_refund")] = None,
    card_reason: Annotated[
        Literal["lost", "stolen", "damaged", "swallowed", "compromised"] | None,
        Field(description="for card_replacement; compromised: someone else has the card details"),
    ] = None,
    new_limit: Annotated[
        int | None, Field(ge=1, description="for limit_increase: the whole limit, in rupees")
    ] = None,
) -> Check:
    """What the rules would say about a request of a demo customer. Only a check: it makes no
    request and changes nothing."""
    today = date.today()
    account = _account(list(PROFILES.values())[customer - 1], today)
    fee_ids = {fee.id for fee in account.fees}
    decision = decide(
        Request(
            intent=request,
            confidence=1.0,
            fee_id=fee_number if fee_number in {None, *fee_ids} else NO_SUCH_FEE,
            card_reason=card_reason,
            requested_limit=new_limit,
        ),
        account,
        today,
    )
    result, explanation = _in_words(decision)
    return Check(
        result=result,
        explanation=explanation,
        reason=decision.reason,
        rule=_rule(search.rule("nirnay", SECTIONS[decision.reason])),
        policy_version=policy.VERSION,
    )


def _account(profile: Profile, today: date) -> Account:
    def ago(days: int | None) -> date | None:
        return None if days is None else today - timedelta(days=days)

    return Account(
        status=profile.status,
        fees=tuple(
            Fee(number, fee.amount, ago(fee.days_ago), ago(fee.refunded_days_ago), fee.kind)
            for number, fee in enumerate(profile.fees, 1)
        ),
        address_changed_on=ago(profile.address_changed_days_ago),
        replaced_on=tuple(ago(days) for days in profile.replaced_days_ago),
        credit_limit=profile.credit_limit,
    )


def _in_words(decision: Decision) -> tuple[str, str]:
    """The engine writes to the customer. Here it is only about what would happen."""
    if decision.next_step == "confirm":
        return "automatic", "Nirnay would ask the customer for a yes, and then do it."
    if decision.next_step == "ask_otp":
        return "code", "Nirnay would ask the customer for a one-time code, and then do it."
    if decision.next_step == "ask_customer":
        return "question", f"Something is missing. Nirnay would ask: {decision.message}"
    if decision.next_step == "human":
        return "person", "A person would decide."
    if decision.outcome == "declined":
        return "declined", "Nirnay would decline it. The customer could still ask for a person."
    raise ValueError("Without a yes or a code the engine never acts")


def _rule(passage: search.Passage) -> Rule:
    name = {"nirnay": "Nirnay policy", "rbi": "RBI rules for all banks"}[passage.document]
    return Rule(source=f"{name} {passage.place}", title=passage.title, text=passage.text)


def load() -> None:
    models = ROOT / "models"
    try:
        meaning.load(models)
    except Exception as exc:  # the search then compares words
        print(f"No search model: {type(exc).__name__}", file=sys.stderr)
    search.load(models)


if __name__ == "__main__":
    load()
    server.run()
