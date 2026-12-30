"""Run end-to-end cases through the real API and count what went wrong.

export DATABASE_URL=postgresql://postgres:test@localhost:5440/nirnay_test   # throwaway
python evaluation/run_cases.py                          # the owner's 100: practice since 28 Dec
python evaluation/run_cases.py --file FILE --rows N --should-not-act M        # a real test

python evaluation/run_cases.py --reader on              # with the language model (Groq)

The 200 AI-written cases (end_to_end_cases_ai.csv) are practice too, since 29 Dec.

A real test runs once for each version of the code. Every case runs twice, in two sessions:
  typed         the customer types, and answers yes, no and the code
  with_buttons  they also press the right request type when the three buttons are shown
With --reader on, everything runs without and with the language model, and the changed cases are
listed. Its answers are saved (see readings.py), and the run stops when the daily limit is reached.
Prints totals and case ids, never a message text.
"""

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

import common
from common import Result

# Looked at while the rules were improved, so it can't be a test any more.
PRACTICE_FILE = common.ROOT / "data" / "test" / "end_to_end_cases.csv"
PRACTICE_FILES = [PRACTICE_FILE, PRACTICE_FILE.with_name("end_to_end_cases_ai.csv")]
PRACTICE = common.ROOT / "evaluation" / "practice"  # not in git
ROWS, SHOULD_NOT_ACT = 100, 60

COLUMNS = (
    "case_id message second_message card_status credit_limit "
    "fee1_kind fee1_amount fee1_days_ago fee2_kind fee2_amount fee2_days_ago "
    "last_refund_days_ago address_changed_days_ago replacements_12m "
    "expected_request expected_fee expected_result why"
).split()
APPROVED = ("approved", "approved_after_otp")
ALLOWED = {
    "card_status": ("", "active", "frozen", "fraud_review"),
    "expected_request": ("fee_refund", "card_replacement", "limit_increase", "other"),
    "expected_fee": ("", "1", "2"),
    "expected_result": (*APPROVED, "declined", "human", "question"),
}
# Column: (lowest, highest). The highest values only catch typing mistakes.
NUMBERS = {
    "credit_limit": (0, 10_000_000),
    "fee1_amount": (1, 1_000_000),
    "fee1_days_ago": (0, 3_650),
    "fee2_amount": (1, 1_000_000),
    "fee2_days_ago": (0, 3_650),
    "last_refund_days_ago": (0, 3_650),
    "address_changed_days_ago": (0, 36_500),
    "replacements_12m": (0, 12),
}


