# SPDX-License-Identifier: Apache-2.0
"""evidencebook-skills#600: a seller's published History card opens as a page in Maya's window. The name on the heading is
tied to a key by Maya's own deal record (Sherlock2): a card signed by another key, or with no deal, gets no name."""
from __future__ import annotations

import hashlib
import json
import types

import pytest

import pages

KEY = "ab" * 32


def deals(seller="alder", key=KEY):
    return [types.SimpleNamespace(seller=seller, seller_key=key)]


def test_a_card_signed_by_the_key_of_marys_deal_with_that_seller_is_headed_by_its_name():
    assert pages.received_holder_name(KEY, "alder", deals()) == "Alder Print Co."


@pytest.mark.parametrize("signer, held", [("cd" * 32, deals()), (KEY, deals("kestrel")), (KEY, []), ("cd" * 32, [])],
                         ids=["another key", "a deal with another seller", "no deal", "no deal, another key"])
def test_a_card_whose_key_her_deal_does_not_give_has_no_name(signer, held):
    assert pages.received_holder_name(signer, "alder", held) is None


BUNDLE = {"extensions": {"x-standard-history/v0": {"as_of": {"anchor_time": "2026-11-30T18:00:00Z"}}}, "records": []}


def verified(doc, **over):
    text = pages._canonical(doc)
    out = {"verdict": "VALID", "bundle_digest": hashlib.sha256(text.encode()).hexdigest(),
           "producer_signatures": {"status": "pass"}, "checkpoint": {"status": "pass"},
           "reader_witnesses": {"status": "pass"}}
    return {**out, **over}


def test_the_page_model_carries_the_signed_card_and_capsulectls_answer_and_no_rows(tmp_path):
    f = tmp_path / "card.json"
    f.write_text(json.dumps(BUNDLE))
    got = pages.received_card_input(f, verified(BUNDLE), name="Alder Print Co.", built_at="2026-11-30T19:00:00Z")
    assert got["reader"] == "recipient" and got["audience"] == {"kind": "shared"} and got["rows"] == [] and got["checks"] == []
    assert got["holder"] == {"name": "Alder Print Co."}
    m = got["machine"]
    assert m["text"] == pages._canonical(BUNDLE) and m["verify"]["bundle_digest"] == hashlib.sha256(m["text"].encode()).hexdigest()
    assert m["verify"]["checks"] == {"producer_signatures": "pass", "checkpoint": "pass", "witnesses": "pass"}
    assert m["verify"]["witness"]["at"] == "2026-11-30T18:00:00Z"  # a passed witness check names its time


def test_no_name_leaves_the_holder_without_one_and_a_withheld_witness_names_no_witness(tmp_path):
    f = tmp_path / "card.json"
    f.write_text(json.dumps(BUNDLE))
    got = pages.received_card_input(f, verified(BUNDLE, reader_witnesses={"status": "withheld"}), name=None, built_at="2026-11-30T19:00:00Z")
    assert got["holder"] == {} and got["machine"]["verify"]["checks"]["witnesses"] == "withheld"
    assert "witness" not in got["machine"]["verify"]
    none = pages.received_card_input(f, verified(BUNDLE, reader_witnesses=None), name=None, built_at="2026-11-30T19:00:00Z")
    assert "witnesses" not in none["machine"]["verify"]["checks"]  # no receipt carried: nothing is claimed


def test_a_file_that_is_not_the_bundle_capsulectl_verified_gets_no_page(tmp_path):
    f = tmp_path / "card.json"
    f.write_text(json.dumps({**BUNDLE, "extra": 1}))
    with pytest.raises(pages.pt.Refused, match="not the file capsulectl verified"):
        pages.received_card_input(f, verified(BUNDLE), name=None, built_at="2026-11-30T19:00:00Z")
