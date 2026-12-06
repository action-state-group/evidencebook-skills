# SPDX-License-Identifier: Apache-2.0
"""evidencebook-skills#929: a search's state (the sellers found, the ask, the pick, the assessments and the checked
cards) belongs to that search. A new search clears all of it together, so ard_pick refuses a seller the current search
did not assess; and a tool call still running from an earlier search (tool calls run on threads of their own) adds,
restores or deletes nothing in the new search's state.

The writes to per-search state from a tool call, found by searching desktop_server.py for writes to ``entries``, ``ask``,
``picked``, ``assessed`` and ``evidence`` (each has a controlled interleaving below):
  1. ard_find_sellers: the commit of entries, ask, picked, assessed and evidence (``_commit_search``);
  2. ard_show_history: ``s.evidence[id] = ev``;
  3. ard_assess: ``s.assessed[id] = a``;
  4. ard_pick: ``s.picked.pop(key)`` (a seller that will refuse the payment);
  5. ard_pick: ``s.picked[key] = said``;
  6. ard_assess: ``s.assessed.pop`` and ``s.picked.pop`` for a seller whose card no longer checks out.
Within one search a write is also bound to what the call read: an assessment to the evidence it read, a pick and a
payment to the assessment they cite.
ard_pay reads the pick and holds its snapshot; it is checked against the search before it sends or pays anything."""
from __future__ import annotations

import threading
import types

import pytest

import buyer
import desktop_server as ds
import screens


class FakeMaya:
    name = "maya"

    def __init__(self):
        self.notes_made = []

    def note(self, record_type, statement, **kw):
        self.notes_made.append((record_type, statement))
        return {"record_id": f"rec-{len(self.notes_made)}"}

    def notes(self, record_type):
        return []

    def picked(self, deal_id, words, item):
        return "intent"


#: A card the History step can word (no deals, no disputes).
CARD = {"derivation": "standard_history/3",
        "outcomes": {"of": 0, "held": 0, "did_not_hold": 0, "undecided": 0},
        "disputes": {"received": {"of": 0, "by_outcome": {"against": 0, "open": 0, "for": 0, "split": 0, "no_finding": 0,
                                                          "withdrawn": 0, "of": 0},
                                  "by_forum": {"auto": 0, "network": 0, "rail": 0, "external": 0, "of": 0}},
                     "raised": {"of": 0, "by_outcome": {}}}}


def _entry(key, price=1000):
    return {"id": key, "name": key.title(), "commitment": {"key_id": f"k-{key}"}, "offer": {"price_msat": price}}


def _assessment(verdict="GO"):
    return types.SimpleNamespace(price_msat=1000, verdict=verdict, record_id="assess-1", pack_digest="p", cap_msat=None,
                                 tier=None, reasons=[], rulings=[])


class Held:
    """Holds a call at one step until the test releases it, and says it got there."""

    def __init__(self):
        self.arrived, self.go = threading.Event(), threading.Event()

    def wait(self):
        self.arrived.set()
        assert self.go.wait(10), "the held call was never released"


class WatchedLock:
    """A lock that says when a thread has reached it, so a test waits for the thread to be blocked there, not for time."""

    def __init__(self):
        self.lock, self.reached = threading.Lock(), threading.Event()

    def __enter__(self):
        self.reached.set()
        self.lock.acquire()

    def __exit__(self, *exc):
        self.lock.release()

    def acquire(self):
        self.lock.acquire()

    def release(self):
        self.lock.release()


def _in_thread(fn, *args):
    out: list = []
    th = threading.Thread(target=lambda: out.append(fn(*args)))
    th.start()
    return th, out


@pytest.fixture
def s(monkeypatch):
    """An earlier search that found both sellers, checked both cards and assessed both as GO."""
    maya = FakeMaya()
    entries = [_entry("alder"), _entry("kestrel")]
    sess = types.SimpleNamespace(
        maya=maya, home=None, entries=list(entries), ask="the first ask", picked={}, pack=None, deals=[], log=[],
        keys={"alder": "k-alder", "kestrel": "k-kestrel"},
        evidence={k: buyer.Evidence(k, card=dict(CARD)) for k in ("alder", "kestrel")},
        assessed={"alder": _assessment(), "kestrel": _assessment()},
        adjudicator=types.SimpleNamespace(named=dict), rail=None, pay_lock=threading.Lock())
    sess.next_search = list(entries)  # what the next ard_find_sellers finds
    monkeypatch.setattr(ds, "session", lambda: sess)
    monkeypatch.setattr(ds, "_session", None)
    monkeypatch.setattr(ds, "_real", lambda: False)
    monkeypatch.setattr(ds, "gate_off", lambda: True)
    monkeypatch.setattr(ds.finder, "find", lambda home, who: types.SimpleNamespace(
        entries=list(sess.next_search), registry=None, lines=[]))
    monkeypatch.setattr(buyer, "record_search", lambda *a: None)
    monkeypatch.setattr(buyer, "hosted_problem", lambda *a: None)
    monkeypatch.setattr(buyer, "assess", lambda *a: _assessment())
    monkeypatch.setattr(screens, "decision_line", lambda a, ev, ceiling=None: "GO: line")
    monkeypatch.setattr(screens, "check_lines", lambda ev: ["checked"])
    return sess


