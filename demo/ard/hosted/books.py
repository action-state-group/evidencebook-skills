# SPDX-License-Identifier: Apache-2.0
"""One request at one guest's book (DESIGN.md 3): the lock, the load, the work, the snapshot, then the answer.

``BookProvider`` is the seam between the two designs Sherlock2 ruled on: ``fork`` (default) gives each guest their own book,
``shared`` gives every guest the seller's one book. Both run the same request path, so the limits, the snapshot and the
round are written once. Nothing leaves a request before its state is committed to the bucket, and nothing runs after the
response (Cloud Run gives a container no CPU then)."""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol, TypeVar

import state

T = TypeVar("T")
KEY_ID = re.compile(r"[0-9a-f]{64}")
LOCK_WAIT_S = 30
REQUEST_S = 100  # one deadline for the whole request (lock, load, work, round, commit); the HTTP timeout is 120 s
ROUND_JOIN_S = 100
MAX_LOADED = 20
#: A book's snapshot may not exceed this many bytes (the container's disk is memory; set from the measured seed, DESIGN.md 7b)
MAX_BOOK_BYTES = 16 << 20
PACKING = threading.BoundedSemaphore(2)  # snapshots built at once: each holds a whole tar in memory
EVICT_IDLE_S = 300
TMP_MAX_AGE_S = 600


class Busy(Exception):
    """Nothing wrong: try again soon (the buyer retries ``REFUSED: busy``)."""


class NoBook(Exception):
    """This key has no book and the call does not make one."""


class Unavailable(Exception):
    """Another instance wrote the book first: this instance reloads and answers 503; nothing was acknowledged."""


class Agent(Protocol):
    def round(self) -> None: ...
    def close(self) -> None: ...


@dataclass
class Loaded:
    """A book registered on this instance. ``agent`` is None until the request that holds its lock has loaded it; ``pins``
    counts the requests that hold or wait for it (eviction never takes a pinned book)."""
    book: state.Book
    agent: Agent | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)
    used: float = 0.0
    pins: int = 0


