# SPDX-License-Identifier: Apache-2.0
"""The hosted path's seed makes only Maya's profile; the on-your-Mac seed is unchanged (evidencebook-skills#566)."""
import os
import re

import pytest


@pytest.mark.parametrize("flags, called", [([], "seed"), (["--hosted"], "seed_hosted")])
def test_demo_seed_runs_the_full_seed_and_with_hosted_only_mayas_profile(monkeypatch, tmp_path, flags, called):
    import demo
    calls = []
    monkeypatch.setattr(demo.seeding, "seed", lambda home: calls.append(("seed", home)))
    monkeypatch.setattr(demo.seeding, "seed_hosted", lambda home: calls.append(("seed_hosted", home)))
    monkeypatch.setenv("ARD_HOME", str(tmp_path))
    assert demo.main(["seed", *flags]) == 0
    assert calls == [(called, tmp_path)]


@pytest.mark.skipif(not os.environ.get("CAPSULECTL_DEAL"), reason="CAPSULECTL_DEAL names capsulectl-deal")
def test_the_hosted_seed_makes_maya_only_and_a_second_run_changes_nothing(tmp_path, monkeypatch):
    import party as pt
    import seed
    from cast import BUYER, HELD_FROM

    monkeypatch.setenv("ARD_WITNESS", "off")  # no witness on CI's runner: the profile is the same either way
    said = []
    seed.seed_hosted(tmp_path, say=said.append)
    # only Maya's folder: no seller, sample buyer or adjudicator profile, no sample deals and no sample-held-from
    assert sorted(p.name for p in tmp_path.iterdir()) == [BUYER]
    assert not (tmp_path / HELD_FROM).exists()
    assert pt.Party(tmp_path, BUYER).exists
    assert said and said[0].startswith("Maya's profile is made")
    key = pt.Party(tmp_path, BUYER).key_id
    seed.seed_hosted(tmp_path, say=said.append)  # again: the same profile, nothing more
    assert sorted(p.name for p in tmp_path.iterdir()) == [BUYER] and pt.Party(tmp_path, BUYER).key_id == key


@pytest.mark.parametrize("flags, says", [([], "no sample history yet: run `python demo.py seed` first"),
                                         (["--hosted"], "no profile for Maya yet: run `python demo.py seed --hosted` first")])
def test_an_unseeded_run_names_the_seed_of_its_own_path(monkeypatch, capsys, tmp_path, flags, says):
    import demo
    monkeypatch.setattr(demo.packs, "engine", lambda: None)
    monkeypatch.setattr(demo.packs, "skills_checkout", lambda: None)
    monkeypatch.setenv("ARD_HOME", str(tmp_path))  # empty: no profile for Maya
    monkeypatch.setenv("ARD_SELLERS", "local")  # cmd_run sets it for --hosted: setenv first so the test restores it
    assert demo.main(["run", *flags]) == 2
    assert capsys.readouterr().out.strip() == says


@pytest.mark.parametrize("flags, says", [([], "`demo.py seed` to start over"), (["--hosted"], "`demo.py seed --hosted` to start over")])
def test_an_interrupted_run_names_the_seed_of_its_own_path(monkeypatch, capsys, tmp_path, flags, says):
    from types import SimpleNamespace

    import demo

    class Interrupted:
        def __init__(self, *a, **k):
            pass

        def discover(self):
            raise KeyboardInterrupt

        def close(self, wait=True):
            pass
    monkeypatch.setattr(demo, "Script", Interrupted)
    monkeypatch.setattr(demo.packs, "engine", lambda: None)
    monkeypatch.setattr(demo.packs, "skills_checkout", lambda: None)
    monkeypatch.setattr(demo.pt, "Party", lambda home, name: SimpleNamespace(exists=True))
    monkeypatch.setattr(demo.pay, "from_env", lambda rail: None)
    monkeypatch.setenv("ARD_SELLERS", "local")
    assert demo.main(["run", *flags, "--home", str(tmp_path)]) == 130
    assert says in capsys.readouterr().out


@pytest.mark.parametrize("sellers, says", [("local", "run `python demo.py seed` first"), ("hosted", "run `python demo.py seed --hosted` first")])
def test_mayas_unseeded_window_names_the_seed_of_its_own_path(monkeypatch, tmp_path, sellers, says):
    import desktop_server as ds
    monkeypatch.setenv("ARD_HOME", str(tmp_path))
    monkeypatch.setenv("ARD_SELLERS", sellers)
    with pytest.raises(RuntimeError, match=re.escape(says)):
        ds._seeded()
