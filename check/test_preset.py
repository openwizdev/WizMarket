import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import check
import preset

CHECK = HERE / "check.py"
PRESET_PATH = "presets/example-factory.json"
V3 = ROOT / "fixtures" / "v3"
V3_POLICY = json.loads((V3 / "policy.json").read_text())

VALID_SETTINGS = {
    "roles": {
        "orchestrator": {"harness": "claude-code", "model": "claude-opus-5-5", "effort": "high"},
        "builder": {
            "harness": "codex",
            "model": "gpt-6.2-sol",
            "effort": "medium",
            "fallback": [{"harness": "antigravity", "model": "vendor/demo", "effort": "medium"}],
        },
        "fixer": "follows builder",
        "reviewer": {"harness": "claude-code", "model": "claude-opus-5-5", "effort": "medium"},
        "small_builder": "follows builder",
    },
    "hosts": {
        "home": {"orchestrator": "preset-driver", "builder": "preset-driver", "reviewer": "preset-driver"},
        "overflow": {"serves": "builder", "host": "preset-driver"},
        "max_agents": 4,
    },
    "drivers": {"preset-driver": True},
    "channels": {"t3": True},
    "telemetry": False,
    "updates": "ask",
}

VALID_PRESET = {
    "drivers": ["preset-driver"],
    "harnesses": ["preset-harness"],
    "skills": ["preset-skill"],
    "loops": ["preset-loop"],
    "settings": VALID_SETTINGS,
}


def run_check(*args, cwd):
    return subprocess.run([sys.executable, "-I", str(CHECK), *args], cwd=cwd, capture_output=True, text=True, timeout=60)


def lines_of(result):
    return [line for line in result.stdout.splitlines() if line]


class PresetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def registry(self, preset_doc=None, *, include_readme=False, extra_listings=None):
        reg = self.tmp / f"reg-{len(list(self.tmp.iterdir()))}"
        shutil.copytree(V3 / "valid" / "factory-preset", reg)
        if preset_doc is not None:
            (reg / PRESET_PATH).write_text(json.dumps(preset_doc, indent=2) + "\n")
        if include_readme and (ROOT / "presets" / "README.md").is_file():
            shutil.copy2(ROOT / "presets" / "README.md", reg / "presets" / "README.md")
        for listing_id, doc in (extra_listings or {}).items():
            (reg / "listings" / f"{listing_id}.json").write_text(json.dumps(doc, indent=2) + "\n")
        return reg

    def listings_for(self, reg):
        kinds = {}
        for path in sorted((reg / "listings").glob("*.json")):
            doc = json.loads(path.read_text())
            kinds[path.stem] = (doc.get("category"), doc.get("tags"))
        return kinds

    def assert_refused_once(self, reg, path, expected_reason, *, secret=None):
        listings = self.listings_for(reg)
        direct = check.Failures()
        preset.check_preset(direct, path, (reg / path).read_bytes(), listings)
        self.assertEqual(len(direct), 1, direct)
        self.assertTrue(direct[0].startswith(path + ": "), direct)
        self.assertIn(expected_reason, direct[0])
        self.assertIn("; fix: ", direct[0])
        if secret is not None:
            self.assertNotIn(secret, direct[0])

        result = run_check("check", cwd=reg)
        lines = lines_of(result)
        self.assertEqual((result.returncode, result.stderr, len(lines)), (1, "", 1), result.stdout + result.stderr)
        self.assertTrue(lines[0].startswith(path + ": "), lines)
        self.assertIn(expected_reason, lines[0])
        self.assertIn("; fix: ", lines[0])
        if secret is not None:
            self.assertNotIn(secret, result.stdout)

    def test_valid_synthetic_preset_passes_direct_and_check_py(self):
        reg = self.registry(VALID_PRESET, include_readme=True)
        direct = check.Failures()
        preset.check_preset(direct, PRESET_PATH, (reg / PRESET_PATH).read_bytes(), self.listings_for(reg))
        self.assertEqual(direct, [])
        result = run_check("check", cwd=reg)
        self.assertEqual((result.returncode, result.stderr), (0, ""), result.stdout + result.stderr)
        self.assertRegex(result.stdout, r"^check: ok, 5 listings and 0 receipts checked\n$")

    def test_refuses_each_private_kind_without_echoing_secrets(self):
        token = "gh" + "p_" + "A1b2" * 9
        thread = "thr_" + "a1b2c3d4e5"
        email = V3_POLICY["preset_public_settings"]["broken"]["settings"]["email"]
        cases = [
            ("key-token-value", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": token, "effort": "medium"}}}}, "key", token),
            ("key-in-piece-list", {**VALID_PRESET, "drivers": [token]}, "key", token),
            ("key-settings-section", {**VALID_PRESET, "settings": {"keys": {"example": {"store": "macos-keychain", "entry": "openwiz-example", "opt_in": True, "on": False, "set_at": None}}}}, "private", None),
            ("account-section", {**VALID_PRESET, "settings": {"accounts": {"work": {"harness": "codex", "host": "preset-driver", "reserved": False}}}}, "private", None),
            ("account-in-role", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": "gpt-6.2-sol", "effort": "medium", "account": "work"}}}}, "account", None),
            ("account-in-fallback", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": "gpt-6.2-sol", "effort": "medium", "fallback": [{"harness": "claude-code", "model": "claude-opus-5-5", "effort": "medium", "account": "work"}]}}}}, "account", None),
            ("account-in-budgets", {**VALID_PRESET, "settings": {"budgets": {"preset-driver:codex:work": {"amount": 50, "unit": "percent", "by": "2030-01-15T00:00:00Z"}}}}, "private", None),
            ("email-field", {**VALID_PRESET, "settings": V3_POLICY["preset_public_settings"]["broken"]["settings"]}, "email", email),
            ("email-value", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": email, "effort": "medium"}}}}, "email", email),
            ("private-repo-projects", {**VALID_PRESET, "settings": {"hosts": {"projects": {"example-owner/private-repo": ["preset-driver"]}}}}, "private", "private-repo"),
            ("private-repo-field", {**VALID_PRESET, "settings": {"repository": "example-owner/private-repo"}}, "repository", "private-repo"),
            ("private-repo-url", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": "https://github.com/example-owner/private-repo", "effort": "medium"}}}}, "repository", "private-repo"),
            ("thread-id", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": thread, "effort": "medium"}}}}, "thread", thread),
            ("local-path-unix", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": "/home/example-user/.config", "effort": "medium"}}}}, "local path", "/home/example-user"),
            ("local-path-tilde", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": "~/.claude-work", "effort": "medium"}}}}, "local path", "~/.claude-work"),
            ("local-path-traversal", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": "vendor/../secret", "effort": "medium"}}}}, "local path", "../secret"),
            ("local-path-windows", {**VALID_PRESET, "settings": {"roles": {"builder": {"harness": "codex", "model": "C:\\Users\\example\\work", "effort": "medium"}}}}, "local path", "C:\\Users"),
        ]
        for name, doc, reason, secret in cases:
            with self.subTest(case=name):
                reg = self.registry(doc)
                self.assert_refused_once(reg, PRESET_PATH, reason, secret=secret)

    def test_refuses_home_only_unknown_and_invalid_settings(self):
        cases = [
            ("schema-field", {"schema": "openwiz.settings.v1"}, "private"),
            ("version-field", {"version": 1}, "private"),
            ("changed-at-field", {"changed_at": "2030-01-15T00:00:00Z"}, "private"),
            ("changed-by-field", {"changed_by": "fill"}, "private"),
            ("history-field", {"history": []}, "private"),
            ("unknown-setting", {"custom": True}, 'unknown settings field "custom"'),
            ("unknown-role", {"roles": {"manager": "not set"}}, 'unknown role "manager"'),
            ("reviewer-follows", {"roles": {"reviewer": "follows builder"}}, "reviewer"),
            ("same-family-reviewer", {"roles": {"builder": {"harness": "claude-code", "model": "claude-opus-5-5", "effort": "medium"}, "reviewer": {"harness": "claude-code", "model": "claude-sonnet-5-5", "effort": "medium"}}}, "cross-family"),
            ("same-family-fallback", {"roles": {"builder": {"harness": "codex", "model": "gpt-6.2-sol", "effort": "medium"}, "reviewer": {"harness": "claude-code", "model": "claude-opus-5-5", "effort": "medium", "fallback": [{"harness": "codex", "model": "gpt-6.2-sol", "effort": "high"}]}}}, "cross-family"),
            ("overflow-reviewer", {"hosts": {"overflow": {"serves": "reviewer", "host": "preset-driver"}}}, "overflow"),
            ("max-agents-bool", {"hosts": {"max_agents": True}}, "max_agents"),
            ("channels-t3-false", {"channels": {"t3": False}}, "t3"),
            ("updates-auto", {"updates": "auto"}, "updates"),
            ("telemetry-string", {"telemetry": "off"}, "telemetry"),
        ]
        for name, settings, reason in cases:
            with self.subTest(case=name):
                reg = self.registry({**VALID_PRESET, "settings": settings})
                self.assert_refused_once(reg, PRESET_PATH, reason)

    def test_refuses_unlisted_and_wrong_category_pieces(self):
        broken_drivers = V3_POLICY["preset_public_pieces"]["broken"]
        cases = [
            ("unlisted-driver", {**VALID_PRESET, **broken_drivers}, 'not a listing'),
            ("unlisted-harness", {**VALID_PRESET, "harnesses": ["unlisted-harness"]}, 'not a listing'),
            ("unlisted-skill", {**VALID_PRESET, "skills": ["unlisted-skill"]}, 'not a listing'),
            ("unlisted-loop", {**VALID_PRESET, "loops": ["unlisted-loop"]}, 'not a listing'),
            ("wrong-category-driver", {**VALID_PRESET, "drivers": ["preset-skill"]}, 'category is "skill", not "driver"'),
            ("wrong-category-factory", {**VALID_PRESET, "loops": ["example-factory"]}, 'category is "factory", not "loop"'),
            ("unlisted-settings-driver", {**VALID_PRESET, "settings": {"drivers": {"unlisted-driver": True}}}, 'not a listing'),
            ("unlisted-hosts-home", {**VALID_PRESET, "settings": {"hosts": {"home": {"builder": "unlisted-driver"}}}}, 'not a listing'),
            ("unlisted-hosts-overflow", {**VALID_PRESET, "settings": {"hosts": {"overflow": {"serves": "builder", "host": "unlisted-driver"}}}}, 'not a listing'),
        ]
        for name, doc, reason in cases:
            with self.subTest(case=name):
                reg = self.registry(doc)
                self.assert_refused_once(reg, PRESET_PATH, reason)

        v1_driver = {
            "name": "Local driver",
            "summary": "Synthetic v1 driver listing.",
            "tags": ["driver", "local"],
            "url": "https://example.com/local",
            "plugs_into": "OpenWiz",
            "publisher": "example-publisher",
            "stage": "available",
            "status": "listed",
        }
        v1_tool = {**v1_driver, "name": "Tool", "tags": ["mcp-server"], "url": "https://example.com/tool"}
        reg = self.registry({**VALID_PRESET, "drivers": ["local"], "settings": {"drivers": {"local": True}}},
                            extra_listings={"local": v1_driver, "v1-tool": v1_tool})
        self.assertEqual(run_check("check", cwd=reg).returncode, 0)
        reg_bad = self.registry({**VALID_PRESET, "drivers": ["v1-tool"]}, extra_listings={"v1-tool": v1_tool})
        self.assert_refused_once(reg_bad, PRESET_PATH, "not a driver listing")

    def test_check_py_runs_preset_check_on_every_file_in_presets(self):
        second_listing = {
            "category": "factory",
            "name": "Second factory",
            "plugs_into": "An example OpenWiz factory",
            "preset": "presets/second-factory.json",
            "publisher": "example-publisher",
            "stage": "available",
            "status": "listed",
            "summary": "A second synthetic factory listing.",
            "tags": ["example"],
            "url": "https://example.com/second-factory",
        }
        reg = self.registry(VALID_PRESET, include_readme=True, extra_listings={"second-factory": second_listing})
        second_path = "presets/second-factory.json"
        (reg / second_path).write_text(json.dumps({**VALID_PRESET, "drivers": ["unlisted-driver"]}) + "\n")
        result = run_check("check", cwd=reg)
        lines = lines_of(result)
        self.assertEqual((result.returncode, result.stderr, len(lines)), (1, "", 1), result.stdout)
        self.assertTrue(lines[0].startswith(second_path + ": "), lines)
        self.assertIn("not a listing", lines[0])

        (reg / second_path).write_text(json.dumps(VALID_PRESET) + "\n")
        self.assertEqual(run_check("check", cwd=reg).returncode, 0)

        (reg / "presets" / "README.md").write_text("# Presets\nToken " + "gh" + "p_" + "A1b2" * 9 + "\n")
        leaky = run_check("check", cwd=reg)
        self.assertEqual(leaky.returncode, 1)
        self.assertTrue(any(line.startswith("presets/README.md: ") for line in lines_of(leaky)), leaky.stdout)

        (reg / "presets" / "README.md").write_text("# Presets\n")
        (reg / "presets" / "notes.txt").write_text("not a preset\n")
        stray = run_check("check", cwd=reg)
        self.assertEqual(stray.returncode, 1)
        self.assertTrue(any(line.startswith("presets/notes.txt: ") for line in lines_of(stray)), stray.stdout)

    def test_readme_example_preset_passes_check(self):
        readme = ROOT / "presets" / "README.md"
        self.assertTrue(readme.is_file(), "presets/README.md must exist")
        blocks = re.findall(r"```json\n(.*?)\n```", readme.read_text(), re.S)
        self.assertTrue(blocks, "presets/README.md must include a JSON example")
        example = json.loads(blocks[0])
        reg = self.registry(example, include_readme=True)
        result = run_check("check", cwd=reg)
        self.assertEqual((result.returncode, result.stderr), (0, ""), result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
