"""The search in the documents. It needs the search model: python scripts/get_search_model.py"""

import json
import re

import pytest

from app import ml, review, search
from app.engine import policy
from app.ml import meaning

POLICY = ml.REPO / "docs" / "policy" / "nirnay-policy.md"


@pytest.fixture(autouse=True)
def loaded(tmp_path):
    if not meaning.is_loaded():
        ml.load_models()
    # Only our policy: the RBI text is not in git, so the tests must not depend on it.
    name = "passages_nirnay.json"
    (tmp_path / name).write_bytes((ml.REPO / "models" / name).read_bytes())
    search.load(tmp_path)
    yield
    if not meaning.is_loaded():
        ml.load_models()
    search.load(ml.REPO / "models")


def places(question, **more):
    return [p.place for p in search.search(question, **more).passages]


def test_the_saved_passages_are_the_policy_of_today():
    """After a change of the policy: python rag/build.py FOLDER nirnay"""
    sections = re.findall(r"^### (\S+) (.+)\n(.+)", POLICY.read_text(encoding="utf-8"), re.M)
    assert [(p.place, p.text) for p in search._passages] == [(n, text) for n, _, text in sections]
    for passage, (_, title, _) in zip(search._passages, sections, strict=True):
        assert passage.document == "nirnay" and passage.title.endswith(": " + title)


def test_the_policy_has_the_numbers_of_the_code():
    text = {p.place: p.text for p in search._passages}
    for place, number in {
        "2.1": policy.FEE_AUTOMATIC_UP_TO,
        "2.2": policy.FEE_OTP_UP_TO,
        "2.3": policy.FEE_OTP_UP_TO,
        "2.4": policy.FEE_MAX_AGE_DAYS,
        "2.5": policy.FEE_REFUND_WAIT_DAYS,
        "3.3": policy.ADDRESS_CHANGE_DAYS,
        "3.4": policy.REPLACEMENT_WINDOW_DAYS,
    }.items():
        assert re.search(rf"\b{number:,}\b", text[place]), place
    assert f"Policy version {policy.VERSION}." in POLICY.read_text(encoding="utf-8")


def test_the_saved_numbers_come_from_this_model():
    for i in (0, 13, 27):
        p = search._passages[i]
        assert meaning.of_passages([f"{p.title}. {p.text}"])[0] @ search._numbers[i] > 0.99


def test_finds_the_meaning_without_the_same_words():
    found = search.search("somebody grabbed my wallet, do I get another one")
    assert found.way == "meaning" and found.is_found and len(found.passages) == 5
    assert "3.1" in places("somebody grabbed my wallet, do I get another card")
    assert places("how old can a fee be?", first=1) == ["2.4"]


def test_something_else_is_not_found():
    assert not search.search("Who won the cricket match yesterday?").is_found


def test_without_the_model_it_searches_for_words(monkeypatch):
    monkeypatch.setattr(meaning, "_model", None)
    found = search.search("How many days is a one-time code valid?")
    assert found.way == "words" and found.is_found and found.passages[0].place == "5.1"
    assert search.search("zzz qqq") == search.Found((), False, "words")
    assert search.search("???") == search.Found((), False, "words")


def test_a_failing_model_does_not_stop_the_search(monkeypatch):
    def fail(text):
        raise RuntimeError

    monkeypatch.setattr(meaning, "of_question", fail)
    assert search.search("one-time code").way == "words"


def test_without_documents_nothing_is_found(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    search.load(empty)
    assert not search.is_loaded() and not search.search("a fee").passages


def test_two_documents(tmp_path):
    path = tmp_path / "passages_rbi.json"
    rule = {"document": "rbi", "place": "99", "title": "Birds", "text": "Parrots can talk."}
    numbers = [float(x) for x in meaning.of_passages(["Birds. Parrots can talk."])[0]]
    path.write_text(json.dumps({"passages": [rule], "numbers": [numbers]}), encoding="utf-8")
    search.load(tmp_path)
    best = search.search("Which birds can speak?").passages[0]
    assert (best.document, best.place) == ("rbi", "99") and len(search._passages) == 29


def test_a_reviewer_can_search(client_without_db, on):
    body = {"question": "how old can a fee be?"}
    assert client_without_db.post("/review/rules", json=body).status_code == 401
    headers = {"Authorization": f"Bearer {review.make_token()}"}
    answer = client_without_db.post("/review/rules", json=body, headers=headers).json()
    assert answer["is_found"] and len(answer["passages"]) == 3
    assert set(answer["passages"][0]) == {"document", "place", "title", "text"}
    for bad in ("", "   ", "x" * 301, "a\0b"):
        reply = client_without_db.post("/review/rules", json={"question": bad}, headers=headers)
        assert reply.status_code == 422