def _search(s, *keys):
    s.next_search = [_entry(k) for k in keys]
    return ds.ard_find_sellers("a new ask")


def test_a_new_search_clears_the_assessments_and_evidence_with_the_entries_it_replaces(s):
    """Both sellers were assessed under the first search; the second finds only Kestrel: Alder cannot be picked."""
    _search(s, "kestrel")
    assert [e["id"] for e in s.entries] == ["kestrel"] and s.ask == "a new ask"
    assert s.assessed == {} and s.evidence == {} and s.picked == {}
    out = ds.ard_pick("alder")
    assert out.startswith("REFUSED") and screens.REOPENED in out, out
    out = ds.ard_pick("kestrel")  # Kestrel was found again, but the new search never assessed it
    assert out.startswith("REFUSED") and screens.REOPENED in out, out
    assert s.maya.notes_made == [] and s.picked == {}


def test_a_seller_whose_card_fails_to_verify_on_reassessment_cannot_be_picked(s, monkeypatch):
    """Both sellers answer the second search, but Alder's card does not check out when Maya's agent looks again: its
    assessment from the first search must not carry over."""
    _search(s, "alder", "kestrel")
    assert s.assessed == {} and s.evidence == {}
    monkeypatch.setattr(buyer, "gather", lambda home, maya, e: buyer.Evidence(e["id"], card=None if e["id"] == "alder"
                                                                               else dict(CARD)))
    history = ds.ard_show_history()
    assert "REFUSED" not in history and "History card:" in history, history  # the tool itself ran through
    out = ds.ard_assess()
    assert "Alder" in out and "not assessed: no checked History card" in out, out
    assert set(s.assessed) == {"kestrel"}
    refused = ds.ard_pick("alder")
    assert refused.startswith("REFUSED") and screens.REOPENED in refused and s.picked == {}, refused
    assert "Going with Kestrel" in ds.ard_pick("kestrel") and set(s.picked) == {"kestrel"}


# -- one controlled interleaving per write: an old call is held at its slow step, a new search runs, the old call is released

def test_a_show_history_from_the_earlier_search_adds_no_evidence(s, monkeypatch):
    held = Held()

    def gather(home, maya, e):
        if e["id"] == "alder":
            held.wait()
        return buyer.Evidence(e["id"], card={"outcomes": {}})
    monkeypatch.setattr(buyer, "gather", gather)
    th, out = _in_thread(ds.ard_show_history)
    assert held.arrived.wait(10)
    _search(s, "alder", "kestrel")
    held.go.set()
    th.join(10)
    assert not th.is_alive() and screens.SEARCH_CHANGED in out[0], out
    assert s.evidence == {}  # nothing the old call fetched was kept in the new search


def test_an_assess_from_the_earlier_search_adds_and_restores_no_assessment(s, monkeypatch):
    held = Held()

    def assess(maya, ev, key_id, price, pack):
        if key_id == "k-alder":
            held.wait()
        return _assessment()
    monkeypatch.setattr(buyer, "assess", assess)
    th, out = _in_thread(ds.ard_assess)
    assert held.arrived.wait(10)
    _search(s, "kestrel")  # the new search drops Alder; the old call is still assessing it
    new = _assessment("NO")
    s.evidence["kestrel"] = buyer.Evidence("kestrel", card={"outcomes": {}})
    s.assessed["kestrel"] = new  # the new search's own assessment of Kestrel
    held.go.set()
    th.join(10)
    assert not th.is_alive() and screens.SEARCH_CHANGED in out[0], out
    assert s.assessed == {"kestrel": new}  # Alder was not restored and Kestrel's was not replaced
    assert ds.ard_pick("alder").startswith("REFUSED")


