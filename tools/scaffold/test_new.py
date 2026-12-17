import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Scaffold(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="creator kit ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copy(ROOT / "revenue.json", self.root)
        self.path = self.root / "listings/ab.json"

    def create(self, key="ab", *extra):
        return subprocess.run([
            sys.executable, "-I", ROOT / "tools/scaffold/new.py", "--kind", "driver",
            "--name", 'Example "tool"', "--summary", "Run $(false) & report",
            "--id", key, "--publisher", "example-publisher", "--url", "https://example.com", *extra,
        ], cwd=self.root, capture_output=True, text=True, timeout=15)

    def test_listing(self):
        """catches: an unearned badge, shell interpolation or an unchecked file."""
        result = self.create()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("check: ok", result.stdout)
        self.assertEqual(result.stdout.splitlines()[-3:], [
            "git add -- listings/ab.json", 'git commit -m "List ab" -- listings/ab.json',
            "gh pr create --repo openwizdev/WizMarket --fill"])
        data = json.loads(self.path.read_bytes())
        self.assertEqual(data["summary"], "Run $(false) & report")
        self.assertEqual(data["status"], "listed")
        self.assertNotIn("proof", data)
        subprocess.run([sys.executable, "-I", ROOT / "check/check.py", "check"],
                       cwd=self.root, check=True, timeout=15)

    def test_retry(self):
        """catches: failed checks leaving partial files or retries overwriting another listing."""
        (self.root / "listings").mkdir()
        other = self.path.with_name("other.json")
        other.write_text("{")
        self.assertNotEqual(self.create().returncode, 0)
        self.assertFalse(self.path.exists())
        self.assertEqual(other.read_text(), "{")
        other.unlink()
        self.assertEqual(self.create("ab", "--plugs-into", "My agent").returncode, 0)
        before = self.path.read_bytes()
        self.assertEqual(json.loads(before)["plugs_into"], "My agent")
        self.assertNotEqual(self.create().returncode, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_id(self):
        """catches: traversal or off-by-one lengths."""
        for key in ("", "a", "../escape", "A1", "a" * 41, "ab\n"):
            self.assertNotEqual(self.create(key).returncode, 0)
        self.assertEqual(self.create("a" * 40).returncode, 0)
