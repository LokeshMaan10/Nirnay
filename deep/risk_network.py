"""A small neural network for the default risk, against risk version 2.

    python deep/risk_network.py choose    try 4 settings, choose on validation
    python deep/risk_network.py final     train the chosen setting with three seeds
    python deep/risk_network.py test      score the 45,000 test people, once

Same people, features, weights and preparation as version 2. Gender and age are never features.
The 45,000 were used once before, for version 2. Offline comparison: it does not go live.
"""

import copy
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import torch
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
from torch import nn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "risk"))

from common import FEATURES, OFFLINE, calibration_table, load_rows, middle_95, resample_scores  # noqa: E402
from models import Prepare  # noqa: E402
from rebalance import load_v2, weights  # noqa: E402
from train_v2 import fairness, gap, groups  # noqa: E402
from train_v2 import predict as predict_v2  # noqa: E402

RESULTS, SAVED = ROOT / "deep/results", ROOT / "data/processed/deep"
DEVICE = "cpu"
SETTINGS = [{"layers": layers, "dropout": d} for layers in [[64], [128, 64]] for d in [0.1, 0.3]]
SEEDS, BATCH, RATE, MAX_EPOCHS, PATIENCE, CLOSE = [42, 43, 44], 1024, 1e-3, 40, 5, 0.001


def network(columns, layers, dropout):
    parts = []
    for size in layers:
        parts += [nn.Linear(columns, size), nn.ReLU(), nn.Dropout(dropout)]
        columns = size
    return nn.Sequential(*parts, nn.Linear(columns, 1))


@torch.no_grad()
def score(net, x):
    net.eval()
    return torch.sigmoid(net(torch.as_tensor(x, device=DEVICE)).squeeze(1).double()).cpu().numpy()


def prepare(train):
    """Returns a function: rows -> scaled numbers. Everything is learned on training rows."""
    first = Prepare(FEATURES).fit(train)
    scale = StandardScaler().fit(first.transform(train))
    return lambda rows: scale.transform(first.transform(rows)).astype(np.float32)


def fit(x, y, w, setting, seed):
    """Stops when the loss on a tenth of the training people has not improved for 5 epochs."""
    torch.manual_seed(seed)
    learn, stop = train_test_split(np.arange(len(y)), test_size=0.1, stratify=y, random_state=seed)
    x, y, w = (torch.as_tensor(np.asarray(v, dtype=np.float32), device=DEVICE) for v in (x, y, w))
    learn, stop = (torch.as_tensor(v, device=DEVICE) for v in (learn, stop))
    net = network(x.shape[1], **setting).to(DEVICE)
    optimiser = torch.optim.AdamW(net.parameters(), lr=RATE, weight_decay=1e-4)

    def loss(rows):
        each = nn.functional.binary_cross_entropy_with_logits(net(x[rows]).squeeze(1), y[rows], reduction="none")
        return (each * w[rows]).sum() / w[rows].sum()

    best, best_epoch, kept = float("inf"), 0, None
    for epoch in range(1, MAX_EPOCHS + 1):
        net.train()
        for rows in learn[torch.randperm(len(learn), device=DEVICE)].split(BATCH):
            optimiser.zero_grad()
            loss(rows).backward()
            optimiser.step()
        net.eval()
        with torch.no_grad():
            now = loss(stop).item()
        if now < best:
            best, best_epoch, kept = now, epoch, copy.deepcopy(net.state_dict())
        elif epoch - best_epoch >= PATIENCE:
            break
    net.load_state_dict(kept)
    return net, best_epoch


def data():
    train, validation = load_v2("train_v2"), load_rows("validation")
    to_numbers = prepare(train)
    return to_numbers, to_numbers(train), train["TARGET"].to_numpy(), weights(train), validation


