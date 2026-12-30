"""The bank policy, confirmed by the project owner on 28 December 2026.

Every number of the policy, in one place. Change VERSION whenever a number changes: it is
saved with each decision, so an old decision can still be explained later.
"""

# Version 1.2: only the order changed, no number. With a card that is not active, the customer is
# still asked for what is missing. After that a person decides, as before.
VERSION = "1.2"

# Version 1.1: a customer who asks for this many different things at once gets a human.
REQUESTS_FOR_HUMAN = 2

# Below this confidence the customer is asked what they want. Same value as in models/intent.json.
INTENT_THRESHOLD = 0.70

# Fee refunds, in whole rupees
FEE_AUTOMATIC_UP_TO = 500  # tier 0
FEE_OTP_UP_TO = 2_000  # tier 1; above this a human decides
FEE_MAX_AGE_DAYS = 90
FEE_REFUND_WAIT_DAYS = 365  # one refund per customer in this time

# Card replacement
CARD_REASONS = ("lost", "stolen", "damaged", "swallowed")
CARD_REASONS_FOR_HUMAN = ("compromised",)  # card details stolen: someone else may be using them
ADDRESS_CHANGE_DAYS = 30  # a recent address change goes to a human
REPLACEMENT_WINDOW_DAYS = 365
REPLACEMENTS_FOR_HUMAN = 2  # this many in the window goes to a human
