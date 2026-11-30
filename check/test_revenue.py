import copy
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.dont_write_bytecode = True
CHECK = Path(__file__).resolve().with_name("check.py")
COMPLETE = {
    "contract": "revenue.v1", "business": "syn-market",
    "revenue_share": {"skill": {"market_percent": 20, "creator_percent": 80}},
    "creator_pricing": {
        "models": ["one-time"], "prices": {"one-time": 10}, "currency": "USD",
        "default_split": {"market_percent": 25, "creator_percent": 75},
        "model_splits": {"one-time": {"market_percent": 30, "creator_percent": 70}},
    },
    "sponsored_slots": {
        "enabled": True, "label": "Sponsored", "max_per_category": 1,
        "listings": [{"id": "syn-skill", "boost": 2}],
    },
    "rank_boosts": {"enabled": True, "label": "Sponsored", "max_positions": 2},
    "referrals": {"label": "Referral link"},
    "paid_pilots": [{"id": "syn-pilot", "title": "Pilot", "summary": "Synthetic offer",
                     "price_note": "Quoted separately", "contact_note": "Ask the maintainer"}],
}


class RegistryTests(unittest.TestCase):
    def test_failed_read_keeps_data_and_retries(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "revenue.json"
            unrelated = root / "keep.txt"
            saved = json.dumps(COMPLETE).encode()
            config.write_bytes(saved)
            unrelated.write_bytes(b"existing data")
            self.assertEqual(self.check(root).returncode, 0)
            for incomplete in (saved[:-1], b'{"business":"syn-first","business":"syn-second"}'):
                with self.subTest(incomplete=incomplete):
                    config.write_bytes(incomplete)
                    refused = self.check(root)
                    self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
                    self.assertEqual(refused.stderr, "")
                    lines = refused.stdout.splitlines()
                    self.assertEqual(len(lines), 1)
                    self.assertTrue(lines[0].startswith("revenue.json: "), lines)
                    self.assertEqual(config.read_bytes(), incomplete)
                    self.assertEqual(unrelated.read_bytes(), b"existing data")
                    self.assertEqual(sorted(path.name for path in root.iterdir()), ["keep.txt", "revenue.json"])
            config.write_bytes(saved)
            self.assertEqual(self.check(root).returncode, 0)
            self.assertEqual(config.read_bytes(), saved)
            self.assertEqual(unrelated.read_bytes(), b"existing data")

    def test_rev_uses_the_committed_file(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "revenue.json"
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            config.write_bytes(b'{"rank_boosts":{"enabled":true}}')
            subprocess.run(["git", "add", "revenue.json"], cwd=root, check=True)
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                            "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.com",
                            "commit", "-qm", "synthetic configuration"], cwd=root, check=True)
            config.write_bytes(b"{}")
            self.assertEqual(self.check(root).returncode, 0)
            refused = self.check(root, "--rev", "HEAD")
            self.assertEqual(refused.returncode, 1)
            self.assertEqual(len(refused.stdout.splitlines()), 1)
            self.assertTrue(refused.stdout.startswith("revenue.json: "))
            self.assertEqual(config.read_bytes(), b"{}")

    def check(self, root, *args):
        return subprocess.run([sys.executable, "-I", str(CHECK), "check", *args], cwd=root,
                              capture_output=True, text=True, timeout=10)


class ContractTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(CHECK.parent))
        self.addCleanup(sys.path.pop, 0)
        from check import private
        from revenue import ConfigError, compute_split, resolve_config
        self.private = private
        self.resolve = resolve_config
        self.compute = compute_split
        self.error = ConfigError

    def resolve_config(self, document):
        return self.resolve(document, is_private=self.private)

    def test_empty_and_complete_configs(self):
        empty = self.resolve_config({})
        self.assertFalse(empty["sponsored_slots"]["enabled"])
        self.assertFalse(empty["rank_boosts"]["enabled"])
        self.assertEqual(empty["rank_boosts"]["max_positions"], 0)
        self.assertEqual(empty["referrals"]["label"], "Referral link")
        for boundary in (0, 2):
            with self.subTest(boundary=boundary):
                document = copy.deepcopy(COMPLETE)
                document["sponsored_slots"]["listings"][0]["boost"] = boundary
                self.assertEqual(self.resolve_config(document)["sponsored_slots"]["listings"][0]["boost"], boundary)

    def test_two_configured_prices_and_splits(self):
        first = self.compute(self.resolve_config(COMPLETE), model="one-time", category="skill")
        second_config = copy.deepcopy(COMPLETE)
        second_config["creator_pricing"]["prices"]["one-time"] = 20
        second_config["creator_pricing"]["model_splits"] = {}
        second = self.compute(self.resolve_config(second_config), model="one-time", category="skill")
        self.assertEqual(first, {"creator": Decimal("7"), "market": Decimal("3")})
        self.assertEqual(second, {"creator": Decimal("16"), "market": Decimal("4")})

    def test_payout_preserves_a_configured_decimal_amount(self):
        document = copy.deepcopy(COMPLETE)
        document["creator_pricing"]["prices"]["one-time"] = Decimal("1e1000000")
        split = self.compute(self.resolve_config(document), model="one-time")
        self.assertEqual(split, {"creator": Decimal("7e999999"), "market": Decimal("3e999999")})

    def test_explicit_boost_requires_enablement_and_valid_bounds(self):
        for change in (None, False, -1, 3, True, "1", Decimal("1.5")):
            with self.subTest(change=change):
                document = copy.deepcopy(COMPLETE)
                if change is None:
                    del document["rank_boosts"]
                elif change is False:
                    document["rank_boosts"]["enabled"] = False
                else:
                    document["sponsored_slots"]["listings"][0]["boost"] = change
                with self.assertRaisesRegex(self.error, "boost"):
                    self.resolve_config(document)

    def test_refuses_invalid_percentages_and_missing_labels(self):
        for left in (-1, 101, True, 24):
            with self.subTest(percent=left):
                document = copy.deepcopy(COMPLETE)
                document["creator_pricing"]["default_split"]["market_percent"] = left
                with self.assertRaisesRegex(self.error, "percent"):
                    self.resolve_config(document)
        for placement in ("sponsored_slots", "rank_boosts", "referrals"):
            with self.subTest(placement=placement):
                document = copy.deepcopy(COMPLETE)
                del document[placement]["label"]
                with self.assertRaisesRegex(self.error, "label"):
                    self.resolve_config(document)


if __name__ == "__main__":
    unittest.main()
