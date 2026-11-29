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
ROUND_JOIN_S = 100
MAX_LOADED = 20
EVICT_IDLE_S = 300
TMP_MAX_AGE_S = 600


class Busy(Exception):
    """Nothing wrong: try again soon (the buyer retries ``REFUSED: busy``)."""


class NoBook(Exception):
    """This key has no book and the call does not make one."""


class Unavailable(Exception):
    """Another instance wrote the book first: this instance reloads and answers 503; nothing was acknowledged."""


class Wedged(Exception):
    """A round did not finish in time: the instance must stop (the next one restores from the bucket)."""


class Agent(Protocol):
    def round(self) -> None: ...
    def close(self) -> None: ...


@dataclass
class Loaded:
    book: state.Book
    agent: Agent
    lock: threading.Lock = field(default_factory=threading.Lock)
    used: float = 0.0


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


def clean_tmp(home: Path, rels: list[str], now: float | None = None) -> None:
    """Delete disposable card bundles in each party's ``tmp/`` older than :data:`TMP_MAX_AGE_S`, so polling cannot grow a
    book (a bundle is made at each publication). The step markers do not live there."""
    now = time.time() if now is None else now
    for rel in rels:
        t = home / rel / "tmp"
        if t.is_dir():
            for f in t.iterdir():
                if f.is_file() and now - f.stat().st_mtime > TMP_MAX_AGE_S:
                    f.unlink(missing_ok=True)


class BookProvider:
    """Which book a signing key reaches: its own (``mode="fork"``) or the seller's one (``mode="shared"``)."""

    def __init__(self, store: state.ObjectStore, seller: str, root: Path, make_agent: Callable[[Path], Agent],
                 mode: str = "fork", clock: Callable[[], float] = time.monotonic,
                 new_book_allowed: Callable[[str], bool] = lambda _addr: True,
                 on_wedged: Callable[[], None] = lambda: os._exit(3)):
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

    def _entry(self, key: str, binding: bool, address: str) -> Loaded:
        """The book for ``key`` on this instance, loaded or made now. ``MAX_LOADED`` bounds what an instance holds."""
        name = self._name(key)
        with self._mu:
            e = self._loaded.get(name)
            if e is None:
                book = state.Book(self.store, self.seller, self.root / "books" / name, self._obj(key))
                made = not book.exists()
                if made and not binding:
                    raise NoBook(key)
                if made and not self.new_book_allowed(address):
                    raise Busy("this seller is not taking new guests right now; try again later")
                if len(self._loaded) >= MAX_LOADED:
                    self._evict()
                book.restore()
                e = self._loaded[name] = Loaded(book, self.make_agent(book.home))
            return e

    def _evict(self) -> None:
        """Drop the least recently used book idle for :data:`EVICT_IDLE_S` (lossless: its state is in the bucket)."""
        now = self.clock()
        idle = [(n, e) for n, e in self._loaded.items() if now - e.used >= EVICT_IDLE_S and not e.lock.locked()]
        if not idle:
            raise Busy("this seller is serving its most guests; try again in a few minutes")
        name, e = min(idle, key=lambda p: p[1].used)
        del self._loaded[name]
        e.agent.close()
        state.wipe(e.book.home, e.book.rels)

    def serve(self, key: str, binding: bool, work: Callable[[Path], T], address: str = "") -> T:
        """Run ``work(book home)`` and one round of the book's agent, snapshot if anything changed, then return."""
        if self.wedged:
            raise Unavailable("this instance is stopping")
        e = self._entry(key, binding, address)
        if not e.lock.acquire(timeout=LOCK_WAIT_S):
            raise Busy("busy")
        try:
            e.used = self.clock()
            if e.book.stale():  # another instance wrote since: reload before answering anything from this one
                e.book.restore()
            before = fingerprint(e.book.home, e.book.rels)
            out = work(e.book.home)
            self._round(e)
            clean_tmp(e.book.home, e.book.rels)
            if fingerprint(e.book.home, e.book.rels) != before or not e.book.exists():
                try:
                    e.book.snapshot()
                except state.Conflict:
                    e.book.restore()
                    raise Unavailable("another instance wrote this book first") from None
            return out
        finally:
            e.lock.release()

    def _round(self, e: Loaded) -> None:
        t = threading.Thread(target=e.agent.round, daemon=True)
        t.start()
        t.join(ROUND_JOIN_S)
        if t.is_alive():
            self.wedged = True
            self.on_wedged()
            raise Wedged("a round did not finish")
