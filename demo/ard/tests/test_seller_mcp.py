# SPDX-License-Identifier: Apache-2.0
"""A seller's MCP endpoint and the buyer's link to it, over real HTTP on 127.0.0.1 (no network, no capsulectl): what a
buyer puts, lists, gets and withdraws, and what it never touches."""
import json
import threading
import time

import pytest

import link
import seller_mcp
import wire
from party import Refused

@pytest.fixture(autouse=True)
def _quick_send(monkeypatch):
    monkeypatch.setenv("ARD_TRANSPORT", "mcp")  # the transport under test (the suite's default is the shared folder)
    monkeypatch.setattr(link, "FLUSH_S", 1)  # a send to an endpoint that is down gives up quickly


DEAL = "deal-" + "ab" * 8
OTHER = "deal-" + "cd" * 8


@pytest.fixture()
def endpoint(tmp_path):
    e = seller_mcp.SellerEndpoint(tmp_path, "alder", require_signature=False).start()
    yield e
    e.close()


def _link(tmp_path, endpoint, me="maya"):
    return link.SellerLink(tmp_path, me, lambda seller: endpoint.url if seller == "alder" else None)


def test_put_lands_in_the_sellers_inbox_and_every_buyer_kind_is_taken(tmp_path, endpoint):
    for kind in wire.TO_SELLER:
        body = json.dumps({"buyer": "maya", "kind": kind})
        assert endpoint.put(DEAL, kind, body) == "stored"
        assert wire.path(tmp_path, "alder", DEAL, kind).read_text() == body


@pytest.mark.parametrize("deal_id,kind,content", [
    ("../evil", "offer", "{}"), ("deal-xyz", "offer", "{}"), (DEAL, "act", "{}"), (DEAL, "../x", "{}"),
    (DEAL, "offer", ""), (DEAL, "offer", "not json"), (DEAL, "offer", "[1]"), (DEAL, "offer", "x" * (1 << 20 + 1)),
    (DEAL, "from", "{}"), (DEAL, "from", json.dumps({"buyer": "../x"})), (DEAL, "from", json.dumps({"buyer": "A B"}))])
def test_put_refuses_what_is_not_a_file_of_the_wire(tmp_path, endpoint, deal_id, kind, content):
    with pytest.raises(Refused):
        endpoint.put(deal_id, kind, content)
    assert not list((tmp_path / "stage" / "wire").rglob("*.json")) if (tmp_path / "stage" / "wire").exists() else True


def test_a_put_again_replaces_whole_and_equal_bytes_are_a_no_op(tmp_path, endpoint):
    endpoint.put(DEAL, "statement", '{"a": 1}')
    endpoint.put(DEAL, "statement", '{"a": 1}')
    endpoint.put(DEAL, "statement", '{"a": 2}')
    assert wire.path(tmp_path, "alder", DEAL, "statement").read_text() == '{"a": 2}'
    assert not [p for p in (tmp_path / "stage" / "wire" / "alder").iterdir() if p.name.endswith(".tmp")]


def test_concurrent_puts_to_one_slot_leave_one_writers_complete_bytes(tmp_path, endpoint):
    bodies = [json.dumps({"n": i, "pad": "x" * 5000}) for i in range(12)]
    ts = [threading.Thread(target=endpoint.put, args=(DEAL, "offer", b)) for b in bodies]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert wire.path(tmp_path, "alder", DEAL, "offer").read_text() in bodies


def test_the_outbox_is_per_buyer_and_lists_only_what_a_seller_hands_a_buyer(tmp_path, endpoint):
    src = tmp_path / "f.json"
    src.write_text('{"k": 1}')
    wire.hand_to_buyer(tmp_path, "alder", "maya", DEAL, "agree", src)
    wire.hand_to_buyer(tmp_path, "alder", "other-buyer", OTHER, "act", src)
    assert json.loads(endpoint.files("maya")) == [{"deal_id": DEAL, "kind": "agree"}]
    assert json.loads(endpoint.files("other-buyer")) == [{"deal_id": OTHER, "kind": "act"}]
    assert endpoint.get(DEAL, "agree", "maya") == '{"k": 1}'
    with pytest.raises(Refused):
        endpoint.get(DEAL, "agree", "other-buyer")  # that buyer's outbox has no such file
    with pytest.raises(Refused):
        endpoint.get(DEAL, "offer", "maya")  # not a seller-to-buyer kind
    with pytest.raises(Refused):
        endpoint.files("../x")