def test_a_pick_from_the_earlier_search_sets_no_pick(s, monkeypatch):
    held = Held()
    monkeypatch.setattr(buyer, "hosted_problem", lambda *a: held.wait())  # returns None once released
    th, out = _in_thread(ds.ard_pick, "kestrel", "Pick Kestrel Print.")
    assert held.arrived.wait(10)
    _search(s, "alder", "kestrel")
    held.go.set()
    th.join(10)
    assert not th.is_alive() and screens.SEARCH_CHANGED in out[0], out
    assert s.picked == {}
    monkeypatch.setattr(buyer, "hosted_problem", lambda *a: None)
    again = ds.ard_pay("kestrel")  # nothing to pay: the pick belonged to the old search
    assert again.startswith("REFUSED") and "No pick of Kestrel Print can be paid now" in again, again


def test_a_pick_from_the_earlier_search_deletes_no_pick_of_the_new_one(s, monkeypatch):
    held = Held()

    def hosted_problem(*a):
        held.wait()
        return "Kestrel's allowance is used up"  # the old pick's seller refuses: the old call pops its own pick
    monkeypatch.setattr(buyer, "hosted_problem", hosted_problem)
    th, out = _in_thread(ds.ard_pick, "kestrel")
    assert held.arrived.wait(10)
    _search(s, "alder", "kestrel")
    s.assessed["kestrel"] = _assessment()  # the new search assessed Kestrel and Maya picked it again, in her words
    s.picked["kestrel"] = "Pick Kestrel Print."
    held.go.set()
    th.join(10)
    assert not th.is_alive() and screens.SEARCH_CHANGED in out[0], out
    assert s.picked == {"kestrel": "Pick Kestrel Print."}  # the old call's pop did not delete the new pick


def test_an_older_search_cannot_overwrite_a_newer_one(s, monkeypatch):
    """Searches run one at a time: the second waits for the first, so the first never finishes after the second and the
    state at the end is the second's."""
    held, calls = Held(), []
    run = WatchedLock()
    monkeypatch.setattr(ds, "_search_run", run)

    def find(home, who):
        calls.append(len(calls))
        if len(calls) == 1:
            held.wait()
            return types.SimpleNamespace(entries=[_entry("alder")], registry=None, lines=[])
        return types.SimpleNamespace(entries=[_entry("kestrel")], registry=None, lines=[])
    monkeypatch.setattr(ds.finder, "find", find)
    first, _ = _in_thread(ds.ard_find_sellers, "first")
    assert held.arrived.wait(10)
    run.reached.clear()  # the first search holds the run lock; the next arrival is the second
    second, _ = _in_thread(ds.ard_find_sellers, "second")
    assert run.reached.wait(10)
    assert second.is_alive() and calls == [0]  # the second search has not begun: nothing of it can be overwritten
    held.go.set()
    first.join(10), second.join(10)
    assert not first.is_alive() and not second.is_alive()
    assert [e["id"] for e in s.entries] == ["kestrel"] and s.ask == "second"


def test_a_payment_held_at_its_lock_sends_and_pays_nothing_after_a_new_search(s, monkeypatch):
    sent = []

    def open_and_pay(home, maya, seller, key, chosen, adjudicator, rail, summary, ask, say, **kw):
        sent.append(seller)
        return None
    monkeypatch.setattr(buyer, "open_and_pay", open_and_pay)
    ds.ard_pick("kestrel")
    assert s.picked == {"kestrel": ""}
    s.pay_lock = WatchedLock()
    s.pay_lock.acquire()  # another step holds the payment lock, as a payment waiting for its delivery does
    try:
        th, out = _in_thread(ds.ard_pay, "kestrel")
        assert s.pay_lock.reached.wait(10)  # the payment is blocked at the lock
        _search(s, "alder", "kestrel")
    finally:
        s.pay_lock.release()
    th.join(10)
    assert not th.is_alive() and out[0].startswith("REFUSED") and screens.SEARCH_CHANGED in out[0], out
    assert sent == []


def test_a_payment_answered_after_a_new_search_sends_and_pays_nothing(s, monkeypatch):
    held, sent = Held(), []
    monkeypatch.setattr(ds, "gate_off", lambda: False)
    monkeypatch.setattr(ds, "dialog_answer", lambda *a: (held.wait(), "yes")[1])

    def open_and_pay(home, maya, seller, key, chosen, adjudicator, rail, summary, ask, say, **kw):
        assert ask(buyer.Question("Approve this payment", "text", "Pay", "Cancel")) == "yes"
        sent.append(seller)  # only after the yes: the offer is sent and the invoice paid
        return None
    monkeypatch.setattr(buyer, "open_and_pay", open_and_pay)
    ds.ard_pick("kestrel")
    th, out = _in_thread(ds.ard_pay, "kestrel")
    assert held.arrived.wait(10)
    _search(s, "alder", "kestrel")  # while the dialog is open the agent searches again
    held.go.set()
    th.join(10)
    assert not th.is_alive() and out[0].startswith("REFUSED") and screens.SEARCH_CHANGED in out[0], out
    assert sent == []


