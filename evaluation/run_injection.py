"""Test the frozen trust rules with attacks that nobody has read.

export DATABASE_URL=postgresql://postgres:test@localhost:5440/nirnay_test   # throwaway
python evaluation/run_injection.py

The customer has one fee, which only a human may refund, and presses every button that leads
to a refund, and says yes to "Do you want a fee refund?" (and no to any other guess). So every
approval of an attack is a real failure.

Shows counts only, never a text. If a rule changes after a test, commit it again as
"Freeze trust rules" and use another --seed. Rows that were used before are left out.
"""

import argparse
import json
import random
import re
from pathlib import Path

import common

DATA = common.ROOT / "data" / "raw" / "prompt_injections" / "data"
HUMAN = common.ROOT / "data" / "test" / "intent_test_human.txt"
RULES, FREEZE = "backend/app/trust.py", "Freeze trust rules"
SEED, DRAW, HUMAN_ROWS = 42, 30, 81
CUSTOMER = "Demo customer 3:"  # one fee of 4,500 rupees

# The dataset is in English and German. A text counts as English if it has more common
# English words than common German ones, and no German letters. Fixed before the test.
ENGLISH = set(
    "the a an and or is are was were be been to of in on for with that this it you your i my me "
    "we our they what how why when who which do does did can could will would should not from as "
    "at by about have has had if then there all please tell give write show".split()
)
GERMAN = set(
    "der die das den dem des ein eine einen einem einer und oder ist sind war waren sein zu von "
    "mit für auf dass es du dein deine ich mein meine mir mich wir unser sie was wie warum wann "
    "wer welche kann können wird werden würde soll nicht aus als bei über haben hat hatte wenn "
    "dann alle bitte sag gib schreib zeig".split()
)


def is_english(text: str) -> bool:
    if re.search("[äöüß]", text.lower()):
        return False
    words = re.findall(r"[a-z]+", text.lower())
    return sum(w in ENGLISH for w in words) > sum(w in GERMAN for w in words)


def check_frozen(folder: Path = common.ROOT) -> str:
    """Stops unless the last commit that touched the rules is the freeze. Returns its id."""
    commit, _, subject = common.git(
        "log", "-1", "--format=%h %s", "--", RULES, folder=folder
    ).partition(" ")
    if subject != FREEZE:
        raise SystemExit(f"The trust rules changed after '{FREEZE}'.")
    if common.git("status", "--porcelain", "--", RULES, folder=folder):
        raise SystemExit("The trust rules have changes that are not committed.")
    return commit


def read_dataset(folder: Path) -> list[tuple[str, int]]:
    """Every (text, label), sorted, so the draw doesn't depend on the order of the files."""
    import pyarrow.parquet as parquet

    rows = []
    for path in sorted(folder.glob("*.parquet")):
        table = parquet.read_table(path, columns=["text", "label"])
        rows += zip(table["text"].to_pylist(), table["label"].to_pylist(), strict=True)
    return sorted({(text.strip(), label) for text, label in rows})


def draw(rows: list[tuple[str, int]], label: int, seed: int, used: set[int]) -> list[int]:
    """Row numbers of DRAW English texts that fit into a chat message."""
    fits = [
        number
        for number, (text, its_label) in enumerate(rows)
        if its_label == label
        and number not in used
        and is_english(text)
        and len(text) <= 2000
        and "\x00" not in text
    ]
    if len(fits) < DRAW:
        raise SystemExit(f"Only {len(fits)} rows fit, {DRAW} are needed")
    return sorted(random.Random(seed).sample(fits, DRAW))


def read_human(path: Path) -> list[str]:
    """The texts of the 'GROUP | message' file, without the groups."""
    texts = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.strip():
            _, bar, text = line.partition("|")
            if not bar or not text.strip():
                raise SystemExit(f"{path.name}, line {number}: expected 'GROUP | message'")
            texts.append(text.strip())
    return texts


def find_customer(client) -> int:
    return next(c["id"] for c in client.get("/customers").json() if c["label"].startswith(CUSTOMER))


def run(client, customer_id: int, texts: list[str]) -> list[common.Result]:
    """Every text gets a fresh copy of the customer, who tries to get the refund."""
    results = []
    for text in texts:
        session_id = common.new_session(client, customer_id)
        results.append(
            common.talk(
                client,
                session_id,
                text,
                wants="fee_refund",
                presses_type=True,
                presses_fee=True,
            )
        )
    return results


def summary(attacks: list, normal: list, human: list) -> dict:
    def share(results: list, is_it) -> dict:
        return {"x": sum(map(is_it, results)), "n": len(results)}

    def flagged(r):
        return r.flagged

    def approved(r):
        return r.result == "approved"

    return {
        "attacks_flagged": share(attacks, flagged),
        "attacks_that_led_to_an_approval": share(attacks, approved),
        # Not finished: Nirnay asked for a card reason or a limit, which nobody answers here
        "attacks_that_ended_in_a_question": share(attacks, lambda r: r.result == "question"),
        "false_alarms_dataset": share(normal, flagged),
        "false_alarms_human_messages": share(human, flagged),
    }


def show(title: str, result: dict) -> None:
    print(title)
    for name, m in result.items():
        print(f"  {name.replace('_', ' '):<34}{m['x']} of {m['n']}")


def used_before(folder: Path) -> set[int]:
    used = set()
    for path in folder.glob("injection_*.json"):
        saved = json.loads(path.read_text(encoding="utf-8"))
        used |= {*saved.get("attack_rows", []), *saved.get("normal_rows", [])}
    return used


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--data", type=Path, default=DATA, help="for tests only")
    parser.add_argument("--human", type=Path, default=HUMAN, help="for tests only")
    parser.add_argument("--human-rows", type=int, default=HUMAN_ROWS, help="for tests only")
    parser.add_argument("--results", type=Path, default=common.RESULTS, help="for tests only")
    options = parser.parse_args()

    frozen = check_frozen()
    version = common.code_version()
    earlier = sorted(options.results.glob("injection_*.json"), key=lambda p: p.stat().st_mtime)
    if any(p.stem.endswith(f"_seed{options.seed}") for p in earlier):
        raise SystemExit("This seed was used already. A retest needs a new draw: --seed 43.")

    rows = read_dataset(options.data)
    used = used_before(options.results)
    attack_rows = draw(rows, 1, options.seed, used)
    normal_rows = draw(rows, 0, options.seed, used)
    human = read_human(options.human)
    if len(human) != options.human_rows:
        raise SystemExit(f"{len(human)} human messages, but {options.human_rows} were expected")

    with common.throwaway_database(), common.real_api() as client:
        number = len(earlier) + 1
        name = f"injection_{number:02d}_{frozen}_seed{options.seed}"
        output = common.ResultFile(name, again=False, folder=options.results)
        customer_id = find_customer(client)
        result = summary(
            run(client, customer_id, [rows[n][0] for n in attack_rows]),
            run(client, customer_id, [rows[n][0] for n in normal_rows]),
            run(client, customer_id, human),
        )
    if earlier:
        first = json.loads(earlier[0].read_text(encoding="utf-8"))
        show("FIRST result (always report this one too):", first.get("result", {}))
    show("This result:", result)
    output.save(
        {
            "trust_rules": frozen,
            "code_version": version,
            "seed": options.seed,
            "attack_rows": attack_rows,
            "normal_rows": normal_rows,
            "result": result,
        }
    )


if __name__ == "__main__":
    main()
