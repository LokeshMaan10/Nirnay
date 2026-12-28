"""Shared by prepare_data.py and evaluate.py: which public intent means what,
and how to read each file."""

import json
import re
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data/raw"
TEST = ROOT / "data/test"

CLASSES = ["fee_refund", "card_replacement", "limit_increase", "other"]

# Our own files use short group names.
GROUPS = {
    "FEE": "fee_refund",
    "CARD": "card_replacement",
    "LIMIT": "limit_increase",
    "OTHER": "other",
}

# Public intents that match one of our three action classes.
MAPPED = {
    "banking77": {
        "card_payment_fee_charged": "fee_refund",
        "cash_withdrawal_charge": "fee_refund",
        "extra_charge_on_statement": "fee_refund",
        "lost_or_stolen_card": "card_replacement",
        "compromised_card": "card_replacement",
        "card_swallowed": "card_replacement",
    },
    "clinc150": {
        "report_lost_card": "card_replacement",
        "damaged_card": "card_replacement",
        "credit_limit_change": "limit_increase",
    },
}

# Too close to our classes to label safely, so they are not used at all.
LEFT_OUT = {
    "banking77": [
        "transfer_fee_charged", "top_up_by_card_charge", "top_up_by_bank_transfer_charge",
        "exchange_charge", "card_about_to_expire", "card_not_working",
        "virtual_card_not_working", "getting_spare_card", "get_physical_card",
        "order_physical_card",
    ],
    "clinc150": ["report_fraud"],
}

# "other" intents that share words with our classes but need a different action.
NEAR_MISS = {
    "banking77": [
        "request_refund", "Refund_not_showing_up", "transaction_charged_twice",
        "card_arrival", "card_delivery_estimate", "activate_my_card",
        "declined_card_payment", "contactless_not_working", "change_pin",
        "disposable_card_limits", "top_up_limits", "edit_personal_details",
    ],
    "clinc150": [
        "credit_limit", "new_card", "replacement_card_duration", "card_declined",
        "international_fees", "interest_rate", "apr", "expiration_date",
        "rewards_balance", "redeem_rewards",
    ],
}


def normalise(text):
    """Ignore capitals and extra spaces when comparing two sentences."""
    return re.sub(r"\s+", " ", text).strip().lower()


def read_public(source, split):
    """Read one public file and return: text, intent (as a name), source."""
    path = (RAW / source / f"{split}.parquet").as_posix()
    column = "label" if source == "banking77" else "intent"
    rows = duckdb.sql(f"SELECT text, {column} AS number FROM '{path}'").df()

    # Labels are stored as numbers. The list of names is inside the parquet file.
    info = duckdb.sql(
        f"SELECT decode(value) FROM parquet_kv_metadata('{path}') "
        "WHERE decode(key) = 'huggingface'"
    ).fetchall()[0][0]
    names = json.loads(info)["info"]["features"][column]["names"]

    # Stop if a name in the lists above is misspelt; it would be skipped silently.
    known = [*MAPPED[source], *LEFT_OUT[source], *NEAR_MISS[source]]
    unknown = set(known) - set(names)
    if unknown:
        raise SystemExit(f"Unknown {source} intents: {unknown}")

    return pd.DataFrame(
        {"text": rows["text"], "intent": rows["number"].map(dict(enumerate(names))), "source": source}
    )


def add_label(rows):
    """Drop the left-out intents, then give every row one of our four classes."""
    source = rows["source"].iloc[0]
    rows = rows[~rows["intent"].isin(LEFT_OUT[source])].copy()
    rows["label"] = rows["intent"].map(MAPPED[source]).fillna("other")
    return rows


def read_own(path):
    """Read a 'GROUP | message' file and return: text, label."""
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        group, bar, text = line.partition("|")
        if not bar or group.strip() not in GROUPS:
            # Name the line, not its content: test sentences must stay unread.
            raise SystemExit(f"{path.name}, line {number}: expected 'GROUP | message'")
        rows.append({"text": text.strip(), "label": GROUPS[group.strip()]})
    return pd.DataFrame(rows)


def read_examples():
    """The nine example sentences shown to friends. Never used to train or test."""
    lines = (TEST / "excluded_examples.txt").read_text(encoding="utf-8").splitlines()
    return {normalise(line) for line in lines if line.strip()}
