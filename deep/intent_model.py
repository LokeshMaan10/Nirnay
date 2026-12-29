"""Train DistilBERT for the four intents and choose the setting on validation.

    python deep/intent_model.py choose    try 2 models x 2 learning rates, 5 epochs each
    python deep/intent_model.py final     train the chosen setting with three seeds

DistilBERT has already read a lot of text. We only adjust it to our messages (fine-tuning).
Offline comparison: the live model stays TF-IDF + logistic regression.
This script never reads anything in data/test/.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn
from transformers import AutoModelForSequenceClassification, AutoTokenizer

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "intent"))

from sources import CLASSES  # noqa: E402
from train import TARGET, class_f1, macro_f1, threshold_table  # noqa: E402

RESULTS = ROOT / "deep/results"
WEIGHTS = ROOT / "data/processed/deep"  # not in git
DEVICE = "cpu"  # our messages are short, so no graphics card is needed
ENGLISH, MULTILINGUAL = "distilbert/distilbert-base-uncased", "distilbert/distilbert-base-multilingual-cased"
RATES, EPOCHS, SEEDS = [2e-5, 5e-5], 5, [42, 43, 44]
BATCH, MAX_TOKENS = 16, 64
CLOSE = 0.005  # settings this close count as equal, so take the simpler one


def read_rows():
    data = pd.read_csv(ROOT / "data/processed/intent.csv")
    return [data[data["split"] == s].reset_index(drop=True) for s in ["train", "validation"]]


def tokens(tokenizer, texts, device):
    batch = tokenizer(list(texts), truncation=True, max_length=MAX_TOKENS, padding=True, return_tensors="pt")
    return {name: values.to(device) for name, values in batch.items()}


@torch.no_grad()
def probabilities(model, tokenizer, texts, batch=64):
    model.eval()
    texts = list(texts)
    parts = [model(**tokens(tokenizer, texts[i:i + batch], model.device)).logits.float().softmax(1).cpu()
             for i in range(0, len(texts), batch)]
    return torch.cat(parts).numpy()


def predict(p):
    return np.array(CLASSES)[p.argmax(1)]


def fit(name, rate, seed, train, validation, stop_after=EPOCHS):
    """Returns the model, its tokenizer and the validation macro-F1 after each epoch."""
    torch.manual_seed(seed)
    order = np.random.default_rng(seed)
    tokenizer = AutoTokenizer.from_pretrained(name)
    model = AutoModelForSequenceClassification.from_pretrained(name, num_labels=len(CLASSES)).to(DEVICE)
    target = train["label"].map(CLASSES.index).to_numpy()
    # Like class_weight="balanced" in version 1: mistakes on small classes cost more.
    weight = torch.tensor(len(target) / (len(CLASSES) * np.bincount(target)), dtype=torch.float32, device=DEVICE)
    loss_of = nn.CrossEntropyLoss(weight=weight)
    optimiser = torch.optim.AdamW(model.parameters(), lr=rate, weight_decay=0.01)
    # The learning rate rises over the first tenth of the steps, then falls to zero.
    steps = EPOCHS * int(np.ceil(len(train) / BATCH))
    schedule = torch.optim.lr_scheduler.LambdaLR(
        optimiser, lambda s: min((s + 1) / (0.1 * steps), max(0.0, (steps - s) / (0.9 * steps))))
    history = []
    for _ in range(stop_after):
        model.train()
        mixed = order.permutation(len(train))
        for start in range(0, len(train), BATCH):
            rows = mixed[start:start + BATCH]
            logits = model(**tokens(tokenizer, train["text"].iloc[rows], DEVICE)).logits
            loss = loss_of(logits, torch.tensor(target[rows], device=DEVICE))
            optimiser.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()
            schedule.step()
        history.append(macro_f1(validation["label"], predict(probabilities(model, tokenizer, validation["text"]))))
    return model, tokenizer, history


def choose():
    train, validation = read_rows()
    tries = []
    for name in [ENGLISH, MULTILINGUAL]:
        for rate in RATES:
            began = time.time()
            _, _, history = fit(name, rate, SEEDS[0], train, validation)
            print(f"{name}, rate {rate}: {[round(h, 4) for h in history]} ({time.time() - began:.0f} s)", flush=True)
            tries += [{"model": name, "rate": rate, "epochs": i + 1, "macro_f1": h} for i, h in enumerate(history)]
    best = max(t["macro_f1"] for t in tries)
    near = [t for t in tries if t["macro_f1"] >= best - CLOSE]
    chosen = min(near, key=lambda t: (t["model"] != ENGLISH, t["epochs"], t["rate"]))
    (RESULTS / "intent_choice.json").write_text(json.dumps({"tries": tries, "chosen": chosen}, indent=1) + "\n")
    print("chosen:", chosen)


def final():
    chosen = json.loads((RESULTS / "intent_choice.json").read_text())["chosen"]
    train, validation = read_rows()
    out = {"chosen": chosen, "seeds": {}}
    for seed in SEEDS:
        model, tokenizer, history = fit(chosen["model"], chosen["rate"], seed, train, validation, chosen["epochs"])
        p = probabilities(model, tokenizer, validation["text"])
        table = threshold_table(validation["label"], pd.Series(predict(p)), p.max(1))
        good = table[table["share_correct"] >= TARGET]
        out["seeds"][seed] = {
            "validation_macro_f1": history[-1], "class_f1": class_f1(validation["label"], predict(p)),
            "threshold": float(good["threshold"].min()) if len(good) else None,
        }
        print(seed, out["seeds"][seed], flush=True)
        model.save_pretrained(WEIGHTS / f"intent_seed{seed}")
        tokenizer.save_pretrained(WEIGHTS / f"intent_seed{seed}")
    (RESULTS / "intent_validation.json").write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    {"choose": choose, "final": final}[sys.argv[1]]()
