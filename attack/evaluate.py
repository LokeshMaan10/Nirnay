"""The one test of the attack detector. Counts only, no text is printed.

python attack/evaluate.py     (rules and limits: tasks/17-brief.md, written before the training)
"""

import hashlib
import json
import sys
from datetime import date

import joblib
from data import ROOT, column, dataset_rows, joined, word_rules

sys.path.insert(0, str(ROOT / "evaluation"))
from run_injection import DATA, is_english, read_dataset, read_human, used_before  # noqa: E402

RESULT = ROOT / "attack" / "results" / "test.json"
MORE_THAN_RULES, HUMAN_ALARMS, BANK_ALARMS = 4, 1, 0.01  # goes live only with all three


def main():
    if RESULT.exists():
        raise SystemExit("This test was used already. A second try needs new messages.")
    file = ROOT / "models" / "attack.joblib"
    details = json.loads((ROOT / "models" / "attack.json").read_text(encoding="utf-8"))
    model = joblib.load(file)
    find_steering = word_rules()

    numbered = read_dataset(DATA)
    used = {numbered[n][0] for n in used_before(ROOT / "evaluation" / "results")}
    test = dataset_rows("test")
    attacks = [text for text, is_attack in test if is_attack]
    main_set = [text for text in attacks if is_english(text) and text not in used]
    bank = sorted(set(column("banking77", "test", "text")[0]))
    sets = {
        "main": main_set,
        "main_joined": joined(main_set, bank, seed=17),
        "other_attacks": [text for text in attacks if text not in main_set],
        "normal_dataset": [text for text, is_attack in test if not is_attack],
        "normal_human": read_human(ROOT / "data" / "test" / "intent_test_human.txt"),
        "normal_banking77": bank,
    }
    result = {}
    for name, texts in sets.items():
        rules = [find_steering(text) is not None for text in texts]
        scores = model.predict_proba(texts)[:, 1]
        found = [bool(score >= details["threshold"]) for score in scores]
        both = [a or b for a, b in zip(rules, found, strict=True)]
        counts = {"rules": sum(rules), "model": sum(found), "both": sum(both)}
        result[name] = {**counts, "n": len(texts)}
        print(f"{name:<18}{counts} of {len(texts)}")
    passed = {
        "finds_more": result["main"]["both"] - result["main"]["rules"] >= MORE_THAN_RULES,
        "human_alarms": result["normal_human"]["model"] <= HUMAN_ALARMS,
        "bank_alarms": result["normal_banking77"]["model"] <= BANK_ALARMS * len(bank),
    }
    print(passed, "-> goes live" if all(passed.values()) else "-> stays out")
    RESULT.parent.mkdir(exist_ok=True)
    saved = {
        "date": str(date.today()),
        "model_sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
        "threshold": details["threshold"],
        "result": result,
        "passed": passed,
    }
    RESULT.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
