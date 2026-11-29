# SPDX-License-Identifier: Apache-2.0
import json
import os
import time

import pytest

pytest.importorskip("mcp")  # the endpoint is the MCP server's; CI's demo environment has both
if not os.environ.get("ARD_EVIDENCEBOOK"):
    pytest.skip("ARD_EVIDENCEBOOK names the evidencebook checkout the demo imports", allow_module_level=True)

import books as bk  # noqa: E402
import endpoint as ep  # noqa: E402
import state  # noqa: E402
from party import Refused  # noqa: E402
from test_books import FakeAgent, K1, K2  # noqa: E402
from test_state import make_home  # noqa: E402

FROM = json.dumps({"buyer": "maya"})


def make(tmp_path, sample_files=0, **kw):
    store = state.LocalStore(tmp_path / "bucket")
    make_home(tmp_path / "seed")
    for i in range(sample_files):  # the sample deals' own files, in the folder a guest's files go to
        (tmp_path / "seed" / "stage" / "wire" / "alder" / f"deal-{i:08x}.agree.json").write_text("{}")
    (tmp_path / "seed" / "stage" / "cards").mkdir(parents=True)
    (tmp_path / "seed" / "stage" / "cards" / "alder.json").write_text('{"card": "sample"}')
    state.Book(store, "alder", tmp_path / "seed").publish_base()
    base = tmp_path / "inst" / "base"
    state.unpack(store.get("base/alder.tar")[0], base)
    p = bk.BookProvider(store, "alder", tmp_path / "inst", FakeAgent, mode="shared")
    return ep.HostedEndpoint(p, "alder", lambda path: b'{"entries": []}' if path == "/.well-known/ard.json" else None, **kw), p


def test_a_guest_reaches_only_their_own_deals(tmp_path):
    e, _ = make(tmp_path)
    assert e.put("deal-00000001", "from", FROM, K1) == "stored"
    assert e.put("deal-00000002", "from", FROM, K2) == "stored"
    assert json.loads(e.files("maya", K1)) == [] and json.loads(e.files("maya", K2)) == []
    with pytest.raises(Refused):  # K2 cannot withdraw or read K1's deal: it has no such deal in its own book
        e.get("deal-00000001", "agree", "maya", K2)


def test_an_unsigned_request_is_refused_before_any_book(tmp_path):
    e, p = make(tmp_path)
    with pytest.raises(Refused, match="not signed"):
        e.put("deal-00000001", "from", FROM, None)
    assert not p._loaded


def test_a_key_cannot_change_a_deal_that_is_not_its_own(tmp_path):
    e, p = make(tmp_path)
    with pytest.raises(Refused, match="not bound to the key"):
        e.put("deal-00000001", "agree", "{}", K1)  # no deal of this key's
    assert json.loads(e.files("maya", K1)) == []
    assert not any(home_of(p).rglob("deal-00000001.*"))  # nothing was written for it


def test_every_key_reads_the_one_shared_card(tmp_path):
    e, p = make(tmp_path)
    assert json.loads(e.ard("/cards/alder.json", K1)) == {"card": "sample"}  # the seed's card until a deal changes it
    e.put("deal-00000001", "from", FROM, K1)
    (home_of(p) / "stage" / "cards" / "alder.json").write_text('{"card": "after K1 deal"}')
    assert "after" in e.ard("/cards/alder.json", K1)
    assert "after" in e.ard("/cards/alder.json", K2)  # the seller's one record counts every guest's deal
    assert e.ard("/.well-known/ard.json", K2) == '{"entries": []}'


def test_the_per_key_rate_answers_busy(tmp_path):
    import hostlimits
    e, _ = make(tmp_path, key_limiter=hostlimits.RateLimiter(2))
    e.files("maya", K1)
    e.files("maya", K1)
    with pytest.raises(Refused, match="busy, retry later"):
        e.files("maya", K1)
    e.files("maya", K2)  # another key has its own allowance




def home_of(p):
    return p._loaded["shared"].book.home


