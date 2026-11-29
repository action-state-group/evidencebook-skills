# SPDX-License-Identifier: Apache-2.0
import threading
import time
from pathlib import Path

import pytest

import books as bk
import state
from test_state import make_home

K1, K2, K3 = "a" * 64, "b" * 64, "c" * 64


class FakeAgent:
    def __init__(self, home: Path):
        self.home, self.rounds, self.closed = home, 0, False

    def round(self):
        self.rounds += 1

    def close(self):
        self.closed = True


def provider(tmp_path, store=None, **kw):
    store = store or state.LocalStore(tmp_path / "bucket")
    if store.get("base/alder.tar") is None:
        make_home(tmp_path / "seed")
        state.Book(store, "alder", tmp_path / "seed").publish_base()
    root = kw.pop("root", tmp_path / "inst1")
    return bk.BookProvider(store, "alder", root, FakeAgent, **kw), store


def write_deal(home: Path, deal: str):
    def work(h):
        (h / "stage" / "wire" / "alder" / f"{deal}.offer.json").write_text("{}")
    return work


def has(p, key, deal):
    e = p._loaded[key]
    return (e.book.home / "stage" / "wire" / "alder" / f"{deal}.offer.json").is_file()


def test_two_guests_have_separate_books(tmp_path):
    p, store = provider(tmp_path)
    p.serve(K1, True, write_deal(None, "deal-00000001"))
    p.serve(K2, True, write_deal(None, "deal-00000002"))
    assert has(p, K1, "deal-00000001") and not has(p, K1, "deal-00000002")
    assert has(p, K2, "deal-00000002") and not has(p, K2, "deal-00000001")
    assert store.get(f"fork/alder/{K1}.tar") and store.get(f"fork/alder/{K2}.tar")
    assert store.get("base/alder.tar")[1] == 1  # the base is never rewritten


def test_a_key_without_a_book_makes_none_unless_it_binds(tmp_path):
    p, store = provider(tmp_path)
    with pytest.raises(bk.NoBook):
        p.serve(K1, False, lambda h: None)
    assert store.get(f"fork/alder/{K1}.tar") is None


def test_state_survives_a_restart_between_handoffs(tmp_path):
    p, store = provider(tmp_path)
    p.serve(K1, True, write_deal(None, "deal-00000001"))
    p2, _ = provider(tmp_path, store, root=tmp_path / "inst2")  # a new instance: nothing loaded
    p2.serve(K1, False, lambda h: None)
    assert has(p2, K1, "deal-00000001")


def test_nothing_is_snapshotted_when_nothing_changed(tmp_path):
    p, store = provider(tmp_path)
    p.serve(K1, True, write_deal(None, "deal-00000001"))
    g = store.generation(f"fork/alder/{K1}.tar")
    p.serve(K1, False, lambda h: None)
    assert store.generation(f"fork/alder/{K1}.tar") == g


def test_a_losing_instance_answers_unavailable_and_reloads(tmp_path):
    store = state.LocalStore(tmp_path / "bucket")
    a, _ = provider(tmp_path, store, root=tmp_path / "A")
    b, _ = provider(tmp_path, store, root=tmp_path / "B")
    a.serve(K1, True, write_deal(None, "deal-00000001"))
    b.serve(K1, False, lambda h: None)  # B loads generation 1
    a.serve(K1, False, write_deal(None, "deal-00000002"))  # A writes generation 2
    # B's next request first sees the object changed and reloads, so it serves A's state, never a stale one
    b.serve(K1, False, lambda h: None)
    assert has(b, K1, "deal-00000002")
    # a write racing past the stale check loses at the snapshot: nothing is acknowledged
    e = b._loaded[K1]
    a.serve(K1, False, write_deal(None, "deal-00000003"))
    orig = e.book.stale
    e.book.stale = lambda: False  # B believes it is current
    with pytest.raises(bk.Unavailable):
        b.serve(K1, False, write_deal(None, "deal-00000004"))
    e.book.stale = orig
    assert has(b, K1, "deal-00000003") and not has(b, K1, "deal-00000004")  # reloaded, B's write discarded