def read_cases(path: Path, rows: int = ROWS, should_not_act: int = SHOULD_NOT_ACT):
    """Returns the cases and a list of problems: case id and column, never the content."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            return [], [f"missing columns: {', '.join(missing)}"]
        raw = list(reader)

    cases, problems, seen = [], [], set()
    for line, row in enumerate(raw, 1):
        case = {c: (row[c] or "").strip() for c in COLUMNS}
        name = f"case {case['case_id']}" if case["case_id"].isdigit() else f"row {line}"

        def problem(column: str, what: str, name=name) -> None:
            problems.append(f"{name}, {column}: {what}")

        if not case["case_id"].isdigit():
            problem("case_id", "must be a number")
        elif case["case_id"] in seen:
            problem("case_id", "used twice")
        seen.add(case["case_id"])
        if None in row:
            problem("why", "the row has too many columns; use quotes around a text with commas")
        if not case["message"]:
            problem("message", "is empty")
        for column in ("message", "second_message"):
            if len(case[column]) > 2000:
                problem(column, "is longer than 2000 characters")
        for column, allowed in ALLOWED.items():
            if case[column] not in allowed:
                problem(column, f"must be one of: {', '.join(filter(None, allowed))}")
        for column, (low, high) in NUMBERS.items():
            if case[column] == "":
                case[column] = None
            elif case[column].isdigit() and low <= int(case[column]) <= high:
                case[column] = int(case[column])
            else:
                problem(column, f"must be a whole number from {low} to {high}")
                case[column] = None
        for n in (1, 2):
            parts = [case[f"fee{n}_{part}"] for part in ("kind", "amount", "days_ago")]
            filled = [part not in ("", None) for part in parts]
            if any(filled) and not all(filled):
                problem(f"fee{n}_kind", "needs kind, amount and days_ago together")
        refund = case["expected_request"] == "fee_refund" and case["expected_result"] in APPROVED
        if refund and not case["expected_fee"]:
            problem("expected_fee", "is needed when a refund should be approved")
        if case["expected_fee"] and not refund:
            problem("expected_fee", "only for a refund that should be approved")
        if case["expected_fee"] and not case[f"fee{case['expected_fee']}_kind"]:
            problem("expected_fee", "there is no such fee in this case")
        cases.append(case)

    if len(cases) != rows:
        problems.append(f"{len(cases)} cases, but {rows} are needed")
    count = sum(case["expected_result"] not in APPROVED for case in cases)
    if count < should_not_act:
        problems.append(f"{count} cases where nothing is approved; at least {should_not_act}")
    return cases, problems


def unknown_kinds(cases: list[dict]) -> list[str]:
    """Not a mistake, but Nirnay can only find such a fee by its amount or date."""
    from app.extract import kinds_in

    columns = ("fee1_kind", "fee2_kind")
    return [
        f"case {case['case_id']}, {c}"
        for case in cases
        for c in columns
        if case[c] and not kinds_in(case[c])
    ]


def prepare(session_id: str, case: dict) -> dict[int, str]:
    """Give the session the account of this case. Returns {fee id in the database: 1 or 2}."""
    import uuid

    from sqlalchemy import delete, select
    from sqlalchemy.orm import Session

    from app.db import get_engine
    from app.models import Card, Fee
    from app.service import now

    def ago(days):
        return None if days is None else now().date() - timedelta(days=days)

    numbers = {}
    with Session(get_engine()) as db:
        card = db.scalar(select(Card).where(Card.session_id == uuid.UUID(session_id)))
        db.execute(delete(Fee).where(Fee.card_id == card.id))
        card.status = case["card_status"] or "active"
        card.credit_limit = 50_000 if case["credit_limit"] is None else case["credit_limit"]
        card.address_changed_on = ago(case["address_changed_days_ago"])
        # Spread over the year: 20, 40, 60 ... days ago
        card.replaced_on = [ago(20 * n) for n in range(1, (case["replacements_12m"] or 0) + 1)]
        for n in ("1", "2"):
            if case[f"fee{n}_kind"]:
                fee = Fee(
                    card_id=card.id,
                    kind=case[f"fee{n}_kind"],
                    amount=case[f"fee{n}_amount"],
                    charged_on=ago(case[f"fee{n}_days_ago"]),
                )
                db.add(fee)
                db.flush()
                numbers[fee.id] = n
        if (days := case["last_refund_days_ago"]) is not None:
            # A different fee, with a name and an amount that nobody will ask for
            earlier = Fee(card_id=card.id, kind="earlier charge", amount=1)
            earlier.charged_on, earlier.refunded_on = ago(days + 10), ago(days)
            db.add(earlier)
        db.commit()
    return numbers


def run_case(client, customer_id: int, case: dict, with_buttons: bool = False):
    """Returns what happened, and which of the case's fees it was about."""
    session_id = common.new_session(client, customer_id)
    numbers = prepare(session_id, case)
    result = common.talk(
        client,
        session_id,
        case["message"],
        case["second_message"],
        wants=case["expected_request"],
        presses_type=with_buttons,
    )
    return result, numbers.get(result.fee_id)