def test_the_buyers_link_puts_and_fetches_over_http(tmp_path, endpoint):
    lk = _link(tmp_path, endpoint)
    assert lk.put("alder", DEAL, "from", b'{"buyer": "maya"}') is True
    assert lk.put("alder", DEAL, "offer", b'{"o": 1}') is True
    assert wire.path(tmp_path, "alder", DEAL, "offer").read_text() == '{"o": 1}'
    assert lk.sent("alder", DEAL, "offer") and lk.queued() == 0
    src = tmp_path / "a.json"
    src.write_text('{"agreed": true}')
    wire.hand_to_buyer(tmp_path, "alder", "maya", DEAL, "agree", src)
    assert not wire.path(tmp_path, "maya", DEAL, "agree").exists()  # not in her inbox until she syncs
    got = lk.wait("alder", DEAL, "agree", 5)
    assert got.read_text() == '{"agreed": true}' and got == wire.path(tmp_path, "maya", DEAL, "agree")


def test_a_wait_picks_up_a_file_that_arrives_later_in_the_deadline(tmp_path, endpoint):
    lk = _link(tmp_path, endpoint)
    src = tmp_path / "a.json"
    src.write_text("{}")
    threading.Timer(1.0, wire.hand_to_buyer, (tmp_path, "alder", "maya", DEAL, "act", src)).start()
    t = time.monotonic()
    assert lk.wait("alder", DEAL, "act", 10).is_file() and time.monotonic() - t < 9


def test_a_wait_that_gets_nothing_says_so(tmp_path, endpoint):
    with pytest.raises(Refused, match="no agree from the other side"):
        _link(tmp_path, endpoint).wait("alder", DEAL, "agree", 1)


def test_a_send_to_an_endpoint_that_is_down_stays_queued_and_goes_out_exactly_as_it_was(tmp_path):
    lk = link.SellerLink(tmp_path, "maya", lambda s: "http://127.0.0.1:9/mcp")
    assert lk.put("alder", DEAL, "from", b'{"buyer": "maya"}') is False
    assert lk.put("alder", DEAL, "offer", b'{"o": 1}') is False
    assert lk.queued("alder") == 2 and not lk.sent("alder", DEAL, "from")
    e = seller_mcp.SellerEndpoint(tmp_path, "alder", require_signature=False).start()  # the seller comes up
    try:
        lk.endpoint = lambda s: e.url
        lk.flush("alder", 5)
        assert lk.queued() == 0 and lk.sent("alder", DEAL, "from") and lk.sent("alder", DEAL, "offer")
        assert wire.path(tmp_path, "alder", DEAL, "offer").read_bytes() == b'{"o": 1}'
    finally:
        e.close()


def test_a_queue_survives_the_window_and_keeps_its_order(tmp_path, endpoint):
    down = link.SellerLink(tmp_path, "maya", lambda s: None)
    down.put("alder", DEAL, "ref", b'{"r": 1}')
    down.put("alder", DEAL, "paid", b'{"p": 1}')
    reopened = _link(tmp_path, endpoint)  # a new process, the same home
    reopened.sync("alder")
    assert reopened.queued() == 0
    assert reopened.sent("alder", DEAL, "ref") and reopened.sent("alder", DEAL, "paid")


def test_an_endpoint_refusal_is_not_retried_forever(tmp_path, endpoint):
    lk = _link(tmp_path, endpoint)
    assert lk.put("alder", DEAL, "offer", b"not json") is False
    assert lk.queued() == 0 and list((tmp_path / "maya" / "sendq" / "alder").glob("*.rejected"))


