"""The models in the backend must give the same results as the offline code.

The expected values were calculated in the analysis environment. All messages and
customers here are invented.
"""

import shutil

import pytest

from app import ml
from app.config import get_settings
from app.ml import attack, intent, risk

MODELS_OF_THE_APP = ("intent", "risk", "attack", "search")
MODELS = ml.REPO / "models"


@pytest.fixture(autouse=True)
def models():
    """Load both models once; tests that break something must not affect the next test."""
    if not (intent.is_loaded() and risk.is_loaded() and attack.is_loaded()):
        ml.load_models()
    yield
    intent_ok, risk_ok = intent.is_loaded(), risk.is_loaded()
    if not (intent_ok and risk_ok and attack.is_loaded() and risk._model.version == 2):
        ml.load_models()


@pytest.mark.parametrize(
    ("text", "expected", "confidence"),
    [
        ("Please refund the fee on my statement", "fee_refund", 0.968588),
        ("My card was stolen, I need another one", "card_replacement", 0.991655),
        ("Can you raise my credit limit?", "limit_increase", 0.999060),
        ("What is the weather today?", "other", 0.959884),
    ],
)
def test_intent_matches_offline(text, expected, confidence):
    result = intent.classify(text)
    assert (result.available, result.intent, result.sure) == (True, expected, True)
    assert result.confidence == pytest.approx(confidence, abs=1e-6)


def test_low_confidence_action_is_not_sure(monkeypatch):
    monkeypatch.setattr(intent, "_threshold", 0.98)
    assert intent.classify("Please refund the fee on my statement").sure is False
    assert intent.classify("What is the weather today?").sure is True  # "other" is not an action


@pytest.mark.parametrize(("version", "full", "empty"), [(1, 0.1555, 0.0722), (2, 0.1348, 0.1024)])
def test_risk_matches_offline(version, full, empty):
    risk.load(MODELS, version)
    made_up = risk._scoring_code().MADE_UP
    result = risk.score(made_up)
    assert (result.version, result.probability, result.band) == (version, full, "High")
    assert "60% of earlier applications were refused" in result.raises
    assert risk.score({}).probability == empty


def test_risk_version_2_is_the_default():
    assert get_settings().risk_model_version == 2
    assert risk._model.version == 2


def test_risk_model_has_no_age_or_gender():
    assert not {"age", "is_male", "CODE_GENDER", "DAYS_BIRTH"} & set(risk._model.features)


def test_missing_files_do_not_stop_the_app(tmp_path):
    ml.load_models(tmp_path)  # an empty folder
    assert ml.model_status() == dict.fromkeys(MODELS_OF_THE_APP, "unavailable")
    assert intent.classify("hello") == intent.IntentResult(available=False)
    assert risk.score({}) == risk.RiskResult(available=False)


def test_broken_files_do_not_stop_the_app(tmp_path):
    for name in ("intent.json", "risk_v2.json"):
        shutil.copy(MODELS / name, tmp_path / name)
    (tmp_path / "intent.joblib").write_bytes(b"broken")
    (tmp_path / "risk_v2.txt").write_text("broken")
    ml.load_models(tmp_path)
    assert ml.model_status() == dict.fromkeys(MODELS_OF_THE_APP, "unavailable")


def test_one_broken_model_does_not_affect_the_other(tmp_path):
    for name in ("risk_v2.json", "risk_v2.txt"):
        shutil.copy(MODELS / name, tmp_path / name)
    ml.load_models(tmp_path)
    assert ml.model_status() == dict.fromkeys(MODELS_OF_THE_APP, "unavailable") | {"risk": "ok"}


def test_health_reports_a_missing_model(client, tmp_path):
    ml.load_models(tmp_path)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["models"] == dict.fromkeys(MODELS_OF_THE_APP, "unavailable")
