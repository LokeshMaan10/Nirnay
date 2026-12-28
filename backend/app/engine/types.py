"""What goes into a decision and what comes out."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Fee:
    id: int
    amount: int  # whole rupees
    charged_on: date
    refunded_on: date | None = None


@dataclass(frozen=True)
class Account:
    """Facts about the customer. None means "never happened", so nothing has a default:
    whoever builds an Account must state every fact."""

    status: str  # active, frozen or fraud_review
    fees: tuple[Fee, ...]
    address_changed_on: date | None
    replaced_on: tuple[date, ...]  # earlier card replacements
    credit_limit: int


@dataclass(frozen=True)
class Request:
    intent: str  # fee_refund, card_replacement, limit_increase or other
    confidence: float
    asked_before: bool = False  # the customer was already asked once what they want
    fee_id: int | None = None  # None: it is unclear which fee is meant
    card_reason: str | None = None
    requested_limit: int | None = None
    otp_passed: bool = False


@dataclass(frozen=True)
class Risk:
    """Shown to the human reviewer. It never changes a decision."""

    probability: float
    band: str


@dataclass(frozen=True)
class Decision:
    tier: int  # 0 act, 1 act after OTP, 2 a human decides, 3 escalate, no action
    # approved, declined, needs_info or escalated. None: waiting for the OTP.
    outcome: str | None
    next_step: str  # act, ask_otp, ask_customer or human
    reason: str  # a short code, saved in the audit log
    message: str  # a plain sentence for the customer
    policy_version: str
    risk: Risk | None = None
