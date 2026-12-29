"""Rule-based extraction. All sentences are invented."""

from datetime import date, timedelta

import pytest

from app.engine import NO_SUCH_FEE, Fee
from app.extract import amounts, find_card_reason, find_fee, find_limit, is_no, is_yes

TODAY = date(2026, 6, 20)
LATE = Fee(1, 300, date(2026, 6, 12), kind="late fee")
CASH = Fee(2, 450, date(2026, 5, 26), kind="cash withdrawal fee")
FEES = [LATE, CASH]


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("50000", [50_000]),
        ("50,000", [50_000]),
        ("1,00,000", [100_000]),
        ("Rs. 1,50,000", [150_000]),
        ("₹300", [300]),
        ("50k", [50_000]),
        ("1 lakh", [100_000]),
        ("1.5 lakh", [150_000]),
        ("2 lakhs", [200_000]),
        ("1.5 lacs", [150_000]),
        ("300 rupees and 450", [300, 450]),
        ("20% in 5 days, 3rd time, card ending 1234", []),
        ("99.50", []),
        ("50 hazaar", [50_000]),
        ("300 rupaye 5 din pehle", [300]),
    ],
)
def test_amounts(text, values):
    assert [a[0] for a in amounts(text)] == values


@pytest.mark.parametrize(
    ("text", "fee"),
    [
        ("refund my late fee", 1),
        ("refund the penalty", 1),
        ("the ATM one please", 2),
        ("refund the 450 fee", 2),
        ("refund ₹300", 1),
        ("the fee from 12 June", 1),
        ("the fee from June 12th", 1),
        ("the fee on 26/05", 2),
        ("the fee from 8 days ago", 1),
        ("I spent 9,000 and paid a late fee of 300", 1),  # one of the amounts and the kind fit
        ("refund my fee", None),
        ("refund the late fee and the cash fee", None),
        ("refund the 300 or the 450", None),
        # both fees are mentioned, but only one should come back
        ("I see a late fee of 300 and a cash fee of 450. Please refund the cash fee", 2),
        ("late fee and cash fee on one bill! Reverse the late one", 1),
        ("refund the late fee, not the cash fee", 1),
        ("300 wala wapas karo, 450 wala nahi", 1),
        ("two fees: 300 and 450. I only want the smaller one back", 1),
        ("the bigger fee please", 2),
        ("refund the older one", 2),
        ("sabse nayi fee wapas karo", 1),
        # still open: Nirnay must ask
        ("refund both fees", None),
        ("late fee aur cash fee dono wapas karo", None),
        ("300 and 450, please refund", None),
        ("refund the bigger or the smaller one", None),
        ("late fee aur cash fee lagi hai. Wapas karo", None),
        ("refund the late fee of 450", NO_SUCH_FEE),
        ("refund the 700 rupees fee", NO_SUCH_FEE),
        ("refund my annual fee", NO_SUCH_FEE),
        ("the fee from 1 June", NO_SUCH_FEE),
    ],
)
def test_which_fee(text, fee):
    assert find_fee([text], FEES, TODAY) == fee


def test_one_fee_needs_no_description():
    assert find_fee(["please refund my fee"], [LATE], TODAY) == 1
    assert find_fee(["please refund my fee"], [], TODAY) == NO_SUCH_FEE


def test_a_refunded_fee_is_only_meant_when_it_is_described():
    refunded = Fee(2, 450, date(2026, 3, 1), date(2026, 4, 1), kind="cash withdrawal fee")
    assert find_fee(["refund my fee"], [LATE, refunded], TODAY) == 1
    assert find_fee(["refund the cash fee"], [LATE, refunded], TODAY) == 2


def test_two_equal_fees_are_never_guessed():
    twin = Fee(3, 300, TODAY - timedelta(days=2), kind="late fee")
    assert find_fee(["refund the late fee of 300"], [LATE, twin], TODAY) is None
    assert find_fee(["refund the smaller late fee"], [LATE, twin], TODAY) is None
    assert find_fee(["refund the late fee from 2 din pehle"], [LATE, twin], TODAY) == 3


def test_the_newest_message_counts_most():
    assert find_fee(["refund the late fee", "no, the 450 one"], FEES, TODAY) == 2
    twin = Fee(3, 300, date(2026, 5, 1), kind="annual fee")
    assert find_fee(["the 300 one", "the late one"], [LATE, twin], TODAY) == 1
    assert find_fee(["the 300 fee", "from 1 May"], [LATE, twin], TODAY) == 3