def test_eviction_is_lossless_and_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(bk, "MAX_LOADED", 2)
    t = [0.0]
    p, store = provider(tmp_path, clock=lambda: t[0])
    p.serve(K1, True, write_deal(None, "deal-00000001"))
    t[0] = 1
    p.serve(K2, True, write_deal(None, "deal-00000002"))
    with pytest.raises(bk.Busy):  # nobody has been idle for EVICT_IDLE_S yet
        p.serve(K3, True, write_deal(None, "deal-00000003"))
    t[0] = 1000
    p.serve(K3, True, write_deal(None, "deal-00000003"))
    assert K1 not in p._loaded and len(p._loaded) == 2
    p.serve(K1, False, lambda h: None)  # K1 comes back from the bucket with its deal
    assert has(p, K1, "deal-00000001")


def test_new_book_gate_refuses_a_new_guest_but_not_a_returning_one(tmp_path):
    allowed = [True]
    p, _ = provider(tmp_path, new_book_allowed=lambda addr: allowed[0])
    p.serve(K1, True, write_deal(None, "deal-00000001"))
    allowed[0] = False
    with pytest.raises(bk.Busy):
        p.serve(K2, True, write_deal(None, "deal-00000002"))
    p.serve(K1, True, write_deal(None, "deal-00000005"))  # K1 has a book: not a new one


def test_a_busy_book_answers_busy(tmp_path, monkeypatch):
    monkeypatch.setattr(bk, "LOCK_WAIT_S", 0.05)
    p, _ = provider(tmp_path)
    p.serve(K1, True, write_deal(None, "deal-00000001"))
    started, release = threading.Event(), threading.Event()

    def slow(h):
        started.set()
        release.wait(5)
    t = threading.Thread(target=lambda: p.serve(K1, False, slow))
    t.start()
    started.wait(5)
    with pytest.raises(bk.Busy):
        p.serve(K1, False, lambda h: None)
    release.set()
    t.join()


def test_a_stalled_round_wedges_the_instance(tmp_path, monkeypatch):
    monkeypatch.setattr(bk, "ROUND_JOIN_S", 0.05)
    stopped = []
    p, _ = provider(tmp_path, on_wedged=lambda: stopped.append(1))
    p.serve(K1, True, write_deal(None, "deal-00000001"))
    release = threading.Event()
    p._loaded[K1].agent.round = lambda: release.wait(5)
    with pytest.raises(bk.Wedged):
        p.serve(K1, False, lambda h: None)
    assert stopped == [1]
    with pytest.raises(bk.Unavailable):
        p.serve(K2, True, write_deal(None, "deal-00000002"))  # a wedged instance serves nothing
    release.set()


def test_two_first_calls_for_one_new_key_make_one_book(tmp_path):
    p, store = provider(tmp_path)
    errs = []

    def go(deal):
        try:
            p.serve(K1, True, write_deal(None, deal))
        except Exception as exc:  # noqa: BLE001
            errs.append(exc)
    ts = [threading.Thread(target=go, args=(f"deal-0000000{i}",)) for i in (1, 2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and has(p, K1, "deal-00000001") and has(p, K1, "deal-00000002")
    assert len(p._loaded) == 1


def test_polling_does_not_grow_the_book(tmp_path):
    p, store = provider(tmp_path)
    p.serve(K1, True, write_deal(None, "deal-00000001"))
    home = p._loaded[K1].book.home
    tmp = home / "alder" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    old = tmp / "x-card-shared.json"
    old.write_text("{}")
    import os
    os.utime(old, (1, 1))
    g = store.generation(f"fork/alder/{K1}.tar")
    for _ in range(5):
        (tmp / f"{time.time_ns()}-card-shared.json").write_text("{}")  # what each publication leaves
        p.serve(K1, False, lambda h: None)
    assert not old.exists()  # an old bundle is deleted
    assert store.generation(f"fork/alder/{K1}.tar") == g  # and tmp churn alone is not a state change


def test_shared_mode_gives_every_key_one_book(tmp_path):
    p, store = provider(tmp_path, mode="shared")
    p.serve(K1, True, write_deal(None, "deal-00000001"))
    p.serve(K2, False, write_deal(None, "deal-00000002"))
    assert len(p._loaded) == 1 and store.get("live/alder.tar")
    assert has(p, "shared", "deal-00000001") and has(p, "shared", "deal-00000002")


def test_the_mode_is_validated(tmp_path):
    with pytest.raises(ValueError):
        provider(tmp_path, mode="both")
