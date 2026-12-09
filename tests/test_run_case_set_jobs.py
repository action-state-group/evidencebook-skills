"""scripts/run_case_set.py --jobs: cases are judged and sealed together, results taken in the shelf's order (#1080, #817, #830)."""
import argparse
import pathlib
import sys
import threading
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import run_case_set  # noqa: E402
from capsulectl_calls import EvidenceUnavailable  # noqa: E402


class Case:
    def __init__(self, n):
        self.book_case, self.conv_id, self.day = f"book{n}", f"conv{n}", "2025-11-03"
        self.conv = {"case": {"id": f"c{n}"}}
        self.bodies = [(f"conv{n}", self.conv)]


def collect_with(jobs, judge, n=4):
    shelf = [Case(i) for i in range(n)]
    args = argparse.Namespace(profile="p", reuse_only=False, jobs=jobs, cases="all", payloads="none", period=None,
                              judge_cmd="j", judge_timeout=1)
    spec = {"contract": "c", "clauses": []}
    with mock.patch.object(run_case_set, "effective_model_id", return_value="m"), \
            mock.patch.object(run_case_set, "build_pin_input", return_value={}), \
            mock.patch.object(run_case_set, "describe_judge", return_value="d"), \
            mock.patch.object(run_case_set, "judge_pin_digest", return_value="pin"), \
            mock.patch.object(run_case_set, "require_pin_for_judged_clauses"), \
            mock.patch.object(run_case_set, "run", return_value={"Operator": "op"}), \
            mock.patch.object(run_case_set, "read_shelf", return_value=({}, shelf)), \
            mock.patch.object(run_case_set, "case_id_of", side_effect=lambda c: c["id"]), \
            mock.patch.object(run_case_set, "judge_case", side_effect=judge), \
            mock.patch.object(run_case_set, "seal_set", return_value={"cases": [{"case": f"book{i}", "record": f"rec{i}"} for i in range(n)]}):
        return run_case_set.collect("ctl", args, spec, "work")


def judge_args(ctl, profile, book_case, *rest):
    return book_case


class Jobs(unittest.TestCase):
    def test_cases_are_judged_at_the_same_time(self):
        barrier = threading.Barrier(2, timeout=10)  # a serial run never gets a second case in flight

        def judge(*a):
            barrier.wait()
            return []

        collect_with(2, judge)

    def test_results_keep_the_shelf_order_and_count(self):
        def judge(ctl, profile, book_case, *rest):
            return [(f"new-{book_case}", {"b": book_case})]

        for jobs in (1, 3):
            _final, _records, bodies, _pin, _pin_input, _days, sealed, _conv = collect_with(jobs, judge)
            self.assertEqual([i for i, _ in bodies],
                             [x for n in range(4) for x in (f"conv{n}", f"new-book{n}")], jobs)
            self.assertEqual(sealed, 4)

    def test_the_first_case_s_failure_is_the_one_raised(self):
        def judge(ctl, profile, book_case, *rest):
            raise EvidenceUnavailable(f"failed {book_case}")

        with self.assertRaisesRegex(EvidenceUnavailable, "failed book0"):
            collect_with(3, judge)


if __name__ == "__main__":
    unittest.main()
