"""The three models. Each has a fit function and returns raw scores (log-odds).

Log-odds: 0 means 50% risk, negative means less, positive means more.
"""

import lightgbm as lgb
import numpy as np
from catboost import CatBoostClassifier, Pool
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

import linear

SEED = 42
PATIENCE = 100  # early stopping: give up after 100 trees without improvement


def split_columns(rows, features):
    """Number columns as floats, category columns as text. Gaps in text become 'none'."""
    names = [f for f in features if rows[f].dtype.kind == "f"]
    texts = [f for f in features if f not in names]
    categories = rows[texts].fillna(linear.NO_CATEGORY).astype(str).to_numpy(dtype=object)
    return names, texts, rows[names].to_numpy(), categories


# ---------- L: logistic regression ----------

class Prepare(BaseEstimator, TransformerMixin):
    """The pipeline step around linear.py. Everything is learned on training rows."""

    def __init__(self, features):
        self.features = features

    def fit(self, rows, y=None):
        names, texts, numbers, categories = split_columns(rows, self.features)
        self.rules_ = linear.learn(numbers, categories, names, texts)
        return self

    def transform(self, rows):
        _, _, numbers, categories = split_columns(rows, self.features)
        return linear.design(numbers, categories, self.rules_)[0]


def fit_l(rows, features, setting, weight=None):
    model = Pipeline([
        ("prepare", Prepare(features)),
        ("scale", StandardScaler()),
        # No class weights in any model: they would push every probability up. (The row weights
        # of version 2 are different: they leave the overall default rate as it is.)
        ("regression", LogisticRegression(C=setting["C"], max_iter=3000)),
    ])
    return model.fit(rows, rows["TARGET"], regression__sample_weight=weight)


def raw_l(model, rows, features):
    return model.decision_function(rows)


# ---------- G: LightGBM ----------

def matrix_g(rows, features, levels):
    """LightGBM wants categories as numbers. A gap or an unknown level stays missing."""
    names, texts, numbers, _ = split_columns(rows, features)
    codes = [rows[t].map({level: i for i, level in enumerate(levels[t])}).astype(float) for t in texts]
    return np.column_stack([numbers, *codes]), names + texts, texts


def fit_g(rows, features, setting, threads=4, check=None, weight=None):
    """With check rows, stop early on them. Without, train setting['trees'] trees.
    weight: how much each row counts (version 2 only)."""
    texts = [f for f in features if rows[f].dtype.kind != "f"]
    levels = {t: sorted(rows[t].dropna().unique()) for t in texts}
    matrix, names, texts = matrix_g(rows, features, levels)
    data = lgb.Dataset(matrix, rows["TARGET"], weight=weight, feature_name=names, categorical_feature=texts)
    params = {
        "objective": "binary", "metric": "binary_logloss", "seed": SEED, "verbose": -1,
        "deterministic": True, "force_row_wise": True, "num_threads": threads, "bagging_freq": 1,
        **{k: v for k, v in setting.items() if k != "trees"},
    }
    if check is None:
        model = lgb.train(params, data, num_boost_round=setting["trees"])
    else:
        watch = lgb.Dataset(matrix_g(check, features, levels)[0], check["TARGET"], reference=data)
        model = lgb.train(params, data, num_boost_round=5000, valid_sets=[watch],
                          callbacks=[lgb.early_stopping(PATIENCE, verbose=False)])
    return model, levels


def raw_g(model, rows, features):
    booster, levels = model
    return booster.predict(matrix_g(rows, features, levels)[0], raw_score=True)


# ---------- C: CatBoost ----------

def pool_c(rows, features, target=True):
    names = [f for f in features if rows[f].dtype.kind == "f"]
    texts = [f for f in features if f not in names]
    table = rows[names + texts].copy()
    table[texts] = table[texts].fillna(linear.NO_CATEGORY).astype(str)
    return Pool(table, rows["TARGET"] if target else None, cat_features=texts)


def fit_c(rows, features, setting, threads=4, check=None):
    params = {
        "loss_function": "Logloss", "random_seed": SEED, "thread_count": threads,
        "verbose": False, "allow_writing_files": False,
        # Our categories have at most 10 levels, so CatBoost can test each level directly.
        # It scored the same in a trial fold and was about 5 times faster.
        "one_hot_max_size": 10,
        **{k: v for k, v in setting.items() if k != "trees"},
    }
    if check is None:
        return CatBoostClassifier(iterations=setting["trees"], **params).fit(pool_c(rows, features))
    model = CatBoostClassifier(iterations=3000, early_stopping_rounds=PATIENCE, **params)
    return model.fit(pool_c(rows, features), eval_set=pool_c(check, features), use_best_model=True)


def raw_c(model, rows, features):
    return model.predict(pool_c(rows, features, target=False), prediction_type="RawFormulaVal")


FIT = {"L": fit_l, "G": fit_g, "C": fit_c}
RAW = {"L": raw_l, "G": raw_g, "C": raw_c}
