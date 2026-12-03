"""The cron skills' day rule over a case shelf (#833), shown with a ticket imported long after its day.

scripts/run_daily.py and scripts/run_weekly.py run end to end against tests/fake_case_shelf.py, a stand-in
capsulectl whose clock the test sets (FAKE_NOW), so one test can do what a real shelf needs days for:

- a case belongs to the UTC day of its first source row: the daily run for that day judges it, and its
  report says `period: day:<that day>`; the daily run for the day it was imported does not;
- only the weekly blind sample of that day's week can draw its report;
- a Close covers what its book committed in its period, by commit time: the Close for the ticket's own
  day covers none of its records, the Close for its import day covers its root, import record and
  conversation, and the Close for the day its reports were sealed covers those reports.

The real capsulectl's behaviour behind these rules (commit-time Close windows, `--from/--to` by the first
source row, idempotent publish) is evidencebook's; tests/fresh_env.sh runs the skills on it.

    python3 -m unittest discover -s tests -p 'test_cron_day_rule.py'
"""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = ROOT / "packs" / "tau2-airline-policy" / "compiled" / "compiled.json"
JUDGE = f"{sys.executable} {ROOT / 'tests' / 'stub_judge.py'}"

# The historical ticket's conversation happened on HISTORICAL (ISO week 2026-W36) and it was imported on
# IMPORTED (2026-W41); a contemporaneous ticket happened and was imported on IMPORTED. All three days have
# ended by the real clock, which scripts/run_daily.py checks before judging.
HISTORICAL, IMPORTED, NEXT = "2026-09-02", "2026-10-07", "2026-10-08"


def ticket(task_id, happened, imported):
    """A case book as `book backfill run --case-books` and `book case publish` leave it: root, import
    record (its rows' first source time) and the conversation Capsule, all committed when imported."""
    at = f"{imported}T09:00:00Z"
    hexid = lambda kind: hashlib.sha256(f"{kind}-{task_id}".encode()).hexdigest()
    case = f"urn:tau2:airline:task-{task_id}:trial-0"
    conversation = {"case": {"benchmark": "tau2", "domain": "airline", "task_id": str(task_id), "trial": 0},
                    "agent_interaction": {"messages": [{"role": "user", "content": "Cancel my flight."},
                                                       {"role": "assistant", "content": "Done."}]}}
    return case, [
        {"capsule_id": hexid("root"), "action_id": f"p/case/{case}#1", "kind": "root", "committed_at": at},
        {"capsule_id": hexid("import"), "action_id": f"p/case/{case}#2", "kind": "import", "committed_at": at,
         "source_earliest": f"{happened}T14:00:00Z"},
        {"capsule_id": hexid("conv"), "action_id": case, "kind": "capsule", "committed_at": at,
         "timestamp": f"{happened}T14:30:00Z", "body": conversation},
    ]


