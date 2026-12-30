"""Real answers of the language model for run_cases.py --reader on.

Groq's free plan allows only about 100 requests a day for each model. So every answer is saved in
evaluation/practice/ (not in git), and the same message is never sent twice for the same version
of the prompt. The first model is asked first, as in the live chat. When the limit of both is
reached, the run stops, and the next run goes on from there.
"""

import hashlib
import json
import statistics
import time
from pathlib import Path

PAUSE = 9.0  # seconds between two calls of one model: Groq allows 8,000 tokens a minute
LONGEST_WAIT = 90.0  # a longer "try again later" means that today's requests are used up
SECONDS = 8.0  # like the live chat


class Readings:
    def __init__(self, folder: Path, name: str = "readings"):
        from app import reader

        self.reader = reader
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"{name}_prompt{reader.PROMPT_VERSION}.json"
        saved = self.path.read_text(encoding="utf-8") if self.path.exists() else "{}"
        self.saved: dict[str, dict] = json.loads(saved)
        self.is_full = False  # the limit is reached: this run can't be finished today
        self.new = self.from_file = self.failed = 0
        self.used: dict[str, dict] = {}  # the saved answers that this run has used
        self.empty: set[str] = set()  # models without requests for today
        self.last: dict[str, float] = {}

    def install(self) -> None:
        """Instead of the calls of the live chat. Everything around them stays the same."""
        self.reader._ask = self.ask

    def ask(self, text: str, visitor: str):
        key = hashlib.sha256(text.encode()).hexdigest()
        entry = self.saved.get(key)
        if entry:
            self.from_file += key not in self.used
        elif self.is_full:
            return self.reader.LIMIT
        else:
            entry = self._call(text)
            if entry is None:
                return self.reader.LIMIT if self.is_full else self.reader.FAILED
            self.new += 1
            self.saved[key] = entry
            self.path.write_text(json.dumps(self.saved, indent=1), encoding="utf-8")
        self.used[key] = entry
        reading = self.reader.check(entry["content"], text, entry["model"])
        entry["checked"] = {
            "requests": len(reading.requests),
            "quotes": reading.dropped_quotes,
            "amounts": reading.dropped_amounts,
        }
        return self.reader.Answer("used", reading, entry["model"], entry["milliseconds"])

    def _call(self, text: str) -> dict | None:
        for model in self.reader.MODELS:
            tries = 0
            while model not in self.empty and tries < 3:
                time.sleep(max(0.0, self.last.get(model, 0.0) + PAUSE - time.monotonic()))
                self.last[model] = started = time.monotonic()
                try:
                    response = self.reader._post(model, text, SECONDS)
                    ms = round((time.monotonic() - started) * 1000)
                    if response.status_code == 429:
                        wait = self.reader._wait(response)
                        if wait > LONGEST_WAIT:
                            self.empty.add(model)
                        else:
                            time.sleep(wait)
                        continue
                    if response.status_code != 400:
                        response.raise_for_status()
                    content = self.reader.form_in(response)
                    if content is None:
                        response.raise_for_status()
                    self.reader.check(content, text, model)
                    return {"model": model, "content": content, "milliseconds": ms}
                except Exception as exc:  # only its type, never the message
                    tries += 1
                    self.failed += 1
                    status = getattr(getattr(exc, "response", None), "status_code", "")
                    print(f"Reader: {model}, {type(exc).__name__} {status}".strip(), flush=True)
        self.is_full = self.empty == set(self.reader.MODELS)
        return None

    def summary(self) -> dict:
        times = [entry["milliseconds"] for entry in self.used.values()]
        checked = [entry["checked"] for entry in self.used.values()]
        models = [entry["model"] for entry in self.used.values()]
        return {
            "prompt_version": self.reader.PROMPT_VERSION,
            "messages_read": len(self.used),
            "calls_now": self.new,
            "from_earlier_runs": self.from_file,
            "failed_calls_now": self.failed,
            "by_model": {model: models.count(model) for model in self.reader.MODELS},
            "median_ms": round(statistics.median(times)) if times else None,
            "slowest_ms": max(times, default=None),
            "dropped_quotes": sum(c["quotes"] for c in checked),
            "dropped_amounts": sum(c["amounts"] for c in checked),
        }
