# SPDX-License-Identifier: Apache-2.0
"""The hosted path's seed makes only Maya's profile; the on-your-Mac seed is unchanged (evidencebook-skills#566)."""
import os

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