def fingerprint(home: Path, rels: list[str]) -> str:
    """What the book's files are now: any write, in any of them, changes it (a snapshot is taken only then)."""
    h = hashlib.sha256()
    for rel in rels:
        root = home / rel
        for f in sorted([root] if root.is_file() else root.rglob("*") if root.is_dir() else []):
            if f.is_file() and "tmp" not in f.relative_to(home).parts:
                st = f.stat()
                h.update(f"{f.relative_to(home)}:{st.st_size}:{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


#: What ``Party.card_bundle`` writes at each publication (``<12 hex>-card-shared.json``, ``<12 hex>-card.json``): the only
#: files in ``tmp/`` that nothing refers to later. Every other file there is a verb's output that a step marker names.
DISPOSABLE = re.compile(r"[0-9a-f]{12}-card(-shared)?\.json")


def clean_tmp(home: Path, rels: list[str], now: float | None = None) -> None:
    """Delete disposable card bundles in each party's ``tmp/`` older than :data:`TMP_MAX_AGE_S`, so polling cannot grow a
    book (a bundle is made at each publication). Nothing else in ``tmp/`` is touched: the step markers point at it."""
    now = time.time() if now is None else now
    for rel in rels:
        t = home / rel / "tmp"
        if t.is_dir():
            for f in t.iterdir():
                if f.is_file() and DISPOSABLE.fullmatch(f.name) and now - f.stat().st_mtime > TMP_MAX_AGE_S:
                    f.unlink(missing_ok=True)


class BookProvider:
    """Which book a signing key reaches: its own (``mode="fork"``) or the seller's one (``mode="shared"``)."""

    def __init__(self, store: state.ObjectStore, seller: str, root: Path, make_agent: Callable[[Path], Agent],
                 mode: str = "fork", clock: Callable[[], float] = time.monotonic,
                 new_book_allowed: Callable[[str], bool] = lambda _addr: True,
                 on_wedged: Callable[[], None] = lambda: threading.Timer(1.0, os._exit, (3,)).start()):
        if mode not in ("fork", "shared"):
            raise ValueError(f"ARD_HOSTED_BOOK is fork or shared, not {mode!r}")
        self.store, self.seller, self.root, self.make_agent, self.mode = store, seller, Path(root), make_agent, mode
        self.clock, self.new_book_allowed, self.on_wedged = clock, new_book_allowed, on_wedged
        self._loaded: dict[str, Loaded] = {}
        self._mu = threading.Lock()
        self.wedged = False

    def _name(self, key: str) -> str:
        return "shared" if self.mode == "shared" else key

    def _obj(self, key: str) -> str:
        return f"live/{self.seller}.tar" if self.mode == "shared" else f"fork/{self.seller}/{key}.tar"

    def _pin(self, key: str) -> tuple[str, Loaded]:
        """Register (never load) the book for ``key`` and pin it, under the provider lock and in constant time. A book
        that would be the 21st evicts the least recently used idle one (never a pinned one) or answers busy."""
        name = self._name(key)
        with self._mu:
            e = self._loaded.get(name)
            if e is None:
                if len(self._loaded) >= MAX_LOADED:
                    self._evict()
                e = self._loaded[name] = Loaded(state.Book(self.store, self.seller, self.root / "books" / name, self._obj(key)))
                e.used = self.clock()
            e.pins += 1
            return name, e

    def _unpin(self, name: str, e: Loaded, drop: bool = False) -> None:
        with self._mu:
            e.pins -= 1
            if drop and e.pins == 0 and self._loaded.get(name) is e:
                del self._loaded[name]

    def _evict(self) -> None:
        """Drop the least recently used book idle for :data:`EVICT_IDLE_S` and unpinned (lossless: its state is in the
        bucket). Called with the provider lock held."""
        now = self.clock()
        idle = [(n, e) for n, e in self._loaded.items() if e.pins == 0 and now - e.used >= EVICT_IDLE_S]
        if not idle:
            raise Busy("busy, this seller is serving its most guests; try again in a few minutes")
        name, e = min(idle, key=lambda p: p[1].used)
        del self._loaded[name]
        if e.agent is not None:
            e.agent.close()
        state.wipe(e.book.home, e.book.rels)

    def serve(self, key: str, binding: bool, work: Callable[[Path], T], address: str = "") -> T:
        """Run ``work(book home)`` and one round of the book's agent, snapshot if anything changed, then return. The whole
        request has one deadline; any failure after the book was touched reloads it from the bucket, so a request never
        sees state that was not committed."""
        if self.wedged:
            raise Unavailable("this instance is stopping")
        deadline = self.clock() + REQUEST_S
        name, e = self._pin(key)
        drop = False
        try:
            if not e.lock.acquire(timeout=min(LOCK_WAIT_S, REQUEST_S)):
                raise Busy("busy")
            try:
                e.used = self.clock()
                try:
                    return self._locked(key, binding, work, address, e, deadline)
                except NoBook:
                    drop = e.agent is None
                    raise
                except BaseException:
                    if e.agent is not None:  # state may be partly changed in memory or on disk: reload what is committed
                        e.agent.close()
                        e.agent = None
                    state.wipe(e.book.home, e.book.rels)
                    raise
            finally:
                e.lock.release()
        finally:
            self._unpin(name, e, drop)

    def _locked(self, key, binding, work, address, e: Loaded, deadline: float):
        book = e.book
        if e.agent is not None and book.stale():
            expired = not book.exists() and book.gen != 0  # the object was deleted (a session that expired)
            if expired and not binding:
                e.agent.close()
                e.agent = None
                state.wipe(book.home, book.rels)
                raise NoBook(key)
            if e.agent is not None:  # another instance wrote since: reload before answering anything from this one
                e.agent.close()
                e.agent = None
        if e.agent is None:
            made = not book.exists()
            if made and not binding:
                raise NoBook(key)
            if made and not self.new_book_allowed(address):
                raise Busy("this seller is not taking new guests today; try again tomorrow")
            book.restore()
            e.agent = self.make_agent(book.home)
        before = fingerprint(book.home, book.rels)
        out = work(book.home)
        self._round(e, deadline)
        clean_tmp(book.home, book.rels)
        if fingerprint(book.home, book.rels) != before or not book.exists():
            with PACKING:
                try:
                    book.snapshot(MAX_BOOK_BYTES)
                except state.Conflict:
                    raise Unavailable("another instance wrote this book first") from None
        return out

    def _round(self, e: Loaded, deadline: float) -> None:
        t = threading.Thread(target=e.agent.round, daemon=True)
        t.start()
        t.join(max(1.0, min(ROUND_JOIN_S, deadline - self.clock())))
        if t.is_alive():
            self.wedged = True  # every later request answers 503; the exit comes a second after this one is answered
            self.on_wedged()
            raise Unavailable("a round did not finish; this instance is stopping")
