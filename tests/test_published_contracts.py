"""scripts/published_contracts.py: where a published Evidence Contract lives, and the dates a Result
copies from it (AAC spec/evidence-result-v0.md section 4.3, #799).

    python3 -m unittest discover -s tests -p 'test_published_contracts.py'
"""
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))

import published_contracts as pc  # noqa: E402

EU = "eu-ai-act-obligations"


class RealContracts(unittest.TestCase):
    """The exact version is read: the dates of one version never stand in for another's."""

    def test_0_5_1_dates_the_art26_11_pair_and_leaves_the_undated_rows_out(self):
        dates = pc.requirement_dates(f"{EU}@0.5.1")
        self.assertEqual(dates["art26_11.ai_decision_notice"], "2027-12-02")
        self.assertEqual(dates["art26_11.eu_26_11"], "2027-12-02")
        self.assertEqual(dates["art5d.eu_05d"], "2026-12-02")
        self.assertEqual(len(dates), 30)
        contract = json.loads((pc.CONTRACTS_DIR / EU / "0.5.1.json").read_text())
        undated = {r["id"] for r in contract["requirements"]} - set(dates)
        self.assertEqual(len(undated), 6)  # the practice and airline-rule rows cite no article

    def test_0_4_0_has_its_own_rows_and_0_3_0_none(self):
        self.assertEqual(pc.requirement_dates(f"{EU}@0.4.0")["art26.allowed_action_rules"], "2027-12-02")
        self.assertNotIn("art26.allowed_action_rules", pc.requirement_dates(f"{EU}@0.5.1"))
        # 0.3.0 has the same row ids, undated: reading it must not borrow a later version's dates.
        self.assertEqual(pc.requirement_dates(f"{EU}@0.3.0"), {})

    def test_an_undated_published_contract_has_no_dates(self):
        for ref in ("inference-deals@0.1.4", "airline-support-outcomes@1.6.1", "tau2-airline-no-judge@2"):
            self.assertEqual(pc.requirement_dates(ref), {}, ref)

    def test_a_ref_with_no_published_contract_and_no_dated_sibling_has_no_dates(self):
        # A report spec, a terms pack or a test contract that is not under contracts/, and the "@1"
        # placeholder of a compiled pack with no contract_ref (result_v0.resolve_contract_ref).
        for ref in ("sticker-sale@0.1.2", "asg/everyday-rules@0.2.0", "airline-support-outcomes@9.0.0",
                    "tau2-outcomes/v1@1", "contract@1.0.0", None, ""):
            self.assertEqual(pc.requirement_dates(ref), {}, ref)

    def test_a_wrong_version_of_a_dated_contract_is_refused_never_read_undated(self):
        for ref in (f"{EU}@0.5.2", f"{EU}@v0.5.1", f"{EU}@0.5.1 ", f"{EU}@"):
            with self.assertRaisesRegex(pc.PublishedContractError, "not published", msg=ref):
                pc.requirement_dates(ref)

    def test_a_ref_that_is_not_id_at_version_is_refused(self):
        for ref in ("eu-ai-act-obligations", "@0.5.1"):
            with self.assertRaisesRegex(pc.PublishedContractError, "is not <id>@<version>", msg=ref):
                pc.requirement_dates(ref)


class AFolderOfContracts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)

    def write(self, id_, version, requirements, as_id=None, as_version=None):
        path = pc.published_path(id_, version, self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"id": as_id or id_, "version": as_version or version,
                                    "requirements": requirements}))

    def test_any_profile_with_a_dated_clause_is_dated(self):
        self.write("x", "1", [
            {"id": "a", "profile": "obligation", "clause": {"instrument": "i", "article": "1", "effective_from": "2027-01-01"}},
            {"id": "b", "profile": "outcome", "clause": {"instrument": "i", "article": "2", "effective_from": "2028-01-01"}},
            {"id": "c", "profile": "obligation", "clause": {"instrument": "i", "article": "3"}},
            {"id": "d", "profile": "outcome"}])
        self.assertEqual(pc.requirement_dates("x@1", self.root), {"a": "2027-01-01", "b": "2028-01-01"})

    def test_a_file_that_holds_another_contract_is_refused(self):
        self.write("x", "2", [], as_version="3")
        with self.assertRaisesRegex(pc.PublishedContractError, "holds x@3, not x@2"):
            pc.requirement_dates("x@2", self.root)

    def test_an_unpublished_version_beside_an_undated_one_has_no_dates(self):
        self.write("y", "1", [{"id": "a", "profile": "outcome"}])
        self.assertEqual(pc.requirement_dates("y@2", self.root), {})

    def test_the_path_keeps_to_the_folder(self):
        self.assertEqual(pc.published_path("asg/everyday-rules", "0.2.0", self.root),
                         self.root / "asg" / "everyday-rules" / "0.2.0.json")
        for id_, version in (("..", "1"), ("x", ".."), ("a b", "1"), ("x", "1/2"), ("", "1")):
            with self.assertRaises(pc.PublishedContractError, msg=(id_, version)):
                pc.published_path(id_, version, self.root)


if __name__ == "__main__":
    unittest.main()