def test_guests_share_one_book_and_see_only_their_own_deals(tmp_path):
    """The shared book holds every guest's deal (each counted on the one card); a guest's deal_list and deal_get reach only its own."""
    e, p = make(tmp_path)
    e.put("deal-00000001", "from", FROM, K1)
    e.put("deal-00000002", "from", FROM, K2)
    assert len(p._loaded) == 1  # one book, not one per guest
    (home_of(p) / "stage" / "outbox" / "alder" / "maya").mkdir(parents=True, exist_ok=True)
    for deal in ("deal-00000001", "deal-00000002"):
        (home_of(p) / "stage" / "outbox" / "alder" / "maya" / f"{deal}.agree.json").write_text(json.dumps({"deal": deal}))
    assert [d["deal_id"] for d in json.loads(e.files("maya", K1))] == ["deal-00000001"]
    assert [d["deal_id"] for d in json.loads(e.files("maya", K2))] == ["deal-00000002"]
    assert json.loads(e.get("deal-00000001", "agree", "maya", K1)) == {"deal": "deal-00000001"}
    with pytest.raises(Refused):  # K2 cannot read K1's file
        e.get("deal-00000001", "agree", "maya", K2)
    with pytest.raises(Refused):  # nor take K1's offer back
        e.withdraw("deal-00000001", K2)


def test_a_key_may_start_three_deals_a_day(tmp_path):
    e, _ = make(tmp_path)
    for i in range(ep.MAX_DEALS_PER_KEY_DAY):
        e.put(f"deal-0000000{i}", "from", FROM, K1)
    with pytest.raises(Refused, match="takes 3 deals in 24 hours from one buyer key"):
        e.put("deal-000000aa", "from", FROM, K1)
    e.put("deal-0000000b", "from", FROM, K2)  # another key is not held back
    e.put("deal-00000000", "from", FROM, K1)  # a deal it already has is not a new one


def test_the_per_key_day_window_slides(tmp_path):
    e, p = make(tmp_path)
    for i in range(ep.MAX_DEALS_PER_KEY_DAY):
        e.put(f"deal-0000000{i}", "from", FROM, K1)
    ep._caps(home_of(p), "alder", "from", "deal-000000aa", K1, now=time.time() + ep.DAY_S + 5)  # a day later: allowed


def test_the_shared_book_stops_at_its_guest_deal_limit_with_a_plain_line(tmp_path, monkeypatch):
    monkeypatch.setattr(ep, "MAX_GUEST_DEALS", 2)
    e, _ = make(tmp_path)
    e.put("deal-00000001", "from", FROM, K1)
    e.put("deal-00000002", "from", FROM, K2)
    with pytest.raises(Refused, match="has reached its limit of 2 guest deals. A new demo seller, with a new key and fresh records"):
        e.put("deal-00000003", "from", FROM, "c" * 64)
    e.put("deal-00000001", "offer", json.dumps({"record": {"key_id": K1}}), K1)  # a deal already in the book goes on to its end


def test_a_key_holds_at_most_so_many_files(tmp_path, monkeypatch):
    monkeypatch.setattr(ep, "MAX_FILES_PER_KEY", 3)
    e, p = make(tmp_path)
    e.put("deal-00000001", "from", FROM, K1)
    wire = home_of(p) / "stage" / "wire" / "alder"
    for i in range(3):
        (wire / f"deal-00000001.stuff{i}.json").write_text("{}")
    with pytest.raises(Refused, match="at most 3 files"):
        e.put("deal-00000001", "offer", json.dumps({"record": {"key_id": K1}}), K1)


def test_a_card_read_is_made_after_a_fresh_stamp_from_the_shared_book(tmp_path):
    """The card a guest reads counts their deal: the agent is asked to stamp first, and the read comes after the round."""
    e, p = make(tmp_path)

    class Stamping(FakeAgent):
        def round(self):
            if getattr(self, "card_now", False):
                self.card_now = False
                (self.home / "stage" / "cards" / "alder.json").write_text('{"card": "after the stamp"}')
    p.make_agent = Stamping
    assert "after the stamp" in e.ard("/cards/alder.json", K1)  # a key with no deal reads the shared book's card too
    assert "after the stamp" in e.ard("/cards/alder.json", K2)