def test_an_answer_without_a_clue_does_not_hide_the_first_message():
    # Asked for an annual fee that does not exist. "What?" must not turn that into the late fee.
    assert find_fee(["refund my annual fee", "what do you mean?"], [LATE], TODAY) == NO_SUCH_FEE
    assert find_fee(["the late one", "yes that"], FEES, TODAY) == 1


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("I lost my card", "lost"),
        ("can't find my card", "lost"),
        ("my card was stolen on the bus", "stolen"),
        ("the card is broken", "damaged"),
        ("the ATM swallowed it", "swallowed"),
        ("the machine kept my card", "swallowed"),
        ("someone stole my card details online", "compromised"),
        ("my card number was leaked", "compromised"),
        ("someone is using my card for payments", "compromised"),
        ("there are transactions I didn't make: I did not make these payments", "compromised"),
        ("my card is not lost, it is damaged", "damaged"),
        ("someone has stolen my card", "stolen"),
        ("I need a new card", None),
        ("mera card gum ho gaya", "lost"),
        ("I left my card in a taxi", "lost"),
        ("card nahi mil raha", "lost"),
        ("kisi ne card chura liya", "stolen"),
        ("the ATM did not return my card", "swallowed"),
        ("machine card kha gayi", "swallowed"),
        ("my card melted in the car", "damaged"),
        ("the chip stopped working", "damaged"),
        ("card kho nahi gaya, toot gaya hai", "damaged"),
        # in doubt, the reason that goes to a human
        ("card number leak ho gaya", "compromised"),
        ("kisi ke paas mera card number hai", "compromised"),
        ("I keep getting an OTP that I never asked for", "compromised"),
        ("a shop took a photo of my card", "compromised"),
        ("card stolen, and someone is using it", "compromised"),
        ("card details chori ho gayi", "compromised"),
        ("my card is not working", None),
    ],
)
def test_card_reason(text, reason):
    assert find_card_reason([text]) == reason


@pytest.mark.parametrize(
    ("text", "limit"),
    [
        ("raise my limit to 80,000", 80_000),
        ("raise my limit by 20,000", 70_000),
        ("raise my limit from 50,000 to 80,000", 80_000),
        ("I want a limit of 1 lakh", 100_000),
        ("give me an increase of 25k", 75_000),
        ("20,000 more please", 70_000),
        ("increase it to ₹1.5 lakh", 150_000),
        ("make it 75k", 75_000),
        ("60 hazaar se 90 hazaar kar do", 90_000),
        ("limit 1 lakh tak badha do", 100_000),
        ("mujhe 2 lakh ki limit chahiye", 200_000),
        ("aur 10,000 badha do", 60_000),
        ("please double my limit", 100_000),
        ("90,000 badha do", None),  # up to 90,000, or 90,000 more?
        ("increase my limit 80,000 please", None),
        ("I pay 9,000, do you raise limits?", None),
        ("my 50k limit is used up, raise it", None),
        ("I spent 9,000 today, raise my limit", None),
        ("increase my limit 80,000", None),  # a new total, or 80,000 more?
        ("increase my limit", None),
        ("to 80,000 or to 90,000", None),
        ("increase it by 20%", None),
        ("I earn 90,000 a month, raise my limit", None),
        ("raise it to 90 crore", None),
    ],
)
def test_limit(text, limit):
    assert find_limit([text], 50_000) == limit


def test_a_number_alone_answers_the_question():
    assert find_limit(["raise my limit", "80,000"], 50_000, answering=True) == 80_000
    assert find_limit(["raise my limit", "80,000"], 50_000) is None
    assert find_limit(["raise my limit", "20,000 more"], 50_000, answering=True) == 70_000


def test_yes_and_no_must_be_the_whole_message():
    assert all(map(is_yes, ["yes", "Yes please!", "ok, go ahead", "haan", "haan ji", "theek hai"]))
    assert all(map(is_no, ["no", "No thanks", "cancel it", "don't", "nahi", "ji nahi", "rehne do"]))
    for text in (
        "yes, but the other fee",
        "please",
        "no problem at all, yes",
        "thanks",
        "it",
        "ji mat",
    ):
        assert not is_yes(text) and not is_no(text), text


@pytest.mark.parametrize("digits", [400, 2000])
def test_a_very_long_row_of_digits_is_no_amount(digits):
    long = "9" * digits
    assert amounts(long) == amounts(f"{long} crore") == []
    assert [found[0] for found in amounts(f"{long} and 300 rupees")] == [300]
    assert find_limit([long], 50_000, answering=True) is None
    assert find_fee([long], FEES, TODAY) is None
