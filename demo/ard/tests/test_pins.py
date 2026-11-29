# SPDX-License-Identifier: Apache-2.0
"""evidencebook-skills#342 (carried by #340): the RUNBOOK's header is the one place for the pins, so the set-up script
(setup.sh, #364), the ard-demo CI job and the code's own pins must agree with it."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import envhelp

HERE = Path(__file__).resolve().parents[1]
RUNBOOK = (HERE / "RUNBOOK.md").read_text()
HEADER = next(line for line in RUNBOOK.splitlines() if line.startswith("This guide runs evidencebook-skills main."))
SETUP = (HERE / "setup.sh").read_text()
CI = (HERE.parents[1] / ".github" / "workflows" / "tests.yml").read_text()


def _pin(name: str) -> str:
    """A pin setup.sh sets at its top (``NAME=value``)."""
    m = re.search(rf"^{name}=(\S+)$", SETUP, re.M)
    assert m, f"setup.sh sets no {name}"
    return m.group(1)


def _commit(repo: str) -> str:
    """The 40-hex commit setup.sh pins for ``repo``: the one it checks out, or for capsule-cli the one the released
    capsulectl names."""
    full = _pin(repo.upper().replace("-", "_") + "_PIN")
    assert re.fullmatch(r"[0-9a-f]{40}", full), f"setup.sh's {repo} pin is not a full commit"
    return full


def test_every_set_up_checkout_is_the_header_pin():
    for repo in ("evidencebook", "capsule-engine"):
        full = _commit(repo)
        assert f"{repo} {full[:7]}" in HEADER, f"the header names another {repo} than setup.sh checks out ({full[:7]})"


def test_capsulectl_is_the_header_release():
    """#435: capsulectl and its plugins are installed from the release the header names; setup.sh checks each binary's
    --version against the commits the header names (capsule-cli's for capsulectl, evidencebook's for the plugins)."""
    version = _pin("CAPSULECTL_VERSION")
    assert re.fullmatch(r"v\d+\.\d+\.\d+", version), "the set-up installs a release, never a commit build"
    # capsule-cli is not checked out (#435): its pin is the commit the released capsulectl names in --version
    assert f"capsulectl {version}, installed from its two releases, capsule-cli {version} at " \
        f"{_commit('capsule-cli')[:7]} and evidencebook capsulectl/{version}" in HEADER
    assert "CORE_V=$CAPSULECTL_VERSION" in SETUP


def test_ci_runs_main_of_the_three_dependencies():
    """evidencebook-skills#513: our own runs (CI included) build evidencebook, capsule-cli and capsule-engine from
    their main and record the commits; the header's pins are the release set a person outside Action State installs.
    The ard-demo job therefore carries no pin of those three, and no binary cache that a pin-shaped key could keep."""
    job = CI.split("  ard-demo:", 1)[1].split("\n  tau2-live:", 1)[0]
    for repo in ("evidencebook", "capsule-cli", "capsule-engine"):
        assert re.search(rf"repository: action-state-group/{repo}\n\s+ref: main\n", job), f"ard-demo does not check out {repo} at main"
    assert not re.search(r"(EVIDENCEBOOK_REF|CAPSULE_ENGINE_TAG|CAPSULECTL_VERSION):", job)
    assert "actions/cache" not in job.split("steps:", 1)[1], "a binary cache would serve an older main"
    assert "rev-parse HEAD" in job and "GITHUB_STEP_SUMMARY" in job, "the job must record the commits it built"


def test_setup_main_mode_is_the_internal_path_and_never_falls_back():
    """setup.sh --main resolves the three repositories at origin/main and records them; the default stays the pins."""
    assert re.search(r"--main\) MAIN_MODE=1", SETUP) and "ARD_SETUP_MAIN" in SETUP
    assert "if [ \"$MAIN_MODE\" = 1 ]; then capsulectl_main_step; else capsulectl_step; fi" in SETUP
    for repo in ("evidencebook", "capsule-cli", "capsule-engine"):
        assert f"at_commit {repo} origin/main built" in SETUP
    assert "--main" in RUNBOOK and "resolved.txt" in RUNBOOK and "never falls back" in RUNBOOK
    assert "--main" in (HERE / "testbed.sh").read_text()


def test_the_code_pins_are_in_the_header():
    spec = importlib.util.spec_from_file_location("ow", HERE / "goose" / "open-windows.py")
    ow = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ow)
    assert f"adapter {ow.ACP_PIN}" in HEADER and _pin("ACP_VERSION") == ow.ACP_PIN
    assert f"ln-pay-local {envhelp.LN_PAY_LOCAL_COMMIT[:7]}" in HEADER
    assert f"Goose Desktop {_pin('GOOSE_VERSION')}" in HEADER


def test_the_testbed_starts_the_witness_the_local_check_starts():
    # one witness release for the testbed's local witness and the local check's and CI's local leg (#371, #378): moved
    # together; scripts/check.sh reads them from tests.yml's ard-demo job
    import testbed

    pins = dict(re.findall(r"(?m)^      (LOCAL_WITNESS(?:_START)?_REF): ([0-9a-f]{40})", CI.split("ard-demo:", 1)[1]))
    assert pins == {"LOCAL_WITNESS_REF": testbed.CAPSULE_ANCHOR_PIN, "LOCAL_WITNESS_START_REF": testbed.LOCAL_WITNESS_START_PIN}


def test_tau2_live_installs_the_header_capsulectl():
    """tau2-live's README installs the RUNBOOK's capsulectl release for a person outside Action State (#435); its CI job
    and ard-demo's build main instead (#513, test above and below)."""
    job = CI.split("\n  tau2-live:", 1)[1]
    for repo in ("evidencebook", "capsule-cli", "capsule-engine"):
        assert re.search(rf"repository: action-state-group/{repo}\n\s+ref: main\n", job), repo
    assert not re.search(r"(CAPSULECTL_VERSION|CAPSULE_ENGINE_REF):", job)
    tau2 = (HERE.parent / "tau2-live" / "README.md").read_text()
    assert f"V={_pin('CAPSULECTL_VERSION')};" in tau2, "tau2-live's README installs another capsulectl release"


def test_the_countersigner_is_the_header_capsule_anchor():
    import countersigner

    assert f"capsule-anchor {countersigner.ANCHOR_REF[:7]} " in HEADER


def test_fast_ci_follows_the_siblings_main():
    """evidencebook-skills#513: fast.yml's jobs build or check out the siblings at main and print the commits; the pins that
    stay are the witness release the hosted witness runs (tests.yml LOCAL_WITNESS_*) and the judge pin in requirements.txt,
    each tied to something that must not move with main."""
    fast = (HERE.parents[1] / ".github" / "workflows" / "fast.yml").read_text()
    assert not re.search(r"(?m)^\s+[A-Z_]+_REF: [0-9a-f]{40}", fast), "fast.yml pins a sibling"
    assert not re.search(r"CAPSULECTL_VERSION|AAC_REF|CAPSULE_CLI_REF|EVIDENCEBOOK_REF", fast)
    for repo in ("agent-action-capsule", "capsule-engine", "evidencebook", "capsule-cli"):
        assert re.search(rf"repository: action-state-group/{repo}\n\s+ref: main\n", fast), repo
    assert "GITHUB_STEP_SUMMARY" in fast
