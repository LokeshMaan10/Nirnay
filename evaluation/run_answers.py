"""How good are the short answers that the language model writes from the documents?

python evaluation/run_answers.py NAME QUESTIONS.csv [MORE.csv]     # needs GROQ_API_KEY

Each question goes through the search of the live app. If something was found, every model gets
the same call as in the live chat, and the same check. Refused answers are kept with the reason,
because the live chat hides them. Everything is saved in evaluation/practice/ (not in git), so a
run that stops at the limit goes on later. Prints counts only. People judge the answers afterwards.
"""

import csv
import hashlib
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import common

PAUSE = 21.0  # seconds between two calls of one model: Groq allows 8,000 tokens a minute
LONGEST_WAIT = 90.0
TRIES = 3


def ask(model: str, question: str, passages) -> dict | None:
    """None: the limit of today is reached."""
    from app import answers, reader

    data = {
        "question": question,
        "passages": [
            {"id": answers.source_id(p), "title": p.title, "text": p.text} for p in passages
        ],
    }
    problem = ""
    for _ in range(TRIES):
        begun = time.monotonic()
        try:
            response = reader.send(model, answers.PROMPT, data, answers.Form, "answer", 8.0)
        except Exception as exc:
            problem = type(exc).__name__
            time.sleep(PAUSE)
            continue
        ms = round((time.monotonic() - begun) * 1000)
        if response.status_code == 429:
            wait = reader._wait(response)
            if wait > LONGEST_WAIT:
                return None
            time.sleep(wait + 1)
            continue
        if response.status_code != 200:
            code = response.json().get("error", {}).get("code", "")
            return {"status": "failed", "reason": f"{response.status_code} {code}", "ms": ms}
        content = response.json()["choices"][0]["message"]["content"]
        result = {"content": content, "ms": ms}
        try:
            sentences = answers.check(content, passages)
        except ValueError as exc:
            known = isinstance(exc, ValueError) and type(exc) is ValueError
            return {**result, "status": "refused", "reason": str(exc) if known else "not the form"}
        if not sentences:
            return {**result, "status": "says it is not there"}
        return {**result, "status": "answered", "text": answers._written(sentences, passages)[0]}
    return {"status": "failed", "reason": problem or "429", "ms": 0}


def main() -> None:
    from app import answers, reader, search
    from app.ml import meaning

    name, files = sys.argv[1], sys.argv[2:]
    meaning.load(common.CODE / "models")
    search.load(common.CODE / "models")
    if not reader.is_on() or not search.is_loaded():
        raise SystemExit("This needs GROQ_API_KEY and the passages.")
    if len({p.document for p in search._passages}) < 2:
        raise SystemExit("The RBI rules are missing: rag/build.py")
    folder = common.ROOT / "evaluation" / "practice"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"answers_{name}_prompt{answers.PROMPT_VERSION}.json"
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    rows = [r for f in files for r in csv.DictReader(Path(f).open(encoding="utf-8-sig"))]
    found = {}
    for row in rows:
        result = search.search(row["question"])
        assert result.way == "meaning"
        found[row["id"]] = result
        entry = {**row, "is_found": result.is_found, "passages": [vars(p) for p in result.passages]}
        # A changed question or passage makes the old answers useless.
        entry["key"] = hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()
        old = saved.get(row["id"], {})
        same = old.get("key") == entry["key"]
        saved[row["id"]] = {**entry, "answers": old.get("answers", {}) if same else {}}

    def save() -> None:
        path.write_text(json.dumps(saved, indent=1, ensure_ascii=False), encoding="utf-8")

    def run(model: str) -> None:
        for row in rows:
            entry = saved[row["id"]]
            if not entry["is_found"] or entry["answers"].get(model, {}).get("content"):
                continue
            begun = time.monotonic()
            result = ask(model, reader.clean(row["question"]), found[row["id"]].passages)
            if result is None:
                print(f"{model}: the limit of today is reached", flush=True)
                return
            entry["answers"][model] = result
            time.sleep(max(0.0, PAUSE - (time.monotonic() - begun)))

    save()
    with ThreadPoolExecutor() as pool:
        jobs = [pool.submit(run, model) for model in reader.MODELS]
        while not all(job.done() for job in jobs):
            time.sleep(5)
            save()
        for job in jobs:
            job.result()
    save()
    print(f"{len(rows)} questions, found something for {sum(f.is_found for f in found.values())}")
    for model in reader.MODELS:
        done = [e["answers"][model] for e in saved.values() if model in e["answers"]]
        print(model, dict(Counter(d["status"] for d in done)))
        print("  reasons", dict(Counter(d["reason"] for d in done if "reason" in d)))


if __name__ == "__main__":
    main()
