"""What each intent model costs on a CPU: python deep/intent_cost.py

Each model gets a new process. Two threads, one message at a time, like a small server.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MESSAGES = ["please refund the late fee of 300 on my card", "hello, what are your opening hours?"] * 50


def measure(kind):
    import psutil

    if kind == "version 1":
        import joblib

        path = ROOT / "models/intent.joblib"
        model = joblib.load(path)
        size, ask = path.stat().st_size, lambda text: model.predict_proba([text])
    else:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        torch.set_num_threads(2)
        path = ROOT / "data/processed/deep/intent_seed42"
        tokenizer = AutoTokenizer.from_pretrained(path)
        model = AutoModelForSequenceClassification.from_pretrained(path).eval()
        size = sum(f.stat().st_size for f in path.iterdir())

        def ask(text):
            with torch.no_grad():
                return model(**tokenizer(text, return_tensors="pt")).logits

    ask(MESSAGES[0])
    began = time.perf_counter()
    for text in MESSAGES:
        ask(text)
    each = 1000 * (time.perf_counter() - began) / len(MESSAGES)
    memory = psutil.Process().memory_info()
    print(json.dumps({"file_mb": round(size / 1e6, 1), "ms_per_message": round(each, 2),
                      "peak_mb": round(getattr(memory, "peak_wset", memory.rss) / 1e6)}))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        measure(sys.argv[1])
    else:
        out = {}
        for kind in ["version 1", "distilbert"]:
            done = subprocess.run([sys.executable, __file__, kind], capture_output=True, text=True, check=True)
            out[kind] = json.loads(done.stdout.strip().splitlines()[-1])
        print(json.dumps(out, indent=1))
        (ROOT / "deep/results/intent_cost.json").write_text(json.dumps(out, indent=1) + "\n")