def choose():
    to_numbers, x, y, w, validation = data()
    v, true, tries = to_numbers(validation), validation["TARGET"], []
    for setting in SETTINGS:
        net, epochs = fit(x, y, w, setting, SEEDS[0])
        size = sum(p.numel() for p in net.parameters())
        tries.append({**setting, "epochs": epochs, "numbers_learned": size, "roc_auc": roc_auc_score(true, score(net, v))})
        print(tries[-1], flush=True)
    best = max(t["roc_auc"] for t in tries)
    chosen = min((t for t in tries if t["roc_auc"] >= best - CLOSE), key=lambda t: (t["numbers_learned"], -t["roc_auc"]))
    (RESULTS / "risk_choice.json").write_text(json.dumps({"tries": tries, "chosen": chosen}, indent=1) + "\n")
    print("chosen:", chosen)


def final():
    chosen = json.loads((RESULTS / "risk_choice.json").read_text())["chosen"]
    setting = {k: chosen[k] for k in ["layers", "dropout"]}
    to_numbers, x, y, w, validation = data()
    v, saved = to_numbers(validation), {"setting": setting, "columns": x.shape[1], "networks": {}, "high_from": {}}
    for seed in SEEDS:
        net, epochs = fit(x, y, w, setting, seed)
        p = score(net, v)
        saved["networks"][seed] = {k: t.cpu() for k, t in net.state_dict().items()}
        saved["high_from"][seed] = float(np.quantile(p, 0.80))  # High = the riskiest 20% of validation
        print(seed, "epochs", epochs, "validation ROC-AUC", round(roc_auc_score(validation["TARGET"], p), 4), flush=True)
    SAVED.mkdir(parents=True, exist_ok=True)
    torch.save(saved, SAVED / "risk_network.pt")


def test():
    dry = "--dry-run" in sys.argv
    file = RESULTS / "risk_test.json"
    if file.exists() and not dry:
        raise SystemExit("Already scored: see deep/results/risk_test.json")
    to_numbers = prepare(load_v2("train_v2"))
    rows = load_rows("validation") if dry else load_v2("test_v2")
    saved, true, x = torch.load(SAVED / "risk_network.pt"), rows["TARGET"].to_numpy(), to_numbers(rows)
    p, high_from = {}, {}
    for seed, state in saved["networks"].items():
        net = network(saved["columns"], **saved["setting"]).to(DEVICE)
        net.load_state_dict(state)
        p[f"network {seed}"], high_from[f"network {seed}"] = score(net, x), saved["high_from"][seed]
    old = joblib.load(OFFLINE / "v2.joblib")
    p.update(predict_v2({n: old["models"][n] for n in ["G2", "L2"]}, rows))
    high_from.update({n: old["high_from"][n] for n in ["G2", "L2"]})

    out, draws = {"people": len(rows), "scores": {}, "differences": {}}, {}
    for name, f in {"roc_auc": roc_auc_score, "pr_auc": average_precision_score, "brier": brier_score_loss}.items():
        draws[name] = resample_scores(true, p, f)
        out["scores"][name] = {m: [float(f(true, q)), *middle_95(draws[name][m]).tolist()] for m, q in p.items()}
        for other in ["G2", "L2"]:
            lead = out["scores"][name]["network 42"][0] - out["scores"][name][other][0]
            out["differences"][f"network 42 minus {other}, {name}"] = [
                lead, *middle_95(draws[name]["network 42"] - draws[name][other]).tolist()]
    members = groups(rows)
    out["groups"] = {}
    for m, q in p.items():
        table = fairness(members, true, q, high_from[m])
        out["groups"][m] = {"age_gap": float(gap(table, "age")), "gender_gap": float(gap(table, "gender")),
                            "largest_calibration_gap": float(calibration_table(true, q)["gap"].abs().max()),
                            "defaults_in_high_pct": float(100 * (q[true == 1] >= high_from[m]).mean())}
    print("DRY RUN on validation" if dry else "TEST PEOPLE", json.dumps(out, indent=1))
    if not dry:
        file.write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    {"choose": choose, "final": final, "test": test}[sys.argv[1]]()