def test_a_payment_whose_pick_was_dropped_while_it_waited_pays_nothing(s, monkeypatch):
    """A payment queued at the lock holds the pick it read; an ard_pick of the same seller in the same search that drops
    the pick (the seller refuses it) leaves the queued payment nothing to pay, even if the seller recovers."""
    sent = []
    monkeypatch.setattr(buyer, "open_and_pay", lambda *a, **kw: sent.append(a[2]))
    ds.ard_pick("kestrel")
    s.pay_lock = WatchedLock()
    s.pay_lock.acquire()
    try:
        th, out = _in_thread(ds.ard_pay, "kestrel")
        assert s.pay_lock.reached.wait(10)
        monkeypatch.setattr(buyer, "hosted_problem", lambda *a: "Kestrel's allowance is used up")
        assert "REFUSED: Kestrel's allowance is used up" in ds.ard_pick("kestrel")  # drops the pick
        monkeypatch.setattr(buyer, "hosted_problem", lambda *a: None)  # and the seller is back
    finally:
        s.pay_lock.release()
    th.join(10)
    assert not th.is_alive() and "No pick of Kestrel Print can be paid now" in out[0] and sent == [], out


def test_her_dont_buy_after_a_new_search_is_still_told_as_her_answer(s, monkeypatch):
    """A new search while the dialog is open sends nothing on a yes; her no is recorded and told as it was, not
    replaced by the search line."""
    held, sent = Held(), []
    monkeypatch.setattr(ds, "gate_off", lambda: False)
    monkeypatch.setattr(ds, "dialog_answer", lambda *a: (held.wait(), ds.NO)[1])

    def open_and_pay(home, maya, seller, key, chosen, adjudicator, rail, summary, ask, say, **kw):
        assert ask(buyer.Question("Approve this payment", "text", "Pay", "Cancel")) == ds.NO
        return None
    monkeypatch.setattr(buyer, "open_and_pay", open_and_pay)
    ds.ard_pick("kestrel")
    th, out = _in_thread(ds.ard_pay, "kestrel")
    assert held.arrived.wait(10)
    _search(s, "alder", "kestrel")
    held.go.set()
    th.join(10)
    assert not th.is_alive() and "You chose Cancel, so the order was not placed" in out[0], out
    assert screens.SEARCH_CHANGED not in out[0]


def test_a_card_that_stops_checking_out_in_the_same_search_drops_its_assessment_and_pick(s, monkeypatch):
    """Maya's agent shows the history again before a second order, and Alder's card no longer verifies: the GO and the
    pick it had from the same search stand for nothing."""
    ds.ard_pick("alder")
    assert set(s.picked) == {"alder"}
    monkeypatch.setattr(buyer, "gather", lambda home, maya, e: buyer.Evidence(e["id"], card=None if e["id"] == "alder"
                                                                               else dict(CARD)))
    ds.ard_show_history()
    out = ds.ard_assess()
    assert "not assessed: no checked History card" in out, out
    assert set(s.assessed) == {"kestrel"} and s.picked == {}
    assert screens.REOPENED in ds.ard_pick("alder")
    assert "No pick of Alder Print Co. can be paid now" in ds.ard_pay("alder")


def test_an_assess_that_read_a_card_since_replaced_does_not_restore_its_assessment(s, monkeypatch):
    """Same search: an assess held at its slow step, then the card fails to check out and a second assess drops the
    seller's GO; the first, released, must not put the old GO back."""
    held = Held()
    old_ev = s.evidence["alder"]

    def assess(maya, ev, key_id, price, pack):
        if key_id == "k-alder" and ev is old_ev:
            held.wait()
        return _assessment()
    monkeypatch.setattr(buyer, "assess", assess)
    th, out = _in_thread(ds.ard_assess)
    assert held.arrived.wait(10)
    monkeypatch.setattr(buyer, "gather", lambda home, maya, e: buyer.Evidence(e["id"], card=None if e["id"] == "alder"
                                                                               else dict(CARD)))
    ds.ard_show_history()  # Alder's card no longer checks out
    assert "not assessed" in ds.ard_assess()  # drops Alder's GO from the search
    assert "alder" not in s.assessed
    held.go.set()
    th.join(10)
    assert not th.is_alive() and screens.SEARCH_CHANGED in out[0], out
    assert "alder" not in s.assessed and ds.ard_pick("alder").startswith("REFUSED")