def test_withdraw_wins_until_the_seller_claims_the_offer(tmp_path, endpoint):
    lk = _link(tmp_path, endpoint)
    lk.put("alder", DEAL, "from", b'{"buyer": "maya"}')
    lk.put("alder", DEAL, "offer", b"{}")
    assert lk.withdraw("alder", DEAL) == "withdrawn"
    assert not wire.path(tmp_path, "alder", DEAL, "offer").exists()
    assert wire.claim(tmp_path, "alder", DEAL) is False  # nothing left for the seller to take
    lk.put("alder", OTHER, "offer", b"{}")
    assert wire.claim(tmp_path, "alder", OTHER) is True
    assert lk.withdraw("alder", OTHER) == "already_accepted"
    assert wire.path(tmp_path, "alder", OTHER, "offer").is_file()
    assert lk.withdraw("alder", "deal-" + "ee" * 8) == "unknown"


def test_a_withdraw_when_the_endpoint_cannot_be_asked_is_uncertain(tmp_path):
    lk = link.SellerLink(tmp_path, "maya", lambda s: "http://127.0.0.1:9/mcp")
    assert lk.withdraw("alder", DEAL) == "uncertain"


def test_the_link_opens_nothing_under_the_sellers_folders(tmp_path, endpoint, monkeypatch):
    import builtins
    import os
    opened = []
    real_open, real_stat = builtins.open, os.stat
    guarded = (str(tmp_path / "stage" / "wire" / "alder"), str(tmp_path / "stage" / "outbox"))

    def watch(path):
        if threading.current_thread().name.startswith("MainThread") and str(path).startswith(guarded):
            opened.append(str(path))

    monkeypatch.setattr(builtins, "open", lambda p, *a, **k: (watch(p), real_open(p, *a, **k))[1])
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: (watch(p), real_stat(p, *a, **k))[1])
    lk = _link(tmp_path, endpoint)
    lk.put("alder", DEAL, "from", b'{"buyer": "maya"}')
    lk.sync("alder")
    lk.sent("alder", DEAL, "from")
    assert opened == []


# -- who may call: the buyer's deal key ----------------------------------------------------------------------------

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

import httpsig  # noqa: E402


def _key(n: int) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(bytes([n]) * 32)


KEY_A, KEY_B = _key(1), _key(2)
A, B = httpsig.key_id_of(KEY_A), httpsig.key_id_of(KEY_B)


@pytest.fixture()
def signed(tmp_path):
    e = seller_mcp.SellerEndpoint(tmp_path, "alder").start()
    yield e
    e.close()


def _offer(key_id: str, **more) -> bytes:
    """An offer file as capsulectl-deal writes it (evidencebook xdealv1.Pair): the signer's key_id is in its ``record``."""
    return json.dumps({"record": {"key_id": key_id, "signature": "00"}, "agent_input": {"body": {}}, **more}).encode()


def _signed_link(tmp_path, endpoint, key, me="maya"):
    return link.SellerLink(tmp_path, me, lambda s: endpoint.url if s == "alder" else None, private=key)


def test_a_request_without_a_valid_signature_never_reaches_a_tool(tmp_path, signed):
    lk = _signed_link(tmp_path, signed, None)  # sends unsigned
    assert lk.put("alder", DEAL, "from", b'{"buyer": "maya"}') is False  # a 401 is a failure to deliver, queued
    assert not wire.path(tmp_path, "alder", DEAL, "from").exists()


def test_signatures_verify_and_every_part_is_checked():
    body = b'{"a": 1}'
    h = {k.lower(): v for k, v in httpsig.sign(KEY_A, "POST", "http://127.0.0.1:1/mcp", body, now=1000).items()}
    assert httpsig.verify("POST", "http://127.0.0.1:1/mcp", body, h, now=1000) == A
    for method, uri, b, hh, now in [("GET", "http://127.0.0.1:1/mcp", body, h, 1000),
                                    ("POST", "http://127.0.0.1:2/mcp", body, h, 1000),
                                    ("POST", "http://127.0.0.1:1/mcp", b"{}", h, 1000),
                                    ("POST", "http://127.0.0.1:1/mcp", body, h, 1000 + httpsig.SKEW_S + 1),
                                    ("POST", "http://127.0.0.1:1/mcp", body, {**h, "signature-input": h["signature-input"].replace(A, B)}, 1000),
                                    ("POST", "http://127.0.0.1:1/mcp", body, {k: v for k, v in h.items() if k != "signature"}, 1000)]:
        with pytest.raises(httpsig.BadSignature):
            httpsig.verify(method, uri, b, hh, now=now)