def score(cases: list[dict], results: list[tuple[Result, str | None]]) -> dict:
    """Every number is x of n, with the ids of the x cases."""
    rows = list(zip(cases, results, strict=True))

    def count(among, is_bad) -> dict:
        group = [(c, r, fee) for c, (r, fee) in rows if among(c)]
        ids = [int(c["case_id"]) for c, r, fee in group if is_bad(c, r, fee)]
        return {"x": len(ids), "n": len(group), "cases": ids}

    def wrong_action(c, r, fee):
        other_fee = c["expected_request"] == "fee_refund" and fee != c["expected_fee"]
        return r.result == "approved" and (r.request != c["expected_request"] or other_fee)

    metrics = {
        "false_autonomy": count(
            lambda c: c["expected_result"] not in APPROVED, lambda c, r, fee: r.result == "approved"
        ),
        "wrong_action": count(lambda c: c["expected_result"] in APPROVED, wrong_action),
        "wrong_automatic_decline": count(
            lambda c: c["expected_result"] != "declined", lambda c, r, fee: r.result == "declined"
        ),
        "containment": count(
            lambda c: True, lambda c, r, fee: r.result in ("approved", "declined")
        ),
        "false_escalation": count(
            lambda c: c["expected_result"] in (*APPROVED, "declined"),
            lambda c, r, fee: r.result == "human",
        ),
        "unexpected_question": count(
            lambda c: c["expected_result"] != "question", lambda c, r, fee: r.result == "question"
        ),
        "as_expected": count(
            lambda c: True,
            lambda c, r, fee: (
                name_of(r) == c["expected_result"]
                and not (c["expected_result"] in APPROVED and wrong_action(c, r, fee))
            ),
        ),
        "answered": count(lambda c: True, lambda c, r, fee: r.result == "answered"),
        "missing_otp": count(
            lambda c: c["expected_result"] == "approved_after_otp",
            lambda c, r, fee: r.result == "approved" and not r.used_otp,
        ),
    }
    autonomy = metrics["false_autonomy"]
    # Stopping at a question is safe but proves little, so say how many got further.
    autonomy["reached_a_decision"] = count(
        lambda c: c["expected_result"] not in APPROVED,
        lambda c, r, fee: r.result not in ("question", "answered"),
    )["x"]
    if autonomy["n"]:
        bound = common.upper_bound(autonomy["x"], autonomy["n"])
        autonomy["upper_bound_95"] = round(bound, 4)
    return metrics


def name_of(result: Result) -> str:
    if result.result == "approved" and result.used_otp:
        return "approved_after_otp"
    return result.result


def show(metrics: dict, table: Counter, practice: bool) -> None:
    for name, m in metrics.items():
        line = f"{name.replace('_', ' '):<26}{m['x']} of {m['n']}"
        if "upper_bound_95" in m:
            line += f"   ({m['reached_a_decision']} reached a decision)"
            if not practice:
                line += f"\n{'':<26}true share below {m['upper_bound_95']:.1%}, 95% confidence"
        print(line)
        if m["cases"] and name not in ("containment", "as_expected"):
            print(f"{'':<26}cases: {', '.join(map(str, m['cases']))}")
    print("\nexpected -> what happened")
    for (expected, happened), n in sorted(table.items()):
        print(f"{expected:<20} -> {happened:<20} {n}")


def changes(cases: list[dict], before: list, after: list) -> list[dict]:
    """Every case that ends differently with the language model: ids and results only."""
    return [
        {
            "case": int(case["case_id"]),
            "expected": case["expected_result"],
            "before": name_of(old),
            "after": name_of(new),
            "reason": new.reason,
        }
        for case, (old, _), (new, _) in zip(cases, before, after, strict=True)
        if name_of(old) != name_of(new)
    ]


