# SPDX-License-Identifier: Apache-2.0
"""The deploy workflow is a security surface (DESIGN.md "Redeploy workflow"): started by hand only, a permissions block, actions
pinned to commits, no input in a run line, a protected environment, keyless auth."""
import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
WF = Path(__file__).resolve().parents[4] / ".github" / "workflows" / "hosted-sellers-deploy.yml"


def load():
    return yaml.safe_load(WF.read_text())


def test_only_a_manual_trigger_and_no_default_permissions():
    d = load()
    on = d.get("on", d.get(True))
    assert list(on) == ["workflow_dispatch"]
    assert d["permissions"] == {}
    job = d["jobs"]["deploy"]
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert job["environment"] == "hosted-sellers"
    assert d["concurrency"]["cancel-in-progress"] is False


def test_every_action_is_pinned_to_a_commit():
    steps = load()["jobs"]["deploy"]["steps"]
    uses = [s["uses"] for s in steps if "uses" in s]
    assert uses and all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", u) for u in uses)


def test_no_input_or_untrusted_value_reaches_a_run_line():
    for s in load()["jobs"]["deploy"]["steps"]:
        assert "${{" not in s.get("run", ""), s.get("name")


def test_auth_is_keyless_and_nothing_is_a_secret():
    text = WF.read_text()
    assert "credentials_json" not in text and "secrets." not in text
    assert "workload_identity_provider" in text and "vars.HOSTED_WIF_PROVIDER" in text


def test_it_never_deploys_a_service_that_does_not_exist_yet():
    text = WF.read_text()
    assert "services describe" in text and "first deploy" in text