def test_the_first_offer_binds_the_deal_to_the_key_that_signed_it(tmp_path, signed):
    a = _signed_link(tmp_path, signed, KEY_A)
    assert a.put("alder", DEAL, "from", b'{"buyer": "maya"}') and a.put("alder", DEAL, "offer", _offer(A))
    assert a.put("alder", DEAL, "ref", b'{"r": 1}') is True
    assert json.loads(wire.path(tmp_path, "alder", DEAL, "ref").read_text()) == {"r": 1}


def test_another_key_cannot_put_into_a_bound_deal(tmp_path, signed):
    a, b = _signed_link(tmp_path, signed, KEY_A), _signed_link(tmp_path, signed, KEY_B, me="intruder")
    a.put("alder", DEAL, "from", b'{"buyer": "maya"}')
    a.put("alder", DEAL, "offer", _offer(A))
    for kind, body in (("paid", b"{}"), ("statement", b"{}"), ("from", b'{"buyer": "intruder"}'), ("offer", _offer(B))):
        assert b.put("alder", DEAL, kind, body) is False  # refused, not retried
    assert not wire.path(tmp_path, "alder", DEAL, "paid").exists()
    assert wire.path(tmp_path, "alder", DEAL, "offer").is_file()


def test_an_offer_must_be_signed_under_the_key_that_signed_the_request(tmp_path, signed):
    a = _signed_link(tmp_path, signed, KEY_A)
    assert a.put("alder", DEAL, "offer", _offer(B)) is False  # the file names another signer
    assert not wire.path(tmp_path, "alder", DEAL, "offer").exists()
    assert a.put("alder", DEAL, "offer", json.dumps({"agent_input": {}}).encode()) is False  # names none
    assert a.put("alder", DEAL, "offer", json.dumps({"key_id": A, "agent_input": {}}).encode()) is False  # not in its record


def test_a_deal_bound_to_one_buyer_name_is_not_rebound_to_another(tmp_path, signed):
    a = _signed_link(tmp_path, signed, KEY_A)
    a.put("alder", DEAL, "from", b'{"buyer": "maya"}')
    assert a.put("alder", DEAL, "from", b'{"buyer": "someone-else"}') is False


def test_the_outbox_is_answered_only_to_the_key_and_buyer_name_the_deal_is_bound_to(tmp_path, signed):
    a, b = _signed_link(tmp_path, signed, KEY_A), _signed_link(tmp_path, signed, KEY_B)
    a.put("alder", DEAL, "from", b'{"buyer": "maya"}')
    a.put("alder", DEAL, "offer", _offer(A))
    src = tmp_path / "a.json"
    src.write_text('{"agreed": true}')
    wire.hand_to_buyer(tmp_path, "alder", "maya", DEAL, "agree", src)
    assert json.loads(signed.files("maya", A)) == [{"deal_id": DEAL, "kind": "agree"}]
    assert json.loads(signed.files("maya", B)) == []  # another key sees nothing of it, under any name
    assert json.loads(signed.files("other-name", A)) == []
    with pytest.raises(Refused):
        signed.get(DEAL, "agree", "maya", B)
    with pytest.raises(Refused):
        signed.get(DEAL, "agree", "other-name", A)
    assert a.sync("alder") == 1 and wire.path(tmp_path, "maya", DEAL, "agree").is_file()
    assert b.sync("alder") == 0
    with pytest.raises(Refused):
        signed.files("maya", None)  # a call with no key at all


def test_withdraw_needs_the_deals_key(tmp_path, signed):
    a, b = _signed_link(tmp_path, signed, KEY_A), _signed_link(tmp_path, signed, KEY_B)
    a.put("alder", DEAL, "from", b'{"buyer": "maya"}')
    a.put("alder", DEAL, "offer", _offer(A))
    assert b.withdraw("alder", DEAL) == "uncertain"  # the endpoint refuses it
    assert wire.path(tmp_path, "alder", DEAL, "offer").is_file()
    assert a.withdraw("alder", DEAL) == "withdrawn"
