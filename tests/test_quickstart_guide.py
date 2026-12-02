"""docs/OUTCOME-REPORT-QUICKSTART.md and tests/quickstart_guide.sh (which runs it) say the same commands.

The script is the guide's run, so a command the guide shows and the script does not run is untested text,
and a flag the script uses and the guide lacks is a step a reader cannot follow (evidencebook-skills#748).

    python3 -m unittest tests.test_quickstart_guide
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
GUIDE = (ROOT / "docs" / "OUTCOME-REPORT-QUICKSTART.md").read_text()
SCRIPT = (ROOT / "tests" / "quickstart_guide.sh").read_text()

# each: a fragment the guide shows and the same fragment the script runs
SHARED = [
    "store init --profile tau2",
    "--case-books --no-handoff --spread-month 2025-11 --seed 1",
    "book backfill run --profile tau2 --case-books --source ./tau2/rows.jsonl",
    "cases --plan ./tau2 --pass ./tau2/pass.json",
    "book case publish --profile tau2 --case",
    "packs/airline-support-outcomes/compiled/compiled.json",
    "packs/eu-ai-act-obligations/compiled/compiled.json",
    "--holder-checkpoint-key",
    "--seal",
    "book report check --profile tau2 --page",
    "book case list --profile tau2",
]


class GuideAndScript(unittest.TestCase):
    def test_every_shared_command_is_in_both(self):
        for fragment in SHARED:
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, GUIDE)
                self.assertIn(fragment, SCRIPT)

    def test_the_month_is_the_same_in_both(self):
        self.assertIn("--from 2025-11-01 --to 2025-11-30", GUIDE)
        self.assertIn("2025-11-01 2025-11-30", SCRIPT)

    def test_the_week_is_the_same_in_both(self):
        self.assertIn("--from 2025-11-03 --to 2025-11-09", GUIDE)
        self.assertIn("WEEK_FROM=2025-11-03 WEEK_TO=2025-11-09", SCRIPT)

    def test_the_guide_names_both_packs_and_both_checks(self):
        for word in ("airline support outcomes pack", "EU AI Act", "verify --bundle", "book report check"):
            with self.subTest(word=word):
                self.assertIn(word, GUIDE)

    def test_the_placement_fixture_is_gone_from_the_guide(self):
        for word in ("bookfixture", "tau2-pass", "go build"):
            with self.subTest(word=word):
                self.assertNotIn(word, GUIDE)

    def test_the_guide_credits_the_benchmark(self):
        self.assertRegex(GUIDE, r"tau2-bench.{0,80}Sierra|Sierra.{0,80}tau2-bench")

    def test_the_guide_steps_are_numbered_in_order(self):
        steps = [int(n) for n in re.findall(r"^## (\d+)\. ", GUIDE, flags=re.M)]
        self.assertEqual(steps, list(range(1, len(steps) + 1)))


if __name__ == "__main__":
    unittest.main()
