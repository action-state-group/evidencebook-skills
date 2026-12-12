"""Maya's book is checkpointed on the cadence without a manual ``deal tick`` (evidencebook-skills#1207): the buyer's loop
polls the cadence while a deal step is recent, stops when idle, starts again on a payment, never holds her book or the
loop for a busy payment, and a slow or failing tick never stops it."""
import threading
import time

import pytest

ds = pytest.importorskip("desktop_server")
import flow  # noqa: E402
import party as pt  # noqa: E402


class Maya:
    def __init__(self, fail=False):
        self.ticks, self.fail = [], fail

    def tick(self, deadline=None):
        self.ticks.append(deadline)
        if self.fail:
            raise pt.Refused("capsulectl-deal tick did not finish in time")
        return {}


def session(maya):
    s = object.__new__(ds.Session)
    s.maya, s.active, s.ticked_at, s.pay_lock = maya, time.monotonic(), 0.0, threading.Lock()
    return s


def test_a_recent_deal_step_ticks_her_book_within_a_bounded_time():
    m = Maya()
    s = session(m)
    before = time.monotonic()
    s.tick()
    assert len(m.ticks) == 1 and m.ticks[0] <= time.monotonic() + ds.TICK_WAIT_S and m.ticks[0] > before


def test_the_cadence_is_polled_no_more_often_than_the_poll_interval():
    m = Maya()
    s = session(m)
    s.tick()
    s.tick()
    assert len(m.ticks) == 1
    s.ticked_at -= ds.TICK_POLL_S
    s.tick()
    assert len(m.ticks) == 2


def test_an_idle_window_stops_ticking_and_a_deal_step_starts_it_again():
    m = Maya()
    s = session(m)
    s.active -= flow.ROUTINE_TICKS_S + 1
    s.tick()
    assert m.ticks == []
    s.step()
    s.tick()
    assert len(m.ticks) == 1


def test_a_failed_tick_raises_to_the_loop_which_says_it_and_tries_again(monkeypatch):
    m = Maya(fail=True)
    s = session(m)
    with pytest.raises(pt.Refused):
        s.tick()  # _rulings catches it per step, logs it and goes on to the next step
    s.ticked_at -= ds.TICK_POLL_S
    m.fail = False
    s.tick()
    assert len(m.ticks) == 2


def test_the_tick_advances_while_a_payment_holds_the_lock_and_the_delivery_round_is_skipped(monkeypatch):
    m = Maya()
    s = session(m)
    picked = []
    monkeypatch.setattr(ds.buyer, "pick_up_deliveries", lambda *a, **k: picked.append(1))
    s.home, s.say = None, print
    with s.pay_lock:
        s.tick()
        t = threading.Thread(target=s._deliveries)
        t.start()
        t.join(timeout=2)
        assert not t.is_alive() and picked == [] and len(m.ticks) == 1
    s._deliveries()
    assert picked == [1] and not s.pay_lock.locked()


def test_a_slow_tick_is_over_by_its_deadline_through_the_timed_path():
    """Party.tick(deadline) goes through run_by, which gives up waiting for the book's lock at the deadline."""
    p = object.__new__(pt.Party)
    p._lock = threading.Lock()
    p.run = lambda *a: pytest.fail("the unbounded run was used")
    p._fed = lambda tick, kind: tick
    p._lock.acquire()  # a payment holds her book
    t0 = time.monotonic()
    with pytest.raises(pt.Refused):
        p.tick(time.monotonic() + 0.2)
    assert time.monotonic() - t0 < 2
