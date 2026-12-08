# SPDX-License-Identifier: Apache-2.0
"""The alert for hosted sellers behind the release (evidencebook-skills#1037): its own workflow, and its own ci-red issue even
while another workflow's is open. The report script runs for real against a stand-in ``gh``."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
WORKFLOWS = ROOT / ".github" / "workflows"
FLOW = yaml.safe_load((WORKFLOWS / "hosted-skew.yml").read_text())
REPORT = FLOW["jobs"]["report"]
ENV = REPORT["steps"][-1]["env"]


def test_it_is_scheduled_through_the_day_and_never_runs_on_a_pull_request():
    on = FLOW[True]  # YAML reads the key `on` as true
    assert set(on) == {"schedule", "workflow_dispatch"} and on["schedule"] == [{"cron": "17 */2 * * *"}]
    assert "check_skew.py https://alder-svc.yzhang.io https://kestrel-svc.yzhang.io" in FLOW["jobs"]["hosted-skew"]["steps"][-1]["run"]
    assert "hosted-skew" not in yaml.safe_load((WORKFLOWS / "tests.yml").read_text())["jobs"]


def test_only_a_red_run_on_main_or_the_schedule_reports_with_what_the_script_needs():
    assert REPORT["needs"] == ["hosted-skew"]
    assert REPORT["if"] == "failure() && (github.event_name == 'schedule' || github.ref == 'refs/heads/main')"
    assert REPORT["permissions"]["issues"] == "write" and {"GH_TOKEN", "TITLE", "RUN", "ASSIGNEE"} <= set(ENV)


def test_its_issue_is_opened_while_the_heavy_tests_one_is_open(tmp_path):
    heavy = yaml.safe_load((WORKFLOWS / "tests.yml").read_text())["jobs"]["report"]["steps"][-1]["env"]["TITLE"]
    assert ENV["TITLE"] != heavy
    log = tmp_path / "gh.log"
    gh = tmp_path / "gh"
    # `issue list` answers as GitHub would with only the heavy-tests issue open: the script's own title filter drops it
    gh.write_text('#!/usr/bin/env bash\necho "$*" >> "$GH_LOG"\n'
                  'case "$1 $2" in "label list") echo ci-red ;; "issue create") echo https://github.com/o/r/issues/7 ;; esac\n')
    gh.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "GH_LOG": str(log), "GITHUB_REPOSITORY": "o/r",
           "TITLE": ENV["TITLE"], "RUN": "https://github.com/o/r/actions/runs/1", "ASSIGNEE": "someone", "REPORT_SETTLE_SECONDS": "0"}
    subprocess.run(["bash", str(ROOT / ".github/scripts/report-failure.sh")], env=env, check=True)
    calls = log.read_text()
    assert f"issue create --repo o/r --title {ENV['TITLE']} --body Failed: https://github.com/o/r/actions/runs/1" in calls
    assert "issue edit 7 --repo o/r --add-label ci-red --add-assignee someone" in calls
