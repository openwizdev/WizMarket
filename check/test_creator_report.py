import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Report(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.root, "-c", "user.name=example-publisher",
                                        "-c", "user.email=example-publisher@users.noreply.github.com",
                                        *args], timeout=10).decode().strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "Example")
        return self.git("rev-parse", "HEAD")

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="creator report ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-q")
        shutil.copytree(ROOT / "fixtures/valid/verified-driver", self.root, dirs_exist_ok=True)
        self.path = self.root / "listings/example-driver.json"
        self.data = json.loads(self.path.read_bytes())
        self.base = self.commit()

    def report(self, rev="HEAD"):
        return subprocess.run([sys.executable, "-I", ROOT / "check/creator_report.py",
                               "--rev", rev, "--base", self.base], cwd=self.root,
                              text=True, capture_output=True, timeout=15)

    def test_claims(self):
        """catches: trusting candidate code, worktree edits or a bare Verified claim."""
        (self.root / "check").mkdir()
        (self.root / "check/check.py").write_text("raise SystemExit(99)")
        self.data.pop("proof")
        self.path.write_text(json.dumps(self.data))
        self.path.with_name("other.json").write_text(json.dumps(dict(self.data, status="listed")))
        self.commit()
        self.path.unlink()
        result = self.report()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Claimed: Verified", result.stdout)
        self.assertIn("Listed: no kit receipt", result.stdout)
        self.assertIn("Claimed: Listed", result.stdout)
        self.assertEqual(result.stdout.count("Next:"), 2)

    def test_listed_with_proof(self):
        """catches: granting Listed after silently dropping a forbidden proof field."""
        pin = dict(source="example-publisher/tool@" + "a" * 40, check="python3 check.py")
        for tags, proof in [(["mcp-server"], {}), (["skill"], pin),
                            (["driver"], self.data["proof"]), (["harness"], None),
                            (["driver", "skill"], pin)]:
            with self.subTest(tags=tags):
                listing = dict(self.data, tags=tags, status="listed", proof=proof)
                self.path.write_text(json.dumps(listing))
                self.commit()
                result = self.report()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Claimed: Listed", result.stdout)
                self.assertIn("Granted: None: invalid listing", result.stdout)
                self.assertIn("Next: Remove proof, or set status to verified.", result.stdout)

    def test_receipt(self):
        """catches: treating a receipt path or a changed merged receipt as proof."""
        self.path.write_text(json.dumps(dict(self.data, name="Updated")))
        self.commit()
        self.assertIn("Granted: Verified", self.report().stdout)
        receipt = self.root / self.data["proof"]["receipt"]
        receipt.write_text(receipt.read_text().replace("Example Harness", "Changed Harness"))
        self.commit()
        self.assertNotIn("Granted: Verified", self.report().stdout)
        receipt.unlink()
        self.commit()
        self.assertIn("Listed: no kit receipt", self.report().stdout)

    def test_skill(self):
        """catches: executing a check or declaring a pin a passing skill run."""
        proof = dict(source="example-publisher/tool@main", check="touch ran")
        self.path.write_text(json.dumps(dict(self.data, tags=["skill"], proof=proof)))
        self.commit()
        self.assertIn("unpinned skill commit", self.report().stdout)
        proof["source"] = "example-publisher/tool@" + "a" * 40
        self.path.write_text(json.dumps(dict(self.data, tags=["skill"], proof=proof)))
        self.commit()
        self.assertIn("pending", self.report().stdout)
        self.assertFalse((self.root / "ran").exists())

    def test_invalid(self):
        """catches: reflected Markdown, reporting unchanged entries or hiding failed reads."""
        self.assertEqual(self.report().stdout, "")
        self.path.write_text('{"status":"verified","status":"[fake](url)"}')
        self.commit()
        result = self.report()
        self.assertIn("invalid", result.stdout)
        self.assertNotIn("fake", result.stdout)
        self.path.unlink()
        self.commit()
        self.assertIn("removed", self.report().stdout)
        bad = self.report("missing")
        self.assertNotEqual(bad.returncode, 0)
        self.assertEqual(bad.stdout, "")

    def test_link(self):
        """catches: dereferencing a candidate link or losing subsequent report blocks."""
        self.path.unlink()
        self.path.symlink_to("../example")
        self.commit()
        result = self.report()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("None: invalid listing", result.stdout)
