import copy
import re
import runpy
import unittest
from pathlib import Path

RANK = runpy.run_path(str(Path(__file__).with_name("rank.py")))
rank_listings = RANK["rank_listings"]
LISTING_V3 = Path(__file__).resolve().parent.parent / "contracts" / "listing.v3.md"


def row(listing_id, status, passed=0, failed=0, installs=0, category="skill"):
    return {
        "id": listing_id,
        "category": category,
        "status": status,
        "counts": {"checks_passed": passed, "checks_failed": failed, "installs": installs},
    }


class EarnedRank(unittest.TestCase):
    def test_status_then_wilson_then_installs_then_id_matches_golden_order(self):
        rows = [
            row("unverified", "unverified", 30, 0, 1000),
            row("verified-z", "verified", 8, 2, 40),
            row("experimental", "experimental", 40, 0, 1000),
            row("verified-aa", "verified", 8, 2, 2),
            row("verified-small", "verified", 1, 0, 500),
            row("listed", "listed", 50, 0, 1000),
            row("verified-b", "verified", 8, 2, 40),
        ]
        self.assertEqual(rank_listings(rows), {
            "verified-b": {"rank": 1, "success_rate": 0.8},
            "verified-z": {"rank": 2, "success_rate": 0.8},
            "verified-aa": {"rank": 3, "success_rate": 0.8},
            "verified-small": {"rank": 4, "success_rate": 1.0},
            "listed": {"rank": 5, "success_rate": 1.0},
            "experimental": {"rank": 6, "success_rate": 1.0},
            "unverified": {"rank": 7, "success_rate": 1.0},
        })

    def test_near_tie_ranks_by_the_contracts_z_over_installs_and_id(self):
        rows = [
            row("near-tie-a", "listed", 75, 36, installs=9),
            row("near-tie-b", "listed", 16, 4, installs=1),
        ]
        self.assertEqual(rank_listings(rows), {
            "near-tie-b": {"rank": 1, "success_rate": 0.8},
            "near-tie-a": {"rank": 2, "success_rate": 75 / 111},
        })

    def test_wilson_constant_is_the_contracts_value_unrounded(self):
        contract_z = re.findall(r"`z = ([0-9.]+)`", LISTING_V3.read_text(encoding="utf-8"))
        self.assertEqual(len(contract_z), 1, "listing v3 should state z exactly once")
        self.assertEqual(RANK["WILSON_95_Z"], float(contract_z[0]))

    def test_categories_restart_rank_and_zero_reports_have_no_rate(self):
        rows = [
            row("reported-failure", "listed", failed=9, installs=8),
            row("listed-driver", "listed", category="driver"),
            row("no-reports", "listed", installs=9),
            {"id": "no-counts", "category": "skill", "status": "listed"},
        ]
        self.assertEqual(rank_listings(rows), {
            "listed-driver": {"rank": 1},
            "no-reports": {"rank": 1},
            "reported-failure": {"rank": 2, "success_rate": 0.0},
            "no-counts": {"rank": 3},
        })

    def test_referral_and_input_order_leave_ranks_unchanged(self):
        rows = [
            row("sample-b", "listed", 3, 1, category="tool"),
            row("sample-a", "listed", 3, 1, category="tool"),
        ]
        with_referral = list(reversed(copy.deepcopy(rows)))
        with_referral[1]["referral"] = {
            "label": "referral",
            "url": "https://example.com/referral",
            "vendor": "Example",
        }
        original = copy.deepcopy(with_referral)
        expected = {
            "sample-a": {"rank": 1, "success_rate": 0.75},
            "sample-b": {"rank": 2, "success_rate": 0.75},
        }
        self.assertEqual(rank_listings(rows), expected)
        self.assertEqual(rank_listings(with_referral), expected)
        self.assertEqual(with_referral, original)


class FeaturedRank(unittest.TestCase):
    def test_featured_listings_rank_before_non_featured_in_ascending_order(self):
        rows = [
            row("verified-top", "verified", 50, 0, 1000, category="driver"),
            {**row("featured-late", "unverified", 0, 0, 0, category="driver"), "featured": 5},
            {**row("featured-first", "listed", 0, 0, 0, category="driver"), "featured": 2},
            row("listed-other", "listed", 10, 0, 50, category="driver"),
            {**row("partner-ci", "listed", 0, 0, 0, category="ci"), "featured": 1},
            row("other-ci", "verified", 20, 0, 500, category="ci"),
        ]
        self.assertEqual(rank_listings(rows), {
            "featured-first": {"rank": 1},
            "featured-late": {"rank": 2},
            "verified-top": {"rank": 3, "success_rate": 1.0},
            "listed-other": {"rank": 4, "success_rate": 1.0},
            "partner-ci": {"rank": 1},
            "other-ci": {"rank": 2, "success_rate": 1.0},
        })

    def test_featured_tie_falls_back_to_earned_order_and_ignores_input_order_and_referral(self):
        rows = [
            {**row("tied-listed", "listed", 50, 0, 500, category="tool"), "featured": 1},
            {**row("tied-verified", "verified", 5, 0, 10, category="tool"), "featured": 1},
            row("unfeatured", "verified", 50, 0, 500, category="tool"),
        ]
        with_referral = list(reversed(copy.deepcopy(rows)))
        with_referral[0]["referral"] = {
            "label": "referral",
            "url": "https://example.com/referral",
            "vendor": "Example",
        }
        original = copy.deepcopy(with_referral)
        expected = {
            "tied-verified": {"rank": 1, "success_rate": 1.0},
            "tied-listed": {"rank": 2, "success_rate": 1.0},
            "unfeatured": {"rank": 3, "success_rate": 1.0},
        }
        self.assertEqual(rank_listings(rows), expected)
        self.assertEqual(rank_listings(with_referral), expected)
        self.assertEqual(with_referral, original)

    def test_invalid_featured_value_fails_closed(self):
        secret = "gh" + "p_" + "A1b2" * 9
        cases = [
            ("zero", 0), ("negative", -1), ("true", True), ("false", False),
            ("float", 1.5), ("string", "1"), ("null", None), ("list", [1]),
            ("object", {"order": 1}), ("secret-string", secret),
        ]
        for label, bad in cases:
            with self.subTest(case=label):
                item = {**row("bad-featured", "listed"), "featured": bad}
                with self.assertRaises(ValueError) as ctx:
                    rank_listings([item])
                self.assertNotIn(secret, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