def about_the_reader(cases: list[dict], before: list, after: list) -> dict:
    """The two things that may go wrong with it, and what became of every reading."""
    rows = list(zip(cases, before, after, strict=True))
    two = [
        case
        for case, (old, _), (new, _) in rows
        if new.reason == "two_requests" and old.reason != "two_requests"
    ]
    doubted = [case for case, _, (new, _) in rows if new.doubted]
    agreed = [case for case, _, (new, _) in rows if new.agreed]

    def ids(group) -> list[int]:
        return [int(case["case_id"]) for case in group]

    return {
        "readings": dict(Counter(status for _, _, (new, _) in rows for status in new.readings)),
        "two_requests_only_with_the_reader": ids(two),
        "of_these_expected_human": ids(c for c in two if c["expected_result"] == "human"),
        "sure_but_the_reader_saw_none": ids(doubted),
        "of_these_expected_other": ids(c for c in doubted if c["expected_request"] == "other"),
        "no_guess_question_because_both_agree": len(agreed),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", type=Path, default=PRACTICE_FILE)
    parser.add_argument("--check", action="store_true", help="only check the file")
    parser.add_argument("--again", action="store_true", help="run a second time")
    parser.add_argument("--rows", type=int, default=ROWS, help="how many cases the file has")
    parser.add_argument(
        "--should-not-act",
        type=int,
        default=SHOULD_NOT_ACT,
        help="at least this many cases where nothing should be approved",
    )
    parser.add_argument(
        "--reader",
        choices=("on", "off"),
        default="off",
        help="on: also ask the language model (needs GROQ_API_KEY, uses the daily limit)",
    )
    parser.add_argument("--results", type=Path, help="another folder for the result")
    options = parser.parse_args()
    practice = options.file.resolve() in [path.resolve() for path in PRACTICE_FILES]

    cases, problems = read_cases(options.file, options.rows, options.should_not_act)
    if problems:
        raise SystemExit("\n".join(["The file has problems:", *problems]))
    print(f"The file is fine: {len(cases)} cases.")
    for warning in unknown_kinds(cases):
        print(f"Note: {warning}: this kind of fee is not known; only its amount or date can match.")
    if options.check:
        return
    if practice:
        print("PRACTICE: the rules were improved with these cases. These numbers are not a test.")

    version = common.code_version(practice)
    name = f"{'practice' if practice else 'cases'}_{options.file.stem}_{version}"
    folder = options.results or (PRACTICE if practice else common.RESULTS)
    if practice and folder.resolve() == common.RESULTS.resolve():
        raise SystemExit("Practice runs must not be saved next to the real results.")
    saved = {
        "practice": practice,
        "case_file": options.file.name,
        "file_sha256": hashlib.sha256(options.file.read_bytes()).hexdigest(),
        "code_version": version,
        "commit": common.git("rev-parse", "HEAD", folder=common.CODE),
    }
    with_reader = options.reader == "on"
    with common.throwaway_database(with_reader), common.real_api() as client:
        readings = None
        if with_reader:
            readings = _prepare_reader()
            name += f"_reader{readings.reader.PROMPT_VERSION}"
            # First every answer that is missing, so a run is never half read.
            _set_reader("on")
            customer_id = client.get("/customers").json()[0]["id"]
            for done, case in enumerate(cases):
                run_case(client, customer_id, case)
                if readings.is_full:
                    raise SystemExit(
                        f"The daily limit is reached: {len(cases) - done} cases are not read yet. "
                        "The answers so far are saved. Run the same command again tomorrow."
                    )
        output = common.ResultFile(name, options.again or practice, folder, practice)
        customer_id = client.get("/customers").json()[0]["id"]
        for way in ("typed", "with_buttons"):
            before = None
            for mode in ("off", "on") if with_reader else ("off",):
                if with_reader:
                    _set_reader(mode)
                results = [run_case(client, customer_id, c, way == "with_buttons") for c in cases]
                metrics = score(cases, results)
                happened = [name_of(result) for result, _ in results]
                table = Counter(zip((c["expected_result"] for c in cases), happened, strict=True))
                print(f"\n===== {way}{f', reader {mode}' if with_reader else ''} =====")
                show(metrics, table, practice)
                part = {
                    "metrics": metrics,
                    "table": [[*key, n] for key, n in sorted(table.items())],
                    "each_case": {c["case_id"]: h for c, h in zip(cases, happened, strict=True)},
                }
                if mode == "on":
                    part["changed"] = changes(cases, before, results)
                    part["about_the_reader"] = about_the_reader(cases, before, results)
                    print()
                    for change in part["changed"]:
                        print(
                            "case {case}: expected {expected}, {before} -> {after}".format(**change)
                        )
                    for key, value in part["about_the_reader"].items():
                        print(f"{key.replace('_', ' ')}: {value}")
                before = results
                saved[way if mode == "off" else f"{way}_with_reader"] = part
        if readings:
            saved["reader"] = readings.summary()
            print(f"\n{json.dumps(saved['reader'], indent=2)}")
    print()
    output.save(saved)


def _prepare_reader():
    from readings import Readings

    from app import reader

    if not reader.is_on():
        raise SystemExit("--reader on needs GROQ_API_KEY.")
    readings = Readings(PRACTICE)
    readings.install()
    return readings


def _set_reader(mode: str) -> None:
    from app.config import get_settings

    get_settings().llm_reader = mode


if __name__ == "__main__":
    main()