class DayRule(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        books = dict([ticket(1, HISTORICAL, IMPORTED), ticket(2, IMPORTED, IMPORTED)])
        self.historical, self.current = sorted(books)
        self.state = self.tmp / "shelf.json"
        self.state.write_text(json.dumps({"books": books, "profile_book": [], "bundles": {}, "closes": {},
                                          "seals": 0}))
        ctl = self.tmp / "capsulectl"
        ctl.write_text(f"#!/bin/sh\nexec {sys.executable} {ROOT / 'tests' / 'fake_case_shelf.py'} \"$@\"\n")
        ctl.chmod(0o755)
        self.ctl = str(ctl)

    def shelf(self):
        return json.loads(self.state.read_text())

    def run_script(self, script, now, *args, code=0):
        env = dict(os.environ, FAKE_SHELF=str(self.state), FAKE_NOW=now)
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / script), "--profile", "p", "--spec", str(SPEC),
                               "--capsulectl", self.ctl, "--out", str(self.tmp / "runs"), *args],
                              capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def daily(self, day, now):
        return self.run_script("run_daily.py", now, "--judge-cmd", JUDGE, "--judge-model-id", "stub-judge/0",
                               "--date", day)

    def covered(self, case, day):
        """The records the Close of `case` for `day` covers, by kind."""
        book = {r["capsule_id"]: r for r in self.shelf()["books"][case]}
        close = self.shelf()["closes"][f"{case}|day|{day}"]
        return sorted(book[c]["kind"] if book[c]["kind"] != "capsule" else
                      ("report" if "evaluation-report" in book[c]["action_id"] else "conversation")
                      for c in close["covers"])

    def reports_of(self, case):
        return [r for r in self.shelf()["books"][case] if "evaluation-report" in r["action_id"]]

    def test_a_ticket_imported_after_its_day_belongs_to_its_day(self):
        # The cron's run for the import day, the morning after: it judges the ticket of that day only, and
        # closes both books, since both committed their import and conversation that day.
        run = self.daily(IMPORTED, f"{NEXT}T01:00:00Z")
        self.assertEqual(run["cases"], 1)
        self.assertEqual(self.reports_of(self.historical), [])
        (report,) = self.reports_of(self.current)
        self.assertEqual(report["body"]["period"], f"day:{IMPORTED}")
        self.assertEqual(sorted(c["case"] for c in run["closes"]), sorted([self.current, self.historical]))
        for case in (self.current, self.historical):
            self.assertEqual(self.covered(case, IMPORTED), ["conversation", "import", "root"])

        # The backfill's run for the ticket's own day judges it, and its report says that day. That day's
        # Close covers none of its records: its book was made on IMPORTED.
        run = self.daily(HISTORICAL, f"{NEXT}T02:00:00Z")
        self.assertEqual((run["cases"], run["reports_new"]), (1, 1))
        (report,) = self.reports_of(self.historical)
        self.assertEqual(report["body"]["period"], f"day:{HISTORICAL}")
        self.assertEqual(report["committed_at"][:10], NEXT)
        (close,) = run["closes"]
        self.assertEqual(close["case"], self.historical)
        self.assertEqual(self.covered(self.historical, HISTORICAL), [])
        self.assertGreater(close["window"][0], close["window"][1], "an empty window: from after to")

        # The reports both runs sealed on NEXT are covered by NEXT's Close, sealed by the run for NEXT.
        run = self.daily(NEXT, "2026-10-09T01:00:00Z")
        self.assertEqual(run["cases"], 0)
        self.assertEqual(sorted(c["case"] for c in run["closes"]), sorted([self.current, self.historical]))
        for case in (self.current, self.historical):
            self.assertIn("report", self.covered(case, NEXT))
            self.assertNotIn("conversation", self.covered(case, NEXT))

    def test_only_its_days_week_samples_it(self):
        self.daily(HISTORICAL, f"{NEXT}T01:00:00Z")
        self.daily(IMPORTED, f"{NEXT}T02:00:00Z")
        (historical,) = [r["capsule_id"] for r in self.reports_of(self.historical)]
        (current,) = [r["capsule_id"] for r in self.reports_of(self.current)]
        for day, drawn, not_drawn in ((HISTORICAL, historical, current), (IMPORTED, current, historical)):
            paused = self.run_script("run_weekly.py", f"{NEXT}T03:00:00Z", "--date", day, code=3)
            manifest = next(r["body"] for r in self.shelf()["profile_book"]
                            if r["body"].get("record_type") == "sample-manifest/v1"
                            and r["body"]["period"] == paused["week"])
            self.assertIn(drawn, manifest["selected"])
            self.assertNotIn(not_drawn, manifest["selected"])
            self.assertEqual(manifest["frame_size"], 1)

    def test_a_rerun_writes_nothing_and_an_open_day_is_refused(self):
        first = self.daily(IMPORTED, f"{NEXT}T01:00:00Z")
        before = self.shelf()
        again = self.daily(IMPORTED, f"{NEXT}T05:00:00Z")
        after = self.shelf()
        self.assertEqual(after["books"], before["books"], "a re-run added a record to a case book")
        self.assertEqual(again["reports"], first["reports"])
        self.assertEqual(again["reports_new"], 0)
        self.assertTrue(all(c["already_closed"] for c in again["closes"]))
        # A day that has not ended by the real clock is refused before anything is read or judged.
        seals = after["seals"]
        refused = self.run_script("run_daily.py", f"{NEXT}T05:00:00Z", "--judge-cmd", JUDGE,
                                  "--judge-model-id", "stub-judge/0", "--date", "2999-01-01", code=2)
        self.assertIn("has not ended", refused["evidence_unavailable"])
        self.assertEqual(self.shelf()["seals"], seals)

    def test_a_book_still_being_imported_is_closed_but_not_judged(self):
        # A third ticket of IMPORTED whose import ran but whose conversation is not published yet.
        state = self.shelf()
        case, records = ticket(3, IMPORTED, IMPORTED)
        state["books"][case] = records[:2]
        self.state.write_text(json.dumps(state))
        run = self.daily(IMPORTED, f"{NEXT}T01:00:00Z")
        self.assertEqual(run["cases"], 1)
        self.assertEqual([c["case"] for c in run["cases_not_judged"]], [case])
        self.assertIn(case, [c["case"] for c in run["closes"]])
        self.assertEqual(self.covered(case, IMPORTED), ["import", "root"])

    def test_an_empty_shelf_is_a_day_with_no_cases(self):
        self.state.write_text(json.dumps({"books": {}, "profile_book": [], "bundles": {}, "closes": {}, "seals": 0}))
        run = self.daily(IMPORTED, f"{NEXT}T01:00:00Z")
        self.assertEqual((run["cases"], run["reports"], run["closes"]), (0, [], []))

    def test_a_repeat_keeps_the_window_and_writes_a_missing_bundle(self):
        first = self.daily(IMPORTED, f"{NEXT}T01:00:00Z")
        for close in first["closes"]:
            pathlib.Path(close["bundle"]).unlink()  # a run stopped after the Close, before its bundle
        again = self.daily(IMPORTED, f"{NEXT}T02:00:00Z")
        for before, after in zip(first["closes"], again["closes"]):
            self.assertEqual((after["record_id"], after["window"]), (before["record_id"], before["window"]))
            self.assertTrue(after["already_closed"])
            self.assertTrue(pathlib.Path(after["bundle"]).exists())


