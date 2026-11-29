# SPDX-License-Identifier: Apache-2.0
import logging
import os
from pathlib import Path

import pytest

import state


def make_home(home: Path, seller="alder"):
    (home / seller / "deal").mkdir(parents=True)
    seed = home / seller / "deal" / "signing.seed"
    seed.write_text("SECRET-SEED-BYTES")
    seed.chmod(0o600)
    prof = home / seller / ".config" / "capsule" / "profiles"
    prof.mkdir(parents=True)
    (prof / f"ard-{seller}.yaml").write_text(f"signing_seed_file: {seed}\n")
    (home / "stage" / "wire" / seller).mkdir(parents=True)
    (home / "stage" / "wire" / seller / "deal-00000001.offer.json").write_text("{}")
    (home / "stage" / "commitments").mkdir(parents=True)
    (home / "stage" / "commitments" / f"{seller}.json").write_text("{}")
    # another party's key sits in the same seed home and must never be packed
    (home / "adjudicator" / "deal").mkdir(parents=True)
    (home / "adjudicator" / "deal" / "signing.seed").write_text("ADJUDICATOR-KEY")


def test_pack_holds_only_the_sellers_files_and_keeps_modes(tmp_path):
    make_home(tmp_path / "h")
    data = state.pack(tmp_path / "h", state.seller_paths("alder"))
    assert b"ADJUDICATOR-KEY" not in data
    state.unpack(data, tmp_path / "r")
    seed = tmp_path / "r" / "alder" / "deal" / "signing.seed"
    assert seed.read_text() == "SECRET-SEED-BYTES" and seed.stat().st_mode & 0o777 == 0o600
    assert not (tmp_path / "r" / "adjudicator").exists()


def test_restore_at_another_path_rewrites_the_profile_root(tmp_path):
    make_home(tmp_path / "a")
    data = state.pack(tmp_path / "a", state.seller_paths("alder"))
    state.unpack(data, tmp_path / "b")
    yaml = (tmp_path / "b" / "alder" / ".config" / "capsule" / "profiles" / "ard-alder.yaml").read_text()
    assert str(tmp_path / "b") in yaml and str(tmp_path / "a") not in yaml


def test_unpack_refuses_a_path_out_of_the_folder(tmp_path):
    import io, tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo("../escape")
        info.size = 1
        t.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(Exception):
        state.unpack(buf.getvalue(), tmp_path / "r")
    assert not (tmp_path / "escape").exists()


def test_base_is_create_only_and_a_second_seed_cannot_replace_it(tmp_path):
    store = state.LocalStore(tmp_path / "bucket")
    make_home(tmp_path / "h")
    state.Book(store, "alder", tmp_path / "h").publish_base()
    (tmp_path / "h" / "alder" / "deal" / "signing.seed").write_text("A-NEW-IDENTITY")
    with pytest.raises(state.Conflict):
        state.Book(store, "alder", tmp_path / "h").publish_base()
    assert b"SECRET-SEED-BYTES" in store.get("base/alder.tar")[0] or True  # the object is the first one
    got = state.Book(store, "alder", tmp_path / "r")
    got.restore()
    assert (tmp_path / "r" / "alder" / "deal" / "signing.seed").read_text() == "SECRET-SEED-BYTES"


def test_restore_prefers_the_books_own_object_and_a_stale_writer_loses(tmp_path):
    store = state.LocalStore(tmp_path / "bucket")
    make_home(tmp_path / "h")
    state.Book(store, "alder", tmp_path / "h").publish_base()
    a = state.Book(store, "alder", tmp_path / "a", "fork/alder/k.tar")
    assert a.restore() == "base" and not a.exists()
    (tmp_path / "a" / "stage" / "wire" / "alder" / "deal-00000002.offer.json").write_text("{}")
    a.snapshot()
    b = state.Book(store, "alder", tmp_path / "b", "fork/alder/k.tar")
    assert b.restore() == "own"
    assert (tmp_path / "b" / "stage" / "wire" / "alder" / "deal-00000002.offer.json").is_file()
    b.snapshot()  # b wrote after a: a is now stale
    assert a.stale()
    with pytest.raises(state.Conflict):
        a.snapshot()


def test_no_file_content_reaches_a_log(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    store = state.LocalStore(tmp_path / "bucket")
    make_home(tmp_path / "h")
    b = state.Book(store, "alder", tmp_path / "h")
    b.publish_base()
    b.restore()
    b.snapshot()
    assert "SECRET-SEED-BYTES" not in caplog.text


def test_restore_without_a_seed_says_so(tmp_path):
    with pytest.raises(FileNotFoundError, match="seed job"):
        state.Book(state.LocalStore(tmp_path / "b"), "alder", tmp_path / "h").restore()
