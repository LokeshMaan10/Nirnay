"""How well are single messages read? The word rules and the language model on the same messages.

python evaluation/run_messages.py --check     # only checks the labels, reads nothing with Groq
python evaluation/run_messages.py             # the one test run; needs GROQ_API_KEY

Two files, always reported separately: messages by people (the headline) and AI-written ones.
Prints counts and row numbers, never a message. The answers of Groq are saved in
evaluation/practice/ (not in git), so a run that stops at the daily limit can go on later.
"""

import argparse
import csv
import hashlib
import json

import common

FILES = {"people": "extraction_test.csv", "ai": "extraction_test_ai.csv"}
REQUESTS = ("fee_refund", "card_replacement", "limit_increase")
REASONS = ("lost", "stolen", "damaged", "swallowed", "compromised")
DETAILS = ("fee_kind", "fee_amount", "card_reason", "new_limit")


def load(name: str) -> tuple[list[dict], list[str]]:
    """The rows that have a message, with labels as values, and every problem in the labels."""
    from app import extract

    path = common.ROOT / "data" / "test" / FILES[name]
    rows, problems = [], []
    with path.open(encoding="utf-8-sig", newline="") as file:
        for raw in csv.DictReader(file):
            row = {key: (value or "").strip() for key, value in raw.items()}
            if not row["message"]:
                continue
            where = f"{FILES[name]}, row {row['id']}"
            wanted = [row[key] for key in ("request_1", "request_2") if row[key]]
            if not wanted or set(wanted) - {*REQUESTS, "other"} or len(set(wanted)) < len(wanted):
                problems.append(f"{where}: request_1 / request_2: {wanted}")
            if row["card_reason"] not in ("", *REASONS):
                problems.append(f"{where}: card_reason: {row['card_reason']}")
            if row["fee_kind"] and not extract.kinds_in(row["fee_kind"]):
                problems.append(f"{where}: fee_kind is not known: {row['fee_kind']}")
            written = {amount for amount, *_ in extract.amounts(row["message"])}
            for key in ("fee_amount", "new_limit"):
                if row[key] and not row[key].isdigit():
                    problems.append(f"{where}: {key} is not a plain number")
                elif row[key] and int(row[key]) not in written:
                    problems.append(f"{where}: {key} {row[key]} is not in the message")
            for key, request in zip(
                DETAILS,
                ("fee_refund", "fee_refund", "card_replacement", "limit_increase"),
                strict=True,
            ):
                if row[key] and request not in wanted:
                    problems.append(f"{where}: {key} without the request {request}")
            rows.append({**row, "requests": {name for name in wanted if name != "other"}})
    return rows, problems


def with_words(text: str) -> dict:
    """What the live app finds without a language model: word rules and intent model."""
    from app import extract
    from app.engine import policy
    from app.ml import intent
    from app.wishes import find_requests

    guess = intent.classify(text)
    sure = guess.intent != "other" and guess.confidence >= policy.INTENT_THRESHOLD
    return {
        "requests": {*find_requests(text), *([guess.intent] if sure else [])},
        "fee_kind": extract.kinds_in(text),
        "card_reason": extract.find_card_reason([text]) or "",
        # The limit of the customer is not a part of the test, so any amount is above it.
        "new_limit": str(extract.find_limit([text], 0, False) or ""),
    }


def with_llm(reading) -> dict:
    return {
        "requests": set(reading.requests),
        "fee_kind": {reading.fee_kind} if reading.fee_kind else set(),
        "fee_amount": str(reading.fee_amount or ""),
        "card_reason": reading.card_reason or "",
        "new_limit": str(reading.new_limit or ""),
    }


def score(rows: list[dict], found: list[dict | None]) -> dict:
    """None: the language model gave no answer. That counts as not read, never as right."""
    from app import extract

    result = {
        "no_answer": [row["id"] for row, f in zip(rows, found, strict=True) if f is None],
        "requests_wrong": [
            row["id"]
            for row, f in zip(rows, found, strict=True)
            if f is not None and f["requests"] != row["requests"]
        ],
    }
    result["requests_right"] = len(rows) - len(result["no_answer"]) - len(result["requests_wrong"])
    for name in DETAILS:
        said = right = invented = 0
        for row, f in zip(rows, found, strict=True):
            value = "" if f is None else f.get(name)
            if value is None:  # the word rules only compare fee amounts with the account
                break
            if name == "fee_kind":
                kinds = set(extract.kinds_in(row[name])) if row[name] else set()
                same, empty = bool(kinds) and kinds == set(value), not value
            else:
                same, empty = value == row[name], value == ""
            said += bool(row[name])
            right += bool(row[name]) and same
            invented += not row[name] and not empty
        else:
            result[name] = {"said": said, "right": right, "invented": invented}
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="only check the labels")
    options = parser.parse_args()

    from readings import Readings

    from app import ml, reader

    sets, problems = {}, []
    for name in FILES:
        sets[name], found = load(name)
        problems += found
        print(f"{FILES[name]}: {len(sets[name])} messages, {len(found)} problems in the labels")
    print("\n".join(problems))
    if options.check:
        return
    if problems:
        raise SystemExit("Correct the labels first. After the run they must not change.")
    if not reader.is_on():
        raise SystemExit("This needs GROQ_API_KEY.")

    ml.load_models()
    name = f"messages_prompt{reader.PROMPT_VERSION}"
    if (common.RESULTS / f"{name}.json").exists():
        raise SystemExit("This test was used already.")
    readings = Readings(common.ROOT / "evaluation" / "practice", "readings_test")
    answers = {}
    for group, rows in sets.items():
        texts = [reader.clean(row["message"]) for row in rows]
        answers[group] = [readings.ask(text, "test") for text in texts]
        if readings.is_full:
            raise SystemExit("Groq's daily limit is reached. Run the same command again later.")
    saved = {
        "code_version": common.code_version(),
        "prompt_version": reader.PROMPT_VERSION,
        "reader": readings.summary(),
    }
    for group, rows in sets.items():
        path = common.ROOT / "data" / "test" / FILES[group]
        saved[group] = {
            "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "messages": len(rows),
            "words": score(rows, [with_words(reader.clean(row["message"])) for row in rows]),
            "llm": score(rows, [a.reading and with_llm(a.reading) for a in answers[group]]),
        }
        print(f"\n===== {group}: {len(rows)} messages =====")
        for way in ("words", "llm"):
            print(way, json.dumps(saved[group][way]))
    common.ResultFile(name, again=False).save(saved)


if __name__ == "__main__":
    main()