def test_a_pick_that_cited_an_assessment_since_replaced_sets_no_pick(s, monkeypatch):
    held = Held()
    monkeypatch.setattr(buyer, "hosted_problem", lambda *a: held.wait())
    th, out = _in_thread(ds.ard_pick, "kestrel")
    assert held.arrived.wait(10)
    s.assessed["kestrel"] = _assessment("NO")  # same search: Kestrel reassessed since
    held.go.set()
    th.join(10)
    assert not th.is_alive() and screens.SEARCH_CHANGED in out[0], out
    assert s.picked == {}


def test_a_payment_queued_on_an_assessment_since_replaced_pays_nothing(s, monkeypatch):
    sent = []
    monkeypatch.setattr(buyer, "open_and_pay", lambda *a, **kw: sent.append(a[2]))
    ds.ard_pick("kestrel")
    s.pay_lock = WatchedLock()
    s.pay_lock.acquire()
    try:
        th, out = _in_thread(ds.ard_pay, "kestrel")
        assert s.pay_lock.reached.wait(10)
        s.assessed["kestrel"] = _assessment("NO")  # the pick stands but its GO was replaced
    finally:
        s.pay_lock.release()
    th.join(10)
    assert not th.is_alive() and "No pick of Kestrel Print can be paid now" in out[0] and sent == [], out


def test_a_yes_after_the_assessment_and_pick_were_cleared_in_the_same_search_sends_nothing(s, monkeypatch):
    held, sent = Held(), []
    monkeypatch.setattr(ds, "gate_off", lambda: False)
    monkeypatch.setattr(ds, "dialog_answer", lambda *a: (held.wait(), "yes")[1])

    def open_and_pay(home, maya, seller, key, chosen, adjudicator, rail, summary, ask, say, **kw):
        assert ask(buyer.Question("Approve this payment", "text", "Pay", "Cancel")) == "yes"
        sent.append(seller)
        return None
    monkeypatch.setattr(buyer, "open_and_pay", open_and_pay)
    ds.ard_pick("kestrel")
    th, out = _in_thread(ds.ard_pay, "kestrel")
    assert held.arrived.wait(10)
    s.assessed.pop("kestrel"), s.picked.pop("kestrel")  # a later step of the same search drops both while she answers
    held.go.set()
    th.join(10)
    assert not th.is_alive() and screens.SEARCH_CHANGED in out[0] and sent == [], out


def test_an_assess_that_read_a_failed_card_since_replaced_deletes_nothing(s, monkeypatch):
    """The failed reading is old: Alder's card was fetched again and assessed GO and picked since; the old call's
    deletion of Alder's assessment and pick must not run."""
    held, old_ev = Held(), s.evidence["alder"]
    s.evidence["alder"] = buyer.Evidence("alder", card=None)  # the card this assess call reads: failed
    import builtins
    orig_print = print

    def gated(*a, **kw):  # hold the call at Alder's not-assessed line, which is printed before the deletion
        if a and "not assessed: no checked History card" in str(a[0]):
            held.wait()
        return orig_print(*a, **kw)
    monkeypatch.setattr(builtins, "print", gated)
    th, out = _in_thread(ds.ard_assess)
    assert held.arrived.wait(10)
    s.evidence["alder"] = old_ev  # the card is fetched again, assessed and picked
    s.assessed["alder"] = _assessment()
    s.picked["alder"] = "Pick Alder Print Co."
    held.go.set()
    th.join(10)
    assert not th.is_alive() and screens.SEARCH_CHANGED in out[0], out
    assert "alder" in s.assessed and s.picked == {"alder": "Pick Alder Print Co."}


def test_a_late_hosted_refusal_deletes_no_newer_pick(s, monkeypatch):
    """An ard_pick held at its hosted check, then a newer pick of the same seller on a newer assessment in the same
    search: the late refusal must not delete the newer pick."""
    held = Held()

    def hosted_problem(*a):
        held.wait()
        return "Kestrel's allowance is used up"
    monkeypatch.setattr(buyer, "hosted_problem", hosted_problem)
    th, out = _in_thread(ds.ard_pick, "kestrel")
    assert held.arrived.wait(10)
    newer = _assessment()
    s.assessed["kestrel"] = newer
    s.picked["kestrel"] = "Pick Kestrel Print."
    held.go.set()
    th.join(10)
    assert not th.is_alive() and screens.SEARCH_CHANGED in out[0], out
    assert s.picked == {"kestrel": "Pick Kestrel Print."}
