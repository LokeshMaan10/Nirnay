"""Which requests a text asks for, by words. All sentences are invented."""

import pytest

from app.extract import find_limit
from app.wishes import find_requests

FEE, CARD, LIMIT = "fee_refund", "card_replacement", "limit_increase"


@pytest.mark.parametrize(
    ("text", "found"),
    [
        # one request
        ("please refund the late fee", {FEE}),
        ("why was I charged an annual fee of 700?", {FEE}),
        ("late fee kyun laga, wapas karo", {FEE}),
        ("I want my money back for the foreign charges", {FEE}),
        ("a refund please", {FEE}),
        ("you still have not refunded my fee", {FEE}),
        ("I lost my card in the metro", {CARD}),
        ("mera card kho gaya hai", {CARD}),
        ("someone has my card details", {CARD}),
        ("the machine kept my card", {CARD}),
        ("please send me a new card", {CARD}),
        ("card gir ke toot gaya", {CARD}),
        ("the chip on my card stopped working", {CARD}),
        ("kisi ke paas mere card ki details hain", {CARD}),
        ("naya card chahiye", {CARD}),
        ("replace my card", {CARD}),
        ("can I get a higher limit?", {LIMIT}),
        ("increase my credit card limit to 90,000", {LIMIT}),
        ("meri limit badha do", {LIMIT}),
        ("raise the credit line please", {LIMIT}),
        ("I want a limit of 2 lakh", {LIMIT}),
        # none
        ("good morning", set()),
        ("what is the annual fee?", set()),
        ("when is my bill due?", set()),
        ("what is my credit limit?", set()),
        ("I forgot the PIN of my card", set()),
        ("please close my card", set()),
        ("how do I change my address?", set()),
        ("raise my daily ATM limit", set()),
        ("I want a refund for my flight order", set()),
        ("can I get a refund for something I bought?", set()),
        ("I want a platinum card", set()),
        ("I would like a new travel card", set()),
        # traps: one word of another request, but only one request
        ("refund the over-limit fee of 400", {FEE}),
        ("I went over my limit once, please reverse the fee", {FEE}),
        ("why did you raise the fee? My limit was not crossed", {FEE}),
        ("you charged my credit card a late fee", {FEE}),
        ("please refund the replacement card fee", {FEE}),
        ("I got a new card and was charged an annual fee", {FEE}),
        ("this card is a fraud, refund the late fee", {FEE}),
        ("increase my credit card limit", {LIMIT}),
        ("I lost my job, but please raise my credit card limit", {LIMIT}),
        ("my card is not lost, refund the late fee", {FEE}),
        ("card kho nahi gaya, bas late fee wapas karo", {FEE}),
        ("I don't want a higher limit, refund the late fee", {FEE}),
        ("limit nahi badhani, naya card bhejo", {CARD}),
        ("I don't need a new card, only refund the fee", {FEE}),
        ("my last refund was a year ago. I lost my card", {CARD}),
        # a wanted amount makes a limit request, also without "raise"
        ("set my limit at 90,000", {LIMIT}),
        ("could my credit limit be 1.5 lakh?", {LIMIT}),
        ("my limit should be Rs. 80,000", {LIMIT}),
        ("I would like an 80,000 limit", {LIMIT}),
        ("please change the credit line to 75k", {LIMIT}),
        ("my limit is 50,000, please make it 90,000", {LIMIT}),
        ("My limit is only 50,000. Make it 90,000 please.", {LIMIT}),
        ("card ki limit 80,000 kar do", {LIMIT}),
        ("can I have a 90,000 limit", {LIMIT}),
        ("can you set my limit at 90,000", {LIMIT}),
        ("mujhe 2 lakh ki limit chahiye", {LIMIT}),
        ("limit 80 hazaar honi chahiye", {LIMIT}),
        # an amount next to a limit, but no wish for a new limit
        ("my limit is 50,000", set()),
        ("what is my limit? is it 50,000?", set()),
        ("why was my limit set at 50,000?", set()),
        ("I went over my 50,000 limit", set()),
        ("I have a limit of 50,000", set()),
        ("meri limit 50,000 hai", set()),
        ("I have a card with a limit of 50,000", set()),
        ("my limit is 50,000 but I want to buy a phone for 90,000", set()),
        ("set my daily limit at 20,000", set()),
        ("ATM limit 20,000 kar do", set()),
        ("please make my UPI limit 10,000", set()),
        ("I don't want my limit at 90,000", set()),
        ("my limit is 50,000, please refund the late fee of 300", {FEE}),
        ("I went over my 50,000 limit, please give back the 400 fee", {FEE}),
        ("meri limit 50,000 hai, late fee wapas kar do", {FEE}),
        ("I crossed my limit and paid a penalty of 400, I want it back", {FEE}),
        ("you set my limit at 50,000 and then charged an over-limit fee of 400", {FEE}),
        ("my limit is 50,000 and I lost my card", {CARD}),
        # two or more
        ("waive the annual fee and set my limit at 90,000", {FEE, LIMIT}),
        ("refund the 300 late fee. My limit should be 80,000 too", {FEE, LIMIT}),
        ("late fee wapas karo aur limit 80,000 kar do", {FEE, LIMIT}),
        ("I lost my card. In the new one I want a limit of 75,000", {CARD, LIMIT}),
        ("card kho gaya, naya bhejo, limit bhi 80 hazaar rakh do", {CARD, LIMIT}),
        ("lost my card, send a new one with a limit of 90,000", {CARD, LIMIT}),
        ("refund my late fee, limit 90,000 please", {FEE, LIMIT}),
        ("my card is broken, and the late fee was wrong", {FEE, CARD}),
        ("card toot gaya, aur annual fee bhi hata do", {FEE, CARD}),
        ("refund the late fee, and my card was stolen", {FEE, CARD}),
        ("late fee wapas karo aur limit bhi barha dijiye", {FEE, LIMIT}),
        ("my card is broken and I want a higher limit", {CARD, LIMIT}),
        ("refund the over-limit fee and raise my limit", {FEE, LIMIT}),
        ("card chori ho gaya, 300 ka late fee bhi laga hai", {FEE, CARD}),
        ("refund my fee, send a new card and increase my limit", {FEE, CARD, LIMIT}),
    ],
)
def test_find_requests(text, found):
    assert set(find_requests(text)) == found


def test_the_amount_that_makes_a_request_is_also_the_wanted_limit():
    for text, limit in [
        ("set my limit at 90,000", 90_000),
        ("my limit is 50,000, please make it 90,000", 90_000),
        ("refund the 300 late fee. My limit should be 80,000 too", 80_000),
        ("late fee 300 wapas karo aur limit bhi 80,000 kar do", 80_000),
    ]:
        assert "limit_increase" in find_requests(text)
        assert find_limit([text], 50_000) == limit


def test_any_text_is_safe_and_quick():
    for text in (
        "",
        " ",
        "\u20b9" * 2000,
        "card " * 400,
        "limit more " * 180,
        "not want a " * 180,
        "limit 9 to " * 180,
    ):
        assert isinstance(find_requests(text[:2000]), tuple)
