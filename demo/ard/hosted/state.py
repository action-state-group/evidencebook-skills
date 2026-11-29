# SPDX-License-Identifier: Apache-2.0
"""A hosted seller's state: its capsulectl-deal profile directory (key and book) kept as tar objects in a private bucket.

``base/<seller>.tar`` is the seed (key and sample history), written once, create-only. ``live/<seller>.tar`` is the book as
guests have changed it, replaced after each round that changed it, with a generation-match precondition on the generation
this instance loaded (:class:`Conflict` when another writer got there first). Boot restores ``live`` if it exists, else
``base``. Nothing here prints or logs a byte of a file: only object names, sizes and generations.

A capsulectl profile names its own absolute paths (``<dir>/deal/signing.seed`` in the profile yaml, found by the relocation
test, DESIGN.md 7b), so :func:`pack` records the root it was packed at and :func:`unpack` rewrites that root in the profile
files; a restore at the same path rewrites nothing."""
from __future__ import annotations

import io
import json
import os
import tarfile
import threading
from pathlib import Path
from typing import Protocol

ROOT_NOTE = ".packed-root"


class Conflict(Exception):
    """The object changed since this instance read it (or exists, for a create-only write)."""


class ObjectStore(Protocol):
    def get(self, name: str) -> tuple[bytes, int] | None: ...
    def put(self, name: str, data: bytes, if_generation_match: int) -> int: ...


class LocalStore:
    """A directory standing in for the bucket (tests, and a laptop dry run): the same generation semantics."""

    def __init__(self, root: Path):
        self.root, self._lock = Path(root), threading.Lock()
        self.root.mkdir(parents=True, exist_ok=True)

    def _gen(self, name: str) -> int:
        g = self.root / (name.replace("/", "__") + ".gen")
        return int(g.read_text()) if g.is_file() else 0

    def get(self, name: str):
        f = self.root / name.replace("/", "__")
        return (f.read_bytes(), self._gen(name)) if f.is_file() else None

    def put(self, name: str, data: bytes, if_generation_match: int) -> int:
        with self._lock:
            if self._gen(name) != if_generation_match:
                raise Conflict(name)
            gen = self._gen(name) + 1
            (self.root / name.replace("/", "__")).write_bytes(data)
            (self.root / (name.replace("/", "__") + ".gen")).write_text(str(gen))
            return gen


class GcsStore:
    """The private bucket (``google-cloud-storage``, imported on first use: the image has it, the tests do not)."""

    def __init__(self, bucket: str):
        from google.cloud import storage

        self.bucket = storage.Client().bucket(bucket)

    def get(self, name: str):
        blob = self.bucket.get_blob(name)
        return (blob.download_as_bytes(), blob.generation) if blob is not None else None

    def put(self, name: str, data: bytes, if_generation_match: int) -> int:
        from google.api_core.exceptions import PreconditionFailed

        blob = self.bucket.blob(name)
        try:
            blob.upload_from_string(data, content_type="application/x-tar", if_generation_match=if_generation_match)
        except PreconditionFailed:
            raise Conflict(name) from None
        return blob.generation


def pack(directory: Path) -> bytes:
    """The directory as a tar (modes kept: a signing seed is 0600 and capsulectl refuses it otherwise)."""
    directory = Path(directory).resolve()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        t.add(directory, arcname=".", filter=lambda i: None if i.name.endswith(ROOT_NOTE) else i)
        note = str(directory).encode()
        info = tarfile.TarInfo(ROOT_NOTE)
        info.size, info.mode = len(note), 0o600
        t.addfile(info, io.BytesIO(note))
    return buf.getvalue()


def unpack(data: bytes, directory: Path) -> None:
    """Restore ``data`` into the empty ``directory``, rewriting the packed root in the profile files when it differs."""
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        t.extractall(directory, filter="data")  # refuses links and paths out of the folder
    note = directory / ROOT_NOTE
    old = note.read_text() if note.is_file() else str(directory)
    note.unlink(missing_ok=True)
    if old != str(directory):
        for f in (directory / ".config").rglob("*.yaml"):
            f.write_text(f.read_text().replace(old, str(directory)))


class Book:
    """One seller's directory and the generation of ``live`` it was loaded from."""

    def __init__(self, store: ObjectStore, seller: str, directory: Path):
        self.store, self.seller, self.dir, self.gen = store, seller, Path(directory), 0

    @property
    def live(self) -> str:
        return f"live/{self.seller}.tar"

    @property
    def base(self) -> str:
        return f"base/{self.seller}.tar"

    def restore(self) -> str:
        """Load ``live`` if there is one, else ``base``; returns which. Refuses when there is neither (the seed job has not run)."""
        got = self.store.get(self.live)
        which = "live"
        if got is None:
            got, which = self.store.get(self.base), "base"
        if got is None:
            raise FileNotFoundError(f"no {self.base}: run the seed job first")
        data, gen = got
        unpack(data, self.dir)
        self.gen = gen if which == "live" else 0
        return which

    def snapshot(self) -> int:
        """Write ``live`` from the directory; raises :class:`Conflict` if another instance wrote since this one loaded."""
        self.gen = self.store.put(self.live, pack(self.dir), self.gen)
        return self.gen

    def publish_base(self) -> None:
        """The seed's write: create-only, so a repeated or concurrent seed can never replace a seller's identity."""
        self.store.put(self.base, pack(self.dir), 0)

    def reset(self) -> None:
        """Replace ``live`` with ``base`` (key unchanged) and reload the directory from it."""
        got = self.store.get(self.base)
        if got is None:
            raise FileNotFoundError(f"no {self.base}")
        cur = self.store.get(self.live)
        self.gen = self.store.put(self.live, got[0], cur[1] if cur else 0)
        for p in sorted(self.dir.rglob("*"), reverse=True):
            p.unlink() if p.is_file() or p.is_symlink() else p.rmdir()
        unpack(got[0], self.dir)
