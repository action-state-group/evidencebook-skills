# SPDX-License-Identifier: Apache-2.0
"""A card's sample deals are counted one way everywhere (#814, #816), and two tool texts (#813, #818).

#816: Maya's chat said "11 deals, 1 didn't go as agreed" for Kestrel's card while her received card page said 1 deal,
1 not met, plus 10 sample deals. Both now take the split from ``pages.real_counts``, the page's own rule (the seed's
held-from time and the held count).
#814: a seller's own count line names its sample deals and who made them, so a two-sentence answer that repeats the
count says it too.
#818: opening a seller's card as a page names ard_show_history, never ard_assess, as the step before it.
#813: a card fetched before any deal keeps today's heading until capsule-viewer#923 lands (Sherlock2 said yes to a
listing name, which the vendored viewer cannot draw alone)."""
from __future__ import annotations

import json
import pathlib
import types

import pytest

import buyer
import desktop_server as ds
import flow
import pages
import screens
import wording
from cast import HELD_FROM

from test_received_card_page import CARD, SAMPLE_KEY, verified

AS_OF = "2026-12-03T08:00:00Z"
T = pages._epoch(AS_OF)


def card(of=11, held=10, dnh=1, undecided=0, against=1, waiting=0):
    c = {"derivation": "standard_history/3", "outcomes": {"of": of, "held": held, "did_not_hold": dnh, "undecided": undecided},
         "disputes": {"received": {"of": against, "by_outcome": {"against": against, "open": 0, "for": 0, "split": 0,
                                                                "no_finding": 0, "withdrawn": 0, "of": against},
                                  "by_forum": {"auto": against, "network": 0, "rail": 0, "external": 0, "of": against}},
                     "raised": {"of": 0, "by_outcome": {}}}}
    if waiting:
        c["not_counted"] = {"of": waiting, "shop_preauth": 0, "no_witness_time": waiting}
    return c


# -- the rule: pages.real_counts ---------------------------------------------------------------------

def test_a_card_from_the_held_from_time_on_with_every_sample_held_is_split():
    assert pages.real_counts(card(), AS_OF, 10, T) == {"of": 1, "held": 0, "did_not_hold": 1, "undecided": 0}
    assert pages.real_counts(card(), AS_OF, 10, T - 3600)["of"] == 1  # the card's own minute and later both count


@pytest.mark.parametrize("why, c, at, n, held_from", [
    ("the card is older than the seed's held-from time", card(), AS_OF, 10, T + 60),
    ("the card holds fewer held deals than there are samples (aged out)", card(of=8, held=7), AS_OF, 10, T),
    ("the card counts fewer deals than there are samples", card(of=7, held=7, dnh=0), AS_OF, 10, T),
    ("no sample count", card(), AS_OF, 0, T),
    ("no as-of time", card(), None, 10, T),
    ("counts that are not numbers", {"outcomes": {"of": "11", "held": 10}}, AS_OF, 10, T),
    ("no outcomes", {}, AS_OF, 10, T)])
def test_a_card_that_cannot_hold_every_sample_as_held_is_not_split(why, c, at, n, held_from):
    assert pages.real_counts(c, at, n, held_from) is None, why


@pytest.mark.parametrize("held_from, split", [(pages._epoch(json.loads(CARD.read_text())["extensions"]["x-standard-history/v0"]
                                                            ["as_of"]["anchor_time"]) - 3600, True), (2e9, False)])
def test_the_page_says_the_samples_held_exactly_when_the_rule_splits_the_card(held_from, split):
    """The page and the chat share the rule: the page's ``sample_outcomes`` follows real_counts on the same card."""
    doc = json.loads(CARD.read_text())
    got = pages.received_card_input(CARD, verified(doc), seller="kestrel", deals=[], built_at="2026-12-03T02:00:00Z",
                                    sample_deals=(10, SAMPLE_KEY, held_from))
    rec = doc["records"][0]
    c = doc["disclosures"][rec["capsule_id"]]["agent_input"]
    at = doc["extensions"]["x-standard-history/v0"]["as_of"]["anchor_time"]
    assert ("sample_outcomes" in got) is split is (pages.real_counts(c, at, 10, held_from) is not None)


# -- the words: screens.card_line -----------------------------------------------------------------------

def test_the_reported_eleven_deal_card_counts_its_one_real_deal_and_the_samples_apart():
    real = pages.real_counts(card(), AS_OF, 10, T)
    assert screens.card_line(card(), samples=(10, real)) == (
        "1 deal, 1 didn't go as agreed (plus the operator's 10 sample deals, not counted). "
        "Disputes received from other parties, across all counted deals: 1 (1 ruled against them).")
    # the name the page gives the holder, or "them" (#829)
    assert screens.card_line(card(), samples=(10, real), holder="Kestrel Print").endswith("1 (1 ruled against Kestrel Print).")


def test_an_older_card_with_a_sample_count_and_no_outcome_counts_says_no_count():
    """As the page: no deal count and no outcome counts, only that they are not shown and why."""
    assert screens.card_line(card(), samples=(10, None)) == (
        "Outcome counts not shown: this history includes the operator's 10 sample deals. "
        "Dispute counts not shown: this history includes sample deals.")  # Sherlock2, ops u571 point 2
    assert "11 deals" not in screens.card_line(card(), samples=(10, None))


def test_a_card_of_samples_only_says_no_deals_yet_and_the_samples():
    c = card(of=10, held=10, dnh=0, against=0)
    assert screens.card_line(c, samples=(10, pages.real_counts(c, AS_OF, 10, T))) == (
        "No deals yet (plus the operator's 10 sample deals, not counted), and no disputes.")


def test_a_deal_waiting_for_a_time_stamp_is_still_said_beside_the_samples():
    c = card(of=10, held=10, dnh=0, against=0, waiting=1)
    assert screens.card_line(c, samples=(10, pages.real_counts(c, AS_OF, 10, T))) == (
        "No deals counted yet: 1 deal waiting for a time-stamp (plus the operator's 10 sample deals, not counted), "
        "and no disputes.")
    assert screens.card_line(c, samples=(10, None)) == (  # no dispute received: no dispute sentence (u571)
        "Outcome counts not shown: this history includes the operator's 10 sample deals. "
        "1 more deal not counted yet: waiting for a time-stamp.")


def test_a_sellers_own_count_names_its_samples_and_who_made_them():
    c = card(of=16, held=16, dnh=0, against=0)
    assert screens.card_line(c, own=True, samples=(15, pages.real_counts(c, AS_OF, 15, T))) == (
        "1 deal · you fell short on none (plus the operator's 15 sample deals, not counted).")  # none received: no sentence
    c = card(of=16, held=16, dnh=0, against=1)
    assert screens.card_line(c, own=True, samples=(15, pages.real_counts(c, AS_OF, 15, T))).endswith(
        "not counted). Disputes received from other parties, across all counted deals: 1 (1 ruled against you).")


def test_a_sellers_longest_own_count_is_said_whole_with_its_samples():
    """Since #925 a seller's reply says the card's counts whole, outside its own sentences' 25-word limit, so the test
    pins the text, not its length: deals made in this run, one held, one that can still be disputed."""
    c = card(of=12, held=11, dnh=0, undecided=1, against=0)
    first = screens.card_line(c, own=True, samples=(10, pages.real_counts(c, AS_OF, 10, T))).removesuffix(".")
    assert first == ("2 deals · you did not fall short on the 1 decided deal · 1 can still be disputed (plus the operator's "
                     "10 sample deals, not counted)")
