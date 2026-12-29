import sqlite3

from assistant.chains import Chains

OPEN = [{"tool": "open_app", "args": {"name": "Google Chrome"}}]
PROFILE = [{"tool": "click", "args": {"name": "Work", "what": "the work profile"}}]


def test_it_offers_after_three_times_and_does_nothing_before_a_yes():
    chains = Chains(sqlite3.connect(":memory:"))
    offers = []
    for _ in range(3):
        chains.seen(OPEN, True)
        assert not chains.follows()
        offers.append(chains.seen(PROFILE, True))
    assert offers[:2] == [None, None] and "Work" in offers[2]["text"]
    chains.settle(offers[2]["id"], True)
    chains.seen(OPEN, True)
    assert chains.follows()["steps"] == PROFILE
    chains.settle(offers[2]["id"], False)
    assert not chains.follows()