class CloseFolders(unittest.TestCase):
    def test_two_case_ids_with_one_readable_name_get_two_folders(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import run_daily
        base = pathlib.Path("closes")
        self.assertNotEqual(run_daily.close_dir(base, "a:b"), run_daily.close_dir(base, "a_b"))


class ShelfLock(unittest.TestCase):
    def test_a_second_run_waits_for_the_first(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        env = dict(os.environ, XDG_STATE_HOME=str(tmp))
        hold = ("import sys, time; sys.path.insert(0, sys.argv[1]); import case_shelf\n"
                "with case_shelf.shelf_lock('p'):\n    print('held', flush=True); time.sleep(1.5)")
        first = subprocess.Popen([sys.executable, "-c", hold, str(ROOT / "scripts")], env=env,
                                 stdout=subprocess.PIPE, text=True)
        self.addCleanup(first.wait)
        self.assertEqual(first.stdout.readline().strip(), "held")
        probe = ("import fcntl, sys, pathlib, hashlib\n"
                 "p = pathlib.Path(sys.argv[1]) / 'evidencebook-skills' / 'locks' / "
                 "(hashlib.sha256(b'p').hexdigest()[:32] + '.lock')\n"
                 "f = open(p, 'a')\n"
                 "try:\n    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB); print('free')\n"
                 "except BlockingIOError:\n    print('busy')")
        out = subprocess.run([sys.executable, "-c", probe, str(tmp)], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), "busy")
        first.stdout.close()


if __name__ == "__main__":
    unittest.main()
