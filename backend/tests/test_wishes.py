"""Which requests a text asks for, by words. All sentences are invented."""

import pytest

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
        # two or more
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


def test_any_text_is_safe_and_quick():
    for text in ("", " ", "\u20b9" * 2000, "card " * 400, "limit more " * 180, "not want a " * 180):
        assert isinstance(find_requests(text[:2000]), tuple)
