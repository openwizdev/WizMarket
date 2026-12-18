import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "check" / "check.py"
FIXTURES = ROOT / "fixtures"
SYNTHETIC_COMMIT = "d" * 40
FALSE_VERIFIED_FIX = "fix: drop status to listed, or add the proof"

BROKEN = {
    "unknown-field": ("listings/example-tool.json", 'unknown field "price"'),
    "being-built-without-link": ("listings/example-harness.json", '"being-built" needs links'),
    "name-final-newline": ("listings/example-tool.json", '"name" must be one line'),
    "tag-final-newline": ("listings/example-tool.json", '"tags" must be'),
    "publisher-final-newline": ("listings/example-tool.json", '"publisher" must be a GitHub login'),
    "source-final-newline": ("listings/example-skill.json", '"proof.source" must be'),
    "url-port-out-of-range": ("listings/example-tool.json", '"url" must be an https:// URL'),
    "url-bad-host": ("listings/example-tool.json", '"url" must be an https:// URL'),
    "url-last-label-hex": ("listings/example-tool.json", '"url" must be an https:// URL'),
    "url-last-label-hex-upper": ("listings/example-tool.json", '"url" must be an https:// URL'),
    "url-last-label-hex-empty": ("listings/example-tool.json", '"url" must be an https:// URL'),
    "link-url-last-label-hex": ("listings/example-tool.json", '"links[0].url" must be an https:// URL'),
    "url-punycode-malformed": ("listings/example-tool.json", '"url" must be an https:// URL'),
    "url-punycode-undecodable": ("listings/example-tool.json", '"url" must be an https:// URL'),
    "url-punycode-mapped": ("listings/example-tool.json", '"url" must be an https:// URL'),
    "link-url-punycode-malformed": ("listings/example-tool.json", '"links[0].url" must be an https:// URL'),
    "verified-without-proof": ("listings/example-driver.json", '"verified" needs proof'),
    "listed-with-proof": ("listings/example-skill.json", '"listed" has no proof'),
    "bad-id": ("listings/Example_Tool.json", '"Example_Tool" is not a valid id'),
    "repeated-key": ("listings/example-tool.json", 'key "status" appears twice'),
    "false-verified-driver-skill-proof": ("listings/example-driver.json", "proof must hold exactly receipt"),
    "false-verified-harness-missing-receipt": ("listings/example-harness.json", "is not there"),
    "false-verified-skill-receipt-proof": ("listings/example-skill.json", "proof must hold exactly check, source"),
    "false-verified-other-kind": ("listings/example-tool.json", "no tag with a test"),
    "false-verified-driver-and-skill-one-proof": ("listings/example-driver-kit.json", "proof must hold exactly check, receipt, source"),
    "receipt-4-of-5": ("receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt", "line 11 must be"),
    "receipt-names-another-listing": ("receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt", 'line 1 must be "# listing: example-driver"'),
    "receipt-lines-out-of-order": ("receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt", "line 11 must be"),
    "receipt-token-line-other-text": ("receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt", "line 13 must be"),
    "receipt-raw-note-id": ("receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt", "line 10 must be"),
}
FALSE_VERIFIED = {name for name in BROKEN if name.startswith(("false-verified", "receipt-", "verified-"))}
NAME_AND_URL_BOTH_END_IN_A_NEWLINE = {"name-final-newline": 2}

DRIVER_RECEIPT = FIXTURES / "valid/verified-driver/receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt"


def run(*args, cwd, env=None):
    return subprocess.run([sys.executable, "-I", str(CHECK), *args], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=120)


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def failures(result):
    return [line for line in result.stdout.splitlines() if line]


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def registry(self, *folders, commit=True):
        reg = self.tmp / "registry"
        for folder in folders:
            shutil.copytree(FIXTURES / folder, reg, dirs_exist_ok=True)
        if commit:
            git(reg, "init", "-q", "-b", "main")
            git(reg, "add", "-A")
            git(reg, "commit", "-q", "-m", "registry")
            git(reg, "update-ref", "refs/remotes/origin/main", "HEAD")
        return reg

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


class Fixtures(unittest.TestCase):
    def test_every_fixture_is_in_a_table(self):
        self.assertEqual(sorted(p.name for p in (FIXTURES / "broken").iterdir()), sorted(BROKEN))
        self.assertEqual(len(list((FIXTURES / "valid").iterdir())), 6)

    def test_valid_fixtures_are_accepted(self):
        for folder in sorted((FIXTURES / "valid").iterdir()):
            with self.subTest(folder.name):
                result = run("check", cwd=folder)
                self.assertEqual((result.returncode, len(failures(result))), (0, 1), result.stdout)
                self.assertRegex(result.stdout, r"^check: ok, \d+ listings and \d+ receipts checked\n$")

    def test_broken_fixtures_are_refused_for_their_reason(self):
        for name, (path, reason) in BROKEN.items():
            with self.subTest(name):
                result = run("check", cwd=FIXTURES / "broken" / name)
                lines = failures(result)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertEqual(len(lines), NAME_AND_URL_BOTH_END_IN_A_NEWLINE.get(name, 1), result.stdout)
                self.assertTrue(lines[0].startswith(path + ": "), lines)
                self.assertIn(reason, lines[0])
                self.assertTrue(all("; fix: " in line for line in lines), lines)
                if name in FALSE_VERIFIED:
                    self.assertTrue(lines[0].endswith(FALSE_VERIFIED_FIX), lines[0])


class Rules(Temp):
    def test_receipt_file_name_must_match_its_date_and_driver_commit(self):
        reg = self.registry("valid/verified-driver", commit=False)
        receipt = reg / "receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt"
        receipt.write_text(receipt.read_text().replace("# date: 2026-11-01", "# date: 2026-11-02"))
        lines = failures(run("check", cwd=reg))
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("file name must be 2026-11-02-aaaaaaaaaaaa.txt", lines[0])

    def test_privacy_scan_refuses_tokens_ids_and_machine_paths(self):
        token = "gh" + "p_" + "A1b2" * 9
        planted = {
            "summary": ("listing", f"Uses {token} to sign in.", "a token"),
            "login": ("listing", "Your login under /home/example-user/.config", "a machine path"),
            "plugs_into": ("listing", "Thread thr_" + "a1b2c3d4e5 of a fleet", "a private id"),
            "host": ("receipt", "C:\\Users\\example\\host", "a machine path"),
        }
        for field, (where, value, label) in planted.items():
            with self.subTest(field):
                reg = self.registry("valid/verified-driver", commit=False)
                if where == "listing":
                    path = reg / "listings/example-driver.json"
                    data = json.loads(path.read_text())
                    data[field] = value
                    path.write_text(json.dumps(data))
                else:
                    receipt = reg / "receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt"
                    receipt.write_text(receipt.read_text().replace("# host: example-host", "# host: " + value))
                result = run("check", cwd=reg)
                lines = failures(result)
                self.assertEqual((result.returncode, len(lines)), (1, 1), lines)
                self.assertIn(f"looks like {label}", lines[0])
                self.assertNotIn(value, result.stdout)

    def test_receipt_edit_or_delete_against_a_base_is_refused(self):
        reg = self.registry("valid/verified-driver")
        receipt = reg / "receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt"
        self.write(reg / "receipts/example-driver/2026-11-02-aaaaaaaaaaaa.txt",
                   receipt.read_text().replace("# date: 2026-11-01", "# date: 2026-11-02"))
        self.assertEqual(run("check", "--base", "HEAD", cwd=reg).returncode, 0)
        receipt.write_text(receipt.read_text().replace("Harness 1.0", "Harness 1.1"))
        edited = failures(run("check", "--base", "HEAD", cwd=reg))
        self.assertEqual(len(edited), 1, edited)
        self.assertIn("a merged receipt never changes", edited[0])
        receipt.unlink()
        deleted = failures(run("check", "--base", "HEAD", cwd=reg))
        self.assertTrue(any("a merged receipt never changes" in line for line in deleted), deleted)

    def test_symlinked_listing_is_refused(self):
        reg = self.registry("valid/listed-available", commit=False)
        (reg / "listings/example-tool.json").rename(self.tmp / "outside.json")
        (reg / "listings/example-tool.json").symlink_to(self.tmp / "outside.json")
        lines = failures(run("check", cwd=reg))
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("must be a regular file", lines[0])

    def test_idna2008_labels_beyond_unicode_3_2_are_accepted(self):
        reg = self.registry("valid/listed-available", commit=False)
        path = reg / "listings/example-tool.json"
        data = json.loads(path.read_text())
        data["url"] = "https://xn--d5b4e9a9e.xn--54b7fta0cc/"
        data["links"] = [{"label": "Chillu", "url": "https://xn--6yccdefg.example.com/"}]
        path.write_text(json.dumps(data, indent=2) + "\n")
        accepted = run("check", cwd=reg)
        self.assertEqual(accepted.returncode, 0, accepted.stdout)
        self.assertRegex(accepted.stdout, r"^check: ok, 1 listings and 0 receipts checked\n$")
        data["url"] = "https://xn--e28h.example.com/"
        del data["links"]
        path.write_text(json.dumps(data, indent=2) + "\n")
        refused = run("check", cwd=reg)
        lines = failures(refused)
        self.assertEqual(refused.returncode, 1, refused.stdout)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('"url" must be an https:// URL', lines[0])

    def test_idna2008_bidi_class_and_casefold_follow_the_current_unicode(self):
        reg = self.registry("valid/listed-available", commit=False)
        path = reg / "listings/example-tool.json"
        data = json.loads(path.read_text())
        cases = (
            ("arabic letter from after Unicode 3.2", "https://xn--ngb60d.example.com/", True),
            ("hebrew mark from after Unicode 3.2", "https://xn--tcb5g.example.com/", True),
            ("cherokee letter that IDNA2008 casefold keeps", "https://xn--lce.example.com/", True),
            ("right-to-left label with a left-to-right letter", "https://xn--ngb28p.example.com/", False),
            ("cherokee letter that casefold maps away", "https://xn--tce.example.com/", False),
            ("old hangul jamo", "https://xn--hk9a.example.com/", False),
            ("unassigned code point", "https://xn--mce.example.com/", False),
            ("capital letter that casefold maps", "https://xn--wma.example.com/", False),
            ("leading combining mark", "https://xn--z0b.example.com/", False),
            ("variation selector", "https://xn--cd36e.example.com/", False),
            ("nko lajanyalan", "https://xn--ytb.example.com/", False),
            ("zero width joiner", "https://xn--1ug.example.com/", False),
        )
        for name, url, ok in cases:
            with self.subTest(name):
                data["url"] = url
                path.write_text(json.dumps(data, indent=2) + "\n")
                result = run("check", cwd=reg)
                if ok:
                    self.assertEqual(result.returncode, 0, result.stdout)
                    self.assertRegex(result.stdout, r"^check: ok, 1 listings and 0 receipts checked\n$")
                else:
                    lines = failures(result)
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertEqual(len(lines), 1, lines)
                    self.assertIn('"url" must be an https:// URL', lines[0])


class Index(Temp):
    def test_index_of_the_valid_fixtures_is_the_contract_example(self):
        reg = self.registry(*(f"valid/{p.name}" for p in (FIXTURES / "valid").iterdir()))
        result = run("index", cwd=reg)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        head = git(reg, "rev-parse", "HEAD")
        self.assertEqual(json.loads(result.stdout)["commit"], head)
        self.assertEqual(result.stdout.replace(head, SYNTHETIC_COMMIT), (FIXTURES / "index.json").read_text())

    def test_index_reads_head_and_refuses_an_unsafe_checkout(self):
        reg = self.registry("valid/listed-available", "valid/verified-driver")
        cases = {
            "untracked": lambda: self.write(reg / "listings/new-tool.json", "{}"),
            "uncommitted": lambda: (reg / "listings/example-tool.json").write_text("{}"),
            "not on origin/main": lambda: git(reg, "commit", "-q", "--allow-empty", "-m", "ahead"),
        }
        for name, change in cases.items():
            with self.subTest(name):
                change()
                result = run("index", cwd=reg)
                self.assertEqual((result.returncode, result.stdout), (1, ""), result.stdout)
                self.assertIn("index:", result.stderr)
                git(reg, "reset", "-q", "--hard", "origin/main")
                git(reg, "clean", "-qfd")
        self.assertEqual(run("index", cwd=reg).returncode, 0)

    def test_index_refuses_a_head_that_fails_check(self):
        reg = self.registry("broken/receipt-4-of-5")
        result = run("index", cwd=reg)
        self.assertEqual((result.returncode, result.stdout.count("\n")), (1, 1), result.stdout)
        self.assertIn("line 11 must be", result.stdout)


class Skill(Temp):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        source = self.tmp / "remote/example-owner/example-skills"
        source.mkdir(parents=True)
        git(source, "init", "-q", "-b", "main")
        self.write(source / "check.py", "import os, sys\n"
                   "assert 'PLANTED_SECRET' not in os.environ, 'secret leaked'\n"
                   "assert set(os.environ) <= {'PATH', 'HOME', 'PWD', 'SHLVL', '_', 'LC_CTYPE'}, sorted(os.environ)\n"
                   "sys.exit(int(open('result').read()))\n")
        self.commits = {}
        for name, code in (("passes", "0"), ("fails", "1")):
            self.write(source / "result", code)
            git(source, "add", "-A")
            git(source, "commit", "-q", "-m", name)
            self.commits[name] = git(source, "rev-parse", "HEAD")
        self.source_base = (self.tmp / "remote").as_uri()
        self.home.mkdir()
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "PLANTED_SECRET": "x"}

    def skill_registry(self, commit, check="python3 check.py"):
        reg = self.registry("valid/verified-skill", commit=False)
        path = reg / "listings/example-skill.json"
        data = json.loads(path.read_text())
        data["proof"] = {"source": f"example-owner/example-skills@{commit}", "check": check}
        path.write_text(json.dumps(data))
        return reg

    def skill(self, reg, *args, env=None):
        return run("skill", "--source-base", self.source_base, *args, "example-skill", cwd=reg, env=env or self.env)

    def test_skill_check_passes_only_at_a_passing_commit(self):
        passing = self.skill(self.skill_registry(self.commits["passes"]))
        self.assertEqual(passing.returncode, 0, passing.stdout + passing.stderr)
        self.assertIn("skill example-skill: pass", passing.stdout)
        shutil.rmtree(self.tmp / "registry")
        failing = self.skill(self.skill_registry(self.commits["fails"]))
        self.assertEqual(failing.returncode, 1, failing.stdout + failing.stderr)
        self.assertIn("skill example-skill: refused, the check exited 1", failing.stdout)

    def test_skill_check_refuses_a_missing_commit_and_a_timeout(self):
        missing = self.skill(self.skill_registry("e" * 40))
        self.assertEqual(missing.returncode, 1)
        self.assertIn("is not in", missing.stdout)
        shutil.rmtree(self.tmp / "registry")
        reg = self.skill_registry(self.commits["passes"], check="sleep 30")
        slow = self.skill(reg, "--timeout", "1")
        self.assertEqual(slow.returncode, 1)
        self.assertIn("did not finish in 1 seconds", slow.stdout)

    def test_changed_skills_lists_added_or_changed_skill_listings(self):
        reg = self.registry("valid/listed-available", "valid/verified-skill")
        base = git(reg, "rev-parse", "HEAD")
        self.assertEqual(run("changed-skills", base, cwd=reg).stdout, "")
        shutil.copytree(FIXTURES / "valid/verified-driver-and-skill", reg, dirs_exist_ok=True)
        tool = reg / "listings/example-tool.json"
        tool.write_text(tool.read_text().replace("A synthetic tool", "A tool"))
        git(reg, "add", "-A")
        git(reg, "commit", "-q", "-m", "change")
        self.assertEqual(run("changed-skills", base, cwd=reg).stdout, "example-driver-kit\n")

    def ident_registry(self, check):
        reg = self.skill_registry(self.commits["passes"], check=check)
        self.write(reg / ".gitattributes", "listings/*.json ident\n")
        git(reg, "init", "-q", "-b", "main")
        git(reg, "add", "-A")
        git(reg, "commit", "-q", "-m", "registry")
        listing = reg / "listings/example-skill.json"
        listing.unlink()
        git(reg, "checkout", "--", "listings/example-skill.json")
        self.assertIn("$Id: ", listing.read_text(), "the checkout attribute did not rewrite the command")
        return reg

    def test_mk13_r2_skill_runs_the_commits_command_not_the_checkouts(self):
        reg = self.ident_registry("test '$Id$' = '$'Id'$'")
        self.assertEqual(run("check", "--rev", "HEAD", cwd=reg).returncode, 0)
        result = self.skill(reg, "--rev", "HEAD")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("skill example-skill: pass", result.stdout)

    def test_mk13_r2_the_skill_job_discovers_and_runs_the_commits_listing(self):
        reg = self.ident_registry("test '$Id$' = '$'Id'$'")
        for folder in ("check", "schema"):
            shutil.copytree(ROOT / folder, self.tmp / "trusted" / folder)
        shim = self.tmp / "shim/sudo"
        self.write(shim, '#!/bin/bash\n[ "$1" = -n ] && shift\nargs=()\nwhile [ $# -gt 0 ]; do\n'
                   '  if [ "$1" = --isolate ]; then shift 2; args+=(--source-base "$SOURCE_BASE")\n'
                   '  else args+=("$1"); shift; fi\ndone\nexec "${args[@]}"\n')
        shim.chmod(0o755)
        steps = workflow_steps()["skill"]
        step = [s["run"] for s in steps if s["name"].startswith("Run the skill's check at its pinned commit")]
        self.assertEqual(len(step), 1)
        empty = git(reg, "hash-object", "-t", "tree", "/dev/null")
        found = run("changed-skills", empty, cwd=reg)
        self.assertEqual(found.stdout, "example-skill\n", found.stdout + found.stderr)
        env = {"PATH": f"{shim.parent}:{os.environ['PATH']}", "HOME": str(self.home), "ID": "example-skill",
               "SOURCE_BASE": self.source_base}
        result = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step[0]], cwd=reg, env=env,
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("skill example-skill: pass", result.stdout)

RECEIPT = "receipts/example-driver/2026-11-01-aaaaaaaaaaaa.txt"
WORKFLOW = ROOT / ".github/workflows/check.yml"
REQUIRE_ISOLATION = os.environ.get("WIZMARKET_REQUIRE_ISOLATION") == "1"


def edit_json(path, change):
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


class Review(Temp):
    """One case per finding of the review at c76e9d4 (R3 to R9)."""

    def refused(self, reg, *texts, count=1):
        result = run("check", cwd=reg)
        lines = failures(result)
        self.assertEqual((result.returncode, result.stderr, len(lines)), (1, "", count), result.stdout + result.stderr)
        for text in texts:
            self.assertIn(text, lines[0])
        self.assertTrue(all("; fix: " in line for line in lines), lines)
        return result

    def test_r3_version_and_stop_lines_are_the_kits_passing_forms(self):
        for n, old, new in ((9, "pass version: openwiz:records v1, and the schema is driver v1", "pass version: fine"),
                            (12, "pass stop: the run ended, and a wake after it is refused", "pass stop: it stopped")):
            with self.subTest(line=n):
                reg = self.registry("valid/verified-driver", commit=False)
                receipt = reg / RECEIPT
                self.assertIn(old + "\n", receipt.read_text())
                receipt.write_text(receipt.read_text().replace(old, new))
                result = self.refused(reg, f"line {n} must be")
                self.assertTrue(failures(result)[0].endswith(FALSE_VERIFIED_FIX))
                shutil.rmtree(reg)

    def test_r4_diagnostics_never_repeat_private_paths_or_keys(self):
        planted = "thr_syn-planted_4"
        cases = {
            "unknown key": lambda reg: edit_json(reg / "listings/example-tool.json", lambda d: d.update({planted: 1})),
            "repeated key": lambda reg: (reg / "listings/example-tool.json").write_text(
                (reg / "listings/example-tool.json").read_text().replace("{", f'{{"{planted}": 1, "{planted}": 2,', 1)),
            "file name": lambda reg: (reg / "listings/example-tool.json").rename(reg / f"listings/{planted}.json"),
            "receipt folder": lambda reg: self.write(reg / f"receipts/{planted}/x.txt", "x\n"),
            "line break in a name": lambda reg: (reg / "listings/example-tool.json").rename(
                reg / "listings/example\ntool.json"),
        }
        for name, plant in cases.items():
            with self.subTest(name):
                reg = self.registry("valid/listed-available", commit=False)
                plant(reg)
                result = run("check", cwd=reg)
                self.assertEqual((result.returncode, result.stderr), (1, ""), result.stdout + result.stderr)
                self.assertNotIn(planted, result.stdout)
                self.assertNotIn("example\ntool", result.stdout)
                self.assertTrue(all("; fix: " in line for line in failures(result)), result.stdout)
                shutil.rmtree(reg)

    def test_r10_v2_package_diagnostics_never_repeat_a_private_repository(self):
        planted = "thr_syn-planted_4"
        repository = f"example-owner/{planted}"
        cases = {
            "asset URL": ("v2/valid/listed-driver", "pinned-driver.json", False,
                          "not a release asset of the listed repository"),
            "receipt": ("v2/valid/verified-driver", "verified-pinned.json", True,
                        'the receipt\'s "# driver:" line must name'),
        }
        for name, (folder, listing, match_asset, reason) in cases.items():
            with self.subTest(name):
                reg = self.registry(folder, commit=False)
                path = reg / "listings" / listing
                data = json.loads(path.read_text())
                data["package"]["repository"] = repository
                if match_asset:
                    data["package"]["asset_url"] = ("https://github.com/" + repository
                                                    + "/releases/download/v1.0.0/driver.tar.gz")
                path.write_text(json.dumps(data, indent=2) + "\n")
                result = run("check", cwd=reg)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(reason, result.stdout)
                self.assertNotIn(planted, result.stdout)
                self.assertNotIn(repository, result.stdout)
                shutil.rmtree(reg)

    def test_r4_privacy_scan_finds_every_documented_id_shape(self):
        shapes = ["thr_s", "thr_syn-a_b-c", "thr_9" + "x" * 60, "prj_syn1", "proj_syn1", "mch_syn1", "usr_syn1",
                  "acct_syn1", "auto_syn1", "cr_0a1b2c3d-4e5f", "sess_synabcdef"]
        for shape in shapes:
            with self.subTest(shape):
                reg = self.registry("valid/listed-available", commit=False)
                edit_json(reg / "listings/example-tool.json", lambda d: d.update({"plugs_into": f"Fleet {shape} here"}))
                result = self.refused(reg, "looks like a private id")
                self.assertNotIn(shape, result.stdout)
                shutil.rmtree(reg)

    def test_r4_a_referenced_receipt_failing_the_scan_names_the_false_verified_fix(self):
        reg = self.registry("valid/verified-driver", commit=False)
        receipt = reg / RECEIPT
        receipt.write_text(receipt.read_text().replace("# host: example-host", "# host: /home/planted/host"))
        result = self.refused(reg, "looks like a machine path")
        self.assertTrue(failures(result)[0].endswith(FALSE_VERIFIED_FIX), result.stdout)

    def test_r5_every_receipt_is_checked_whether_or_not_a_listing_names_it(self):
        reg = self.registry("valid/listed-available", commit=False)
        self.write(reg / "receipts/example-tool/2026-11-01-aaaaaaaaaaaa.txt", "one line\n")
        self.refused(reg, "receipts/example-tool/2026-11-01-aaaaaaaaaaaa.txt: ", "must be exactly 14 lines")
        shutil.rmtree(reg)
        reg = self.registry("valid/listed-available", "valid/verified-driver", commit=False)
        edit_json(reg / "listings/example-driver.json", lambda d: (d.pop("proof"), d.update({"status": "listed"})))
        result = run("check", cwd=reg)
        self.assertEqual(result.stdout, "check: ok, 2 listings and 1 receipts checked\n", result.stdout)

    def test_r6_a_wrong_value_type_gets_its_file_and_fix_never_a_traceback(self):
        values = [5, None, True, "text", [], {}, [5], {"a": 1}, [["x"]]]
        for folder in ("valid/verified-driver", "valid/verified-skill", "valid/listed-being-built"):
            for field in ("name", "summary", "tags", "url", "plugs_into", "publisher", "stage", "login", "links",
                          "status", "proof"):
                for value in values:
                    with self.subTest(folder=folder, field=field, value=value):
                        reg = self.registry(folder, commit=False)
                        path = next((reg / "listings").iterdir())
                        edit_json(path, lambda d: d.update({field: value}))
                        result = run("check", cwd=reg)
                        self.assertEqual(result.stderr, "")
                        lines = failures(result)
                        if result.returncode:
                            self.assertTrue(lines and all("; fix: " in line for line in lines), result.stdout)
                        shutil.rmtree(reg)
        reg = self.registry("valid/verified-driver", commit=False)
        edit_json(reg / "listings/example-driver.json", lambda d: d.update({"tags": 5}))
        self.refused(reg, "listings/example-driver.json: ", '"tags" must be')

    def test_r7_index_refuses_ignored_files_and_an_ambiguous_origin_main(self):
        reg = self.registry("valid/listed-available")
        self.write(reg / ".git/info/exclude", "scratch.txt\n")
        self.write(reg / "scratch.txt", "scratch\n")
        result = run("index", cwd=reg)
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stdout)
        (reg / "scratch.txt").unlink()
        self.assertEqual(run("index", cwd=reg).returncode, 0)
        git(reg, "commit", "-q", "--allow-empty", "-m", "ahead")
        git(reg, "tag", "origin/main")
        result = run("index", cwd=reg)
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stdout)
        self.assertIn("not origin/main or an ancestor", result.stderr)

    def test_r8_an_unpaired_surrogate_is_refused_by_check_and_index_alike(self):
        for where in ("value", "key"):
            with self.subTest(where):
                reg = self.registry("valid/listed-available", commit=False)
                path = reg / "listings/example-tool.json"
                text = path.read_text()
                path.write_text(text.replace('"Example tool"', '"Example \\ud800 tool"') if where == "value"
                                else text.replace("{", '{"\\udc00": 1,', 1))
                self.assertNotEqual(path.read_text(), text)
                git(reg, "init", "-q", "-b", "main")
                git(reg, "add", "-A")
                git(reg, "commit", "-q", "-m", "registry")
                git(reg, "update-ref", "refs/remotes/origin/main", "HEAD")
                self.refused(reg, "listings/example-tool.json: ", "unpaired surrogate")
                index = run("index", cwd=reg)
                self.assertEqual((index.returncode, failures(index)), (1, failures(run("check", cwd=reg))),
                                 index.stdout + index.stderr)
                self.assertIn("index: HEAD does not pass check", index.stderr)
                self.assertNotIn("Traceback", index.stderr)
                shutil.rmtree(reg)


class SkillSandbox(Skill):
    """R2: the skill's check never reaches the verifier's config, output, processes or files."""

    def marker_check(self, marker, detach=""):
        return f"{detach} python3 -c 'import time; time.sleep(300)' {marker} >/dev/null 2>&1 & exit 0"

    def assertGone(self, marker):
        found = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True).stdout.split()
        for pid in found:
            subprocess.run(["sudo", "-n", "kill", "-9", pid], capture_output=True)
            subprocess.run(["kill", "-9", pid], capture_output=True)
        self.assertEqual(found, [], f"{marker} still runs")

    def test_source_acquisition_ignores_the_verifiers_git_config_and_env(self):
        hooks, marker = self.tmp / "hooks", self.tmp / "hook-ran"
        self.write(hooks / "post-checkout", f"#!/bin/sh\ntouch '{marker}'\n")
        (hooks / "post-checkout").chmod(0o755)
        self.write(self.home / ".gitconfig", f"[core]\n\thooksPath = {hooks}\n")
        env = {**self.env, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(hooks)}
        result = self.skill(self.skill_registry(self.commits["passes"]), env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(marker.exists(), "the verifier's git config ran a hook during source acquisition")

    def test_mk13_r2_replayed_output_holds_neither_workflow_command_format(self):
        cases = (("::", "echo '::error::planted'; echo '  ::set-output name=x::y'", r":\x3aerror:\x3aplanted"),
                 ("##[", "echo 'text ##[error]planted'; echo '###[set-output name=x;]y'", r"text #\x23[error]planted"))
        for form, check, shown in cases:
            with self.subTest(form):
                shutil.rmtree(self.tmp / "registry", ignore_errors=True)
                result = self.skill(self.skill_registry(self.commits["passes"], check=check))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn(form, result.stdout + result.stderr)
                self.assertIn("  | " + shown + "\n", result.stdout)

    def test_processes_the_check_started_end_with_it(self):
        marker = "wizmarket-marker-" + os.urandom(4).hex()
        result = self.skill(self.skill_registry(self.commits["passes"], check=self.marker_check(marker)))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertGone(marker)


def isolation_available():
    probe = ["sudo", "-n", "unshare", "--pid", "--fork", "--kill-child", "--mount-proc", "--net", "--", "true"]
    try:
        return subprocess.run(probe, capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class IsolatedSkill(SkillSandbox):
    """R2 under --isolate, as CI runs it: root launches, the check runs as another user in fresh namespaces."""

    def setUp(self):
        if not isolation_available():
            if REQUIRE_ISOLATION:
                self.fail("WIZMARKET_REQUIRE_ISOLATION=1 but sudo -n unshare is not available")
            self.skipTest("needs sudo -n and unshare (CI sets WIZMARKET_REQUIRE_ISOLATION=1)")
        super().setUp()
        self.tmp.chmod(0o755)

    def skill(self, reg, *args, env=None):
        env = env or self.env
        launch = ["sudo", "-n", "env", "-i", *(f"{k}={v}" for k, v in env.items()), sys.executable, "-I", str(CHECK),
                  "skill", "--isolate", "nobody", "--source-base", self.source_base, *args, "example-skill"]
        return subprocess.run(launch, cwd=reg, capture_output=True, text=True, timeout=120)

    def test_isolated_check_passes_and_fails_by_its_commit(self):
        self.test_skill_check_passes_only_at_a_passing_commit()

    def test_isolated_check_has_no_network(self):
        probe = ("python3 -c \"import socket, sys; s = socket.socket(); s.settimeout(5); "
                 "sys.exit(0 if s.connect_ex(('1.1.1.1', 53)) else 1)\"")
        result = self.skill(self.skill_registry(self.commits["passes"], check=probe))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_isolated_check_cannot_touch_the_registry_or_see_the_verifier(self):
        reg = self.tmp / "registry"
        listing = reg / "listings/example-skill.json"
        source = self.tmp / "remote/example-owner/example-skills"
        self.write(source / "attack.sh", f"echo planted >> '{listing}'; touch '{reg}/listings/planted.json'\n"
                   f"test ! -e /proc/{os.getpid()} && kill -0 1 && ! kill -0 {os.getpid()}\n")
        git(source, "add", "-A")
        git(source, "commit", "-q", "-m", "attack")
        self.skill_registry(git(source, "rev-parse", "HEAD"), check="sh attack.sh")
        before = listing.read_bytes()
        result = self.skill(reg)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(listing.read_bytes(), before)
        self.assertFalse((reg / "listings/planted.json").exists())

    def test_isolated_processes_end_even_when_detached(self):
        marker = "wizmarket-marker-" + os.urandom(4).hex()
        result = self.skill(self.skill_registry(self.commits["passes"], check=self.marker_check(marker, "setsid")))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertGone(marker)

    def test_isolated_timeout_tears_down(self):
        marker = "wizmarket-marker-" + os.urandom(4).hex()
        reg = self.skill_registry(self.commits["passes"],
                                  check=f"setsid python3 -c 'import time; time.sleep(300)' {marker} & sleep 30")
        result = self.skill(reg, "--timeout", "2")
        self.assertEqual(result.returncode, 1)
        self.assertIn("did not finish in 2 seconds", result.stdout)
        self.assertGone(marker)


V2 = FIXTURES / "v2"
V2_VALID = ["listed-driver", "verified-driver", "verified-harness"]
V2_BROKEN = {
    "malformed-package": ("listings/pinned-driver.json", '"package" must hold exactly'),
    "malformed-key-host": ("listings/pinned-driver.json", '"key_host.origin" is not the shape'),
    "key-host-without-package": ("listings/pinned-driver.json", '"key_host" needs a package block'),
    "package-other-kind": ("listings/example-tool.json", '"package" is only for a listing tagged driver or harness'),
    "asset-not-release": ("listings/pinned-driver.json", "not a release asset of the listed repository"),
    "verified-other-commit": ("listings/verified-pinned.json", 'the receipt\'s "# driver:" line must name'),
    "verified-other-kit": ("listings/verified-pinned.json", 'the receipt\'s "# kit:" line must be'),
}


class V2Fixtures(unittest.TestCase):
    def test_every_v2_fixture_is_in_a_table(self):
        self.assertEqual(sorted(p.name for p in (V2 / "broken").iterdir()), sorted(V2_BROKEN))
        self.assertEqual(sorted(p.name for p in (V2 / "valid").iterdir()), V2_VALID)

    def test_valid_v2_fixtures_are_accepted(self):
        for name in V2_VALID:
            with self.subTest(name):
                result = run("check", cwd=V2 / "valid" / name)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertRegex(result.stdout, r"^check: ok, \d+ listings and \d+ receipts checked\n$")

    def test_each_v2_refusal_fails_first_for_its_reason(self):
        for name, (path, reason) in V2_BROKEN.items():
            with self.subTest(name):
                result = run("check", cwd=V2 / "broken" / name)
                lines = failures(result)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertEqual(len(lines), 1, result.stdout)
                self.assertTrue(lines[0].startswith(path + ": "), lines)
                self.assertIn(reason, lines[0])
                self.assertIn("; fix: ", lines[0])


class V2Index(Temp):
    def test_key_host_refuses_a_64_character_dns_label(self):
        reg = self.registry("v2/valid/verified-harness", commit=False)
        path = reg / "listings/verified-harness.json"
        data = json.loads(path.read_text())
        data["key_host"]["origin"] = "https://" + "a" * 64 + ".example.com"
        path.write_text(json.dumps(data, indent=2) + "\n")
        refused = failures(run("check", cwd=reg))
        self.assertEqual(len(refused), 1, refused)
        self.assertIn('"key_host.origin" is not the shape', refused[0])

    def test_verified_v2_passes_only_for_its_package_commit(self):
        reg = self.registry("v2/valid/verified-driver", commit=False)
        self.assertEqual(run("check", cwd=reg).returncode, 0)
        path = reg / "listings/verified-pinned.json"
        data = json.loads(path.read_text())
        data["package"]["commit"] = "c" * 40
        path.write_text(json.dumps(data, indent=2) + "\n")
        refused = failures(run("check", cwd=reg))
        self.assertEqual(len(refused), 1, refused)
        self.assertIn('"# driver:" line must name', refused[0])
        self.assertIn("package's repository and commit", refused[0])
        data["package"]["commit"] = "a" * 40
        data["package"]["kit_commit"] = "c" * 40
        path.write_text(json.dumps(data, indent=2) + "\n")
        kit = failures(run("check", cwd=reg))
        self.assertEqual(len(kit), 1, kit)
        self.assertIn('"# kit:" line must be', kit[0])

    def test_v2_index_carries_the_package_and_names_its_contract(self):
        reg = self.registry(*(f"v2/valid/{name}" for name in V2_VALID))
        result = run("index", cwd=reg)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        head = git(reg, "rev-parse", "HEAD")
        self.assertEqual(result.stdout.replace(head, SYNTHETIC_COMMIT), (V2 / "index.json").read_text())
        index = json.loads(result.stdout)
        self.assertEqual(index["contract"], "listing.v1")
        by_id = {entry["id"]: entry for entry in index["listings"]}
        for entry in by_id.values():
            self.assertEqual(entry["contract"], "listing.v2")
            self.assertEqual(set(entry["package"]),
                             {"driver", "version", "repository", "commit", "asset_url", "sha256", "kit_commit"})
        self.assertEqual(by_id["verified-harness"]["key_host"]["origin"], "https://api.example.com")
        self.assertNotIn("key_host", by_id["verified-pinned"])
        pinned = by_id["verified-pinned"]
        self.assertEqual(pinned["proof"]["receipt"]["date"], "2026-11-01")
        self.assertIn(head, pinned["proof"]["receipt"]["url"])

    def test_a_v1_listing_beside_a_v2_listing_is_byte_identical(self):
        folders = [f"valid/{path.name}" for path in (FIXTURES / "valid").iterdir()]
        folders += [f"v2/valid/{name}" for name in V2_VALID]
        reg = self.registry(*folders)
        result = run("index", cwd=reg)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        head = git(reg, "rev-parse", "HEAD")
        got = {entry["id"]: entry for entry in json.loads(result.stdout)["listings"]}
        want = json.loads((FIXTURES / "index.json").read_text().replace(SYNTHETIC_COMMIT, head))
        for entry in want["listings"]:
            self.assertEqual(json.dumps(got[entry["id"]], indent=2, sort_keys=True, ensure_ascii=False),
                             json.dumps(entry, indent=2, sort_keys=True, ensure_ascii=False))
            self.assertNotIn("contract", got[entry["id"]])
            self.assertNotIn("package", got[entry["id"]])


def workflow_steps():
    """Each job's steps as (name, run) from check.yml, read by indentation: enough for this one file."""
    jobs, job, step, block = {}, None, None, None
    for line in WORKFLOW.read_text().splitlines():
        indent = len(line) - len(line.lstrip(" "))
        if block is not None:
            if line.strip() and indent <= block:
                block = None
            else:
                step["run"] += line[block + 2:] + "\n"
                continue
        if indent == 2 and line.rstrip().endswith(":") and job is not False:
            job = line.strip()[:-1]
            jobs[job] = []
        elif line.startswith("jobs:"):
            job = None
        elif job and indent == 6 and line.lstrip().startswith("- "):
            step = {"name": "", "run": ""}
            jobs[job].append(step)
            if line.lstrip().startswith("- name: "):
                step["name"] = line.split("- name: ", 1)[1].strip()
        elif job and step is not None and indent == 8 and line.lstrip().startswith("name: "):
            step["name"] = line.split("name: ", 1)[1].strip()
        elif job and step is not None and line.strip() == "run: |":
            block = indent
    return {name: steps for name, steps in jobs.items() if steps}


GATE_STEP = "Take the gate from the base revision"


class Workflow(Temp):
    """R1 and R9: the gate step every required job runs, executed on synthetic repositories."""

    def gate_script(self):
        gates = {job: [s["run"] for s in steps if s["name"] == GATE_STEP] for job, steps in workflow_steps().items()}
        for job in ("check", "skill"):
            self.assertEqual(len(gates.get(job, [])), 1, f"job {job} has no step {GATE_STEP!r}")
        scripts = {run for runs in gates.values() for run in runs}
        self.assertEqual(len(scripts), 1, "every job's gate step is the same script")
        return scripts.pop()

    def repo(self):
        repo = self.tmp / "work/candidate"
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
        return repo

    def commit(self, repo, files, message, parents=()):
        for path, text in files.items():
            if text is None:
                (repo / path).unlink()
            else:
                self.write(repo / path, text)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "--allow-empty", "-m", message)
        return git(repo, "rev-parse", "HEAD")

    def gate(self, event, base):
        env_file = self.tmp / "github-env"
        env_file.write_text("")
        env = {"PATH": os.environ["PATH"], "HOME": str(self.tmp), "EVENT": event, "BASE_SHA": base,
               "GITHUB_ENV": str(env_file)}
        result = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", self.gate_script()],
                                cwd=self.tmp / "work", env=env, capture_output=True, text=True, timeout=60)
        values = dict(line.split("=", 1) for line in env_file.read_text().splitlines() if "=" in line)
        return result, values

    def trusted(self, path="check/check.py"):
        return (self.tmp / "work/trusted" / path).read_text()

    def test_r1_a_pull_request_is_checked_by_the_base_revisions_check(self):
        repo = self.repo()
        base = self.commit(repo, {"check/check.py": "base\n", "schema/listing.v1.json": "base\n"}, "main")
        self.commit(repo, {"check/check.py": "candidate\n", "schema/listing.v1.json": "candidate\n",
                           "listings/x.json": "{}\n"}, "pull request")
        result, values = self.gate("pull_request", base)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.trusted(), self.trusted("schema/listing.v1.json")), ("base\n", "base\n"))
        self.assertEqual(values, {"GATE": "base", "RECEIPT_BASE": base})

    def test_r1_the_first_installation_bootstraps_explicitly(self):
        repo = self.repo()
        base = self.commit(repo, {"README.md": "registry\n"}, "main")
        self.commit(repo, {"check/check.py": "candidate\n"}, "install the check")
        result, values = self.gate("pull_request", base)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.trusted(), "candidate\n")
        self.assertEqual(values, {"GATE": "bootstrap", "RECEIPT_BASE": base})
        self.assertIn("gate: bootstrap", result.stdout)

    def test_r1_a_change_cannot_remove_the_gate(self):
        repo = self.repo()
        base = self.commit(repo, {"check/check.py": "base\n"}, "main")
        self.commit(repo, {"check/check.py": None}, "remove the check")
        result, _ = self.gate("pull_request", base)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("removes check/check.py", result.stdout)

    def test_r9_an_unresolved_base_fails_and_the_first_push_is_explicit(self):
        repo = self.repo()
        head = self.commit(repo, {"check/check.py": "candidate\n"}, "main")
        for event, base in (("pull_request", "e" * 40), ("push", "e" * 40), ("pull_request", ""), ("push", ""),
                            ("pull_request", "0" * 40)):
            with self.subTest(event=event, base=base):
                result, values = self.gate(event, base)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertNotIn("RECEIPT_BASE", values)
        result, values = self.gate("push", "0" * 40)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        empty = git(repo, "hash-object", "-t", "tree", "/dev/null")
        self.assertEqual(values, {"GATE": "bootstrap", "RECEIPT_BASE": empty})
        self.assertEqual(head, git(repo, "rev-parse", "HEAD"))

    def test_mk13_r1_the_gate_refuses_a_submodule_in_the_candidates_commit(self):
        step = [s["run"] for s in workflow_steps()["check"] if s["name"] == "Check the registry (base revision's check)"]
        self.assertEqual(len(step), 1)
        for folder in ("check", "schema"):
            shutil.copytree(ROOT / folder, self.tmp / "work/trusted" / folder)
        repo = self.repo()
        shutil.copytree(FIXTURES / "valid/verified-driver", repo, dirs_exist_ok=True)
        base = self.commit(repo, {}, "main")
        for path in ("listings/example-module", "receipts/example-driver/2026-11-02-aaaaaaaaaaaa.txt"):
            with self.subTest(path):
                git(repo, "update-index", "--add", "--cacheinfo", f"160000,{'e' * 40},{path}")
                git(repo, "commit", "-q", "-m", "a submodule")
                env = {"PATH": os.environ["PATH"], "HOME": str(self.tmp), "RECEIPT_BASE": base}
                result = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step[0]], cwd=repo,
                                        env=env, capture_output=True, text=True, timeout=60)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f"{path}: must be a regular file or folder, not a link or submodule", result.stdout)
                git(repo, "reset", "-q", "--hard", base)

    def test_mk13_r1_the_gate_refuses_a_file_where_listings_or_receipts_must_be_a_folder(self):
        step = [s["run"] for s in workflow_steps()["check"] if s["name"] == "Check the registry (base revision's check)"]
        self.assertEqual(len(step), 1)
        for folder in ("check", "schema"):
            shutil.copytree(ROOT / folder, self.tmp / "work/trusted" / folder)
        repo = self.repo()
        base = self.commit(repo, {"README.md": "registry\n"}, "main")
        env = {"PATH": os.environ["PATH"], "HOME": str(self.tmp), "RECEIPT_BASE": base}

        def gate():
            return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step[0]], cwd=repo,
                                  env=env, capture_output=True, text=True, timeout=60)
        absent = gate()
        self.assertEqual(absent.returncode, 0, absent.stdout + absent.stderr)
        for path in ("listings", "receipts"):
            with self.subTest(path):
                self.commit(repo, {path: "{}\n"}, "a file in place of the folder")
                result = gate()
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f"{path}: must be a folder", result.stdout)
                git(repo, "reset", "-q", "--hard", base)

    def test_r1_r2_no_required_job_runs_the_candidates_code(self):
        steps = workflow_steps()
        for job in ("check", "skill"):
            runs = "".join(s["run"] for s in steps[job] if s["name"] != GATE_STEP)
            self.assertNotRegex(runs, r"(?<!trusted/)check/(check|test_check)\.py", job)
            self.assertIn("../trusted/check/check.py", runs, job)
        skill = "".join(s["run"] for s in steps["skill"])
        self.assertIn("--isolate", skill)
        self.assertIn("skill-check", steps)


RELEASE = "v0.5.0"
RELEASE_COMMIT = "cf2abfe13020661b47c47adb71afa993caaf16bf"
MERGED_NOTE = {
    "0.1.1": "Merged for 0.1.1 and not in a release yet.",
    "0.1.2": "Merged for 0.1.2 and not in a release yet.",
}
MERGED = {
    "factory": ("0.1.1", "https://github.com/openwizdev/OpenWiz/pull/2022"),
    "hermes": ("0.1.1", "https://github.com/openwizdev/OpenWiz/pull/2017"),
    "auggie": ("0.1.2", "https://github.com/openwizdev/OpenWiz/pull/2639"),
    "copilot-cli": ("0.1.2", "https://github.com/openwizdev/OpenWiz/pull/2782"),
    "gemini-cli": ("0.1.2", "https://github.com/openwizdev/OpenWiz/pull/2776"),
    "goose": ("0.1.2", "https://github.com/openwizdev/OpenWiz/pull/2779"),
    "junie-cli": ("0.1.2", "https://github.com/openwizdev/OpenWiz/pull/2638"),
    "kilo-code": ("0.1.2", "https://github.com/openwizdev/OpenWiz/pull/2640"),
    "kimi-code": ("0.1.2", "https://github.com/openwizdev/OpenWiz/pull/2785"),
    "pi": ("0.1.2", "https://github.com/openwizdev/OpenWiz/pull/2774"),
    "qwen-code": ("0.1.2", "https://github.com/openwizdev/OpenWiz/pull/2794"),
}
VERIFIED_SKILLS = (
    "ask-wiz", "build-ticket", "diagnose", "feedback", "grill", "handoff", "hill-climb",
    "install", "research", "review-ticket", "setup", "to-spec", "triage", "wayfind", "where-are-we",
)
LISTED_SKILLS = ("huntr", "image", "launch-fleet", "to-tickets", "write-driver")


def listing(name):
    return json.loads((ROOT / "listings" / f"{name}.json").read_text())


class CurrentRelease(unittest.TestCase):
    def test_merged_driver_and_harness_listings_name_the_pull_request(self):
        for name, (version, pull) in MERGED.items():
            with self.subTest(name):
                data = listing(name)
                self.assertEqual(data["stage"], "being-built")
                self.assertEqual(data["status"], "listed")
                self.assertLessEqual(len(data["summary"]), 140)
                self.assertTrue(data["summary"].endswith(MERGED_NOTE[version]), data["summary"])
                self.assertEqual(data["links"][0]["url"], pull)
                self.assertIn(pull.rsplit("/", 1)[-1], data["links"][0]["label"])

    def test_wizskills_listings_pin_release_v0_5_0(self):
        for name in VERIFIED_SKILLS:
            with self.subTest(name):
                data = listing(f"wizskills-{name}")
                self.assertEqual(data["url"], f"https://github.com/openwizdev/WizSkills/tree/{RELEASE}/skills/{name}")
                self.assertEqual(data["status"], "verified")
                self.assertEqual(data["proof"]["source"], f"openwizdev/WizSkills@{RELEASE_COMMIT}")
        for name in LISTED_SKILLS:
            with self.subTest(name):
                data = listing(f"wizskills-{name}")
                self.assertEqual(data["url"], f"https://github.com/openwizdev/WizSkills/tree/{RELEASE}/skills/{name}")
                self.assertEqual(data["status"], "listed")
                self.assertNotIn("proof", data)


class JevProofKind(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "check"))
        import check as check_mod
        import jev_bench
        import review
        import typesafe_client
        cls.check_mod = check_mod
        cls.bench = jev_bench
        cls.review = review
        cls.client_mod = typesafe_client

    def test_missing_or_bad_key_builds_no_client(self):
        cases = [None, "", "   ", "has space", "has\nline", "café-key", "bad\x7fkey"]
        for value in cases:
            with self.subTest(value=value):
                env = os.environ.copy()
                env.pop("TYPESAFE_API_KEY", None)
                if value is not None:
                    env["TYPESAFE_API_KEY"] = value
                with tempfile.TemporaryDirectory():
                    old = os.environ.get("TYPESAFE_API_KEY")
                    os.environ.pop("TYPESAFE_API_KEY", None)
                    if value is not None:
                        os.environ["TYPESAFE_API_KEY"] = value
                    try:
                        self.assertIsNone(self.client_mod.client_from_env(opener=lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("opener called"))))
                    finally:
                        if old is None:
                            os.environ.pop("TYPESAFE_API_KEY", None)
                        else:
                            os.environ["TYPESAFE_API_KEY"] = old

    def test_request_uses_the_documented_endpoint_and_hides_the_key(self):
        seen = {}

        def opener(request, timeout):
            seen["url"] = request.full_url
            seen["method"] = request.method
            seen["timeout"] = timeout
            seen["headers"] = {key.lower(): value for key, value in request.header_items()}
            seen["body"] = json.loads(request.data.decode())
            payload = json.dumps({"model": "jev-1.14.0", "answers": {"is_driver": {"type": "noul", "noul": 0.91}},
                                   "usage": {"input_tokens": 10, "output_tokens": 2}}).encode()
            return _Body(payload)

        key = "unit-test-key"
        client = self.client_mod.HttpSystemOneClient(key, opener=opener, sleep=lambda delay: None)
        question = self.review.KIND_QUESTIONS["is_driver"]
        answers = client.ask({"name": "Example"}, {"is_driver": question})
        self.assertEqual(seen["url"], "https://api.typesafe.ai/v1/systemone")
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["timeout"], 20)
        self.assertEqual(seen["headers"]["authorization"], "Bearer " + key)
        self.assertEqual(seen["headers"]["content-type"], "application/json")
        self.assertEqual(seen["body"]["model"], "jev-1.14.0")
        self.assertEqual(seen["body"]["state"], {"name": "Example"})
        self.assertEqual(seen["body"]["questions"]["is_driver"]["type"], "noul")
        self.assertEqual(answers["is_driver"]["noul"], 0.91)
        self.assertNotIn(key, repr(client))
        self.assertNotIn(key, json.dumps(answers))

    def test_http_failure_and_bad_body_return_none_without_the_key(self):
        key = "unit-test-key"

        def boom(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))

        client = self.client_mod.HttpSystemOneClient(key, opener=boom, sleep=lambda delay: None)
        self.assertIsNone(client.ask({"name": "x"}, {"is_driver": {"type": "noul"}}))

        def garbage(request, timeout):
            return _Body(b"not-json")

        client = self.client_mod.HttpSystemOneClient(key, opener=garbage, sleep=lambda delay: None)
        self.assertIsNone(client.ask({}, {"q": {"type": "noul"}}))

    def test_retry_after_zero_then_success(self):
        calls = []

        def opener(request, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests",
                                              {"Retry-After": "0"}, io.BytesIO(b""))
            body = json.dumps({"answers": {"is_driver": {"type": "noul", "noul": 0.04}}}).encode()
            return _Body(body)

        slept = []
        client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener, sleep=slept.append)
        answers = client.ask({"name": "x"}, {"is_driver": {"type": "noul", "instructions": "Is it a driver?"}})
        self.assertEqual(len(calls), 2)
        self.assertEqual(slept, [0.0])
        self.assertEqual(answers["is_driver"]["noul"], 0.04)

    def test_long_retry_after_falls_back(self):
        def opener(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 529, "Overloaded",
                                          {"Retry-After": "30"}, io.BytesIO(b""))

        client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener,
                                                      sleep=lambda delay: (_ for _ in ()).throw(AssertionError("slept")))
        self.assertIsNone(client.ask({}, {"q": {"type": "noul"}}))

    def test_fallback_keeps_the_tag_rule_and_a_confident_disagreement_is_a_finding(self):
        listing = {"id": "local-runner", "name": "Local runner",
                   "summary": "A driver that starts and stops OpenWiz agents on this machine.",
                   "plugs_into": "OpenWiz driver v1", "tags": ["mcp-server"]}
        fallback = self.review.proof_reading(listing, None)
        self.assertEqual((fallback["read"], fallback["source"], fallback["finding"]), ("none", "fallback", None))
        low = self._kind(0.91, 0.5, 0.05)
        unsure = self.review.proof_reading(listing, low)
        self.assertEqual((unsure["read"], unsure["source"], unsure["finding"]), ("none", "fallback", None))
        sure = self._kind(0.91, 0.05, 0.05)
        hit = self.review.proof_reading(listing, sure)
        self.assertEqual(hit["read"], "receipt")
        self.assertEqual(hit["source"], "jev")
        self.assertIn("prose reads as receipt, tags say none", hit["finding"])

    def _kind(self, driver, harness, skill):
        return {name: {"type": "noul", "noul": value}
                for name, value in (("is_driver", driver), ("is_harness", harness), ("is_skill", skill))}

    def test_kind_questions_share_one_request(self):
        seen = []

        class Fake:
            def ask(self, state, questions):
                seen.append(questions)
                return None

        listing = {"id": "example-driver", "name": "Example driver", "summary": "A driver.",
                   "plugs_into": "OpenWiz driver v1", "tags": ["driver"]}
        self.review.ask_listing(listing, Fake(), lambda text: False)
        self.assertEqual(len(seen), 1)
        self.assertEqual(set(seen[0]), {"is_driver", "is_harness", "is_skill", "says_what", "says_plug"})

    def test_private_prose_is_not_sent(self):
        sent = []

        class Fake:
            def ask(self, state, questions):
                sent.append(state)
                return None

        listing = {"id": "leaky", "name": "Tool", "summary": "Uses a password: hunter2 now.",
                   "plugs_into": "The agent's MCP servers", "tags": ["mcp-server"]}
        self.review.ask_listing(listing, Fake(), self.review_private)
        self.assertEqual(sent, [])
        reading = self.review.proof_reading(listing, None)
        self.assertEqual(reading["source"], "fallback")
        self.assertNotIn("hunter2", json.dumps(reading))

    def review_private(self, text):
        return "password:" in text

    def test_client_exception_falls_back(self):
        class Fake:
            def ask(self, state, questions):
                raise RuntimeError("down")

        listing = {"id": "example-driver", "name": "Example driver", "summary": "A driver.",
                   "plugs_into": "OpenWiz driver v1", "tags": ["driver"]}
        self.assertIsNone(self.review.ask_listing(listing, Fake(), lambda text: False))
        lines, findings = self.review.review_lines([listing], Fake(), lambda text: False)
        self.assertEqual(findings, [])
        self.assertIn("(fallback)", lines[0])

    def test_review_command_on_a_valid_fixture_uses_the_tag_rule_offline(self):
        env = os.environ.copy()
        env.pop("TYPESAFE_API_KEY", None)
        result = run("review", cwd=FIXTURES / "valid" / "verified-driver", env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "example-driver: proof kind declared receipt, read receipt (fallback)\n"
                         "example-driver: summary not judged\n"
                         "review: 1 listings, 0 findings\n")
        self.assertNotIn("TYPESAFE", result.stdout)

    def test_review_command_stops_on_a_contract_failure(self):
        env = os.environ.copy()
        env.pop("TYPESAFE_API_KEY", None)
        result = run("review", cwd=FIXTURES / "broken" / "unknown-field", env=env)
        self.assertEqual(result.returncode, 1)
        self.assertIn('unknown field "price"', result.stdout)
        self.assertNotIn("proof kind", result.stdout)

    def test_bench_reports_the_fixture_counts(self):
        text = self.bench.report(live=False)
        kind = self.bench.score_kind(self.bench.load()["kind"])
        work = self.bench.score_work_link(self.bench.load()["work_link"])
        summary = self.bench.score_summary(self.bench.load()["summary"])
        self.assertEqual(text, f"kind tags: {kind['tags']}/{kind['n']}\n"
                         f"kind heuristic: {kind['heuristic']}/{kind['n']}\n"
                         f"work_link url-only: {work['url_only']}/{work['n']}\n"
                         f"work_link heuristic: {work['heuristic']}/{work['n']}\n"
                         f"summary length: {summary['length']}/{summary['n']}\n"
                         f"summary heuristic: {summary['heuristic']}/{summary['n']}\n"
                         "jev: not run; set TYPESAFE_API_KEY and run python3 -I check/jev_bench.py --live\n")
        self.assertEqual((summary["length"], summary["heuristic"], summary["n"]), (5, 7, 10))
        self.assertEqual((kind["tags"], kind["heuristic"], kind["n"]), (9, 11, 12))

    def test_live_bench_without_a_key_skips_jev(self):
        old = os.environ.pop("TYPESAFE_API_KEY", None)
        try:
            text = self.bench.report(live=True, client=None)
        finally:
            if old is not None:
                os.environ["TYPESAFE_API_KEY"] = old
        self.assertIn("jev: skipped, TYPESAFE_API_KEY is not set", text)
        self.assertIn("kind tags: 9/12", text)
        self.assertIn("work_link url-only: 6/10", text)

    def _run_review_cli(self, cwd, argv, client):
        buf = io.StringIO()
        old_cwd = os.getcwd()
        try:
            os.chdir(cwd)
            with unittest.mock.patch.object(self.review, "client_from_env", return_value=client):
                with contextlib.redirect_stdout(buf):
                    code = self.check_mod.main(["review", *argv])
        finally:
            os.chdir(old_cwd)
        return code, buf.getvalue()

    def _synthetic_checkout(self, root):
        shutil.copytree(FIXTURES / "valid" / "verified-driver", root, dirs_exist_ok=True)
        git(root, "init", "-q", "-b", "main")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "published")
        git(root, "update-ref", "refs/remotes/origin/main", "HEAD")

        branch_listing = {
            "name": "Local branch runner",
            "summary": "A driver committed locally ahead of main.",
            "tags": ["mcp-server"],
            "url": "https://example.com/local-branch-runner",
            "plugs_into": "OpenWiz driver v1",
            "publisher": "example-publisher",
            "stage": "available",
            "status": "listed",
        }
        (root / "listings" / "local-branch-runner.json").write_text(json.dumps(branch_listing) + "\n")
        git(root, "add", "listings/local-branch-runner.json")
        git(root, "commit", "-q", "-m", "local branch commit")

        draft_listing = {
            "name": "Embargoed Draft Tool",
            "summary": "Unannounced partner integration under embargo.",
            "tags": ["mcp-server"],
            "url": "https://example.com/embargoed-draft",
            "plugs_into": "OpenWiz driver v1",
            "publisher": "example-publisher",
            "stage": "available",
            "status": "listed",
        }
        (root / "listings" / "embargoed-draft.json").write_text(json.dumps(draft_listing) + "\n")
        return root

    def test_noul_inclusive_0_3_and_0_7_boundaries(self):
        self.assertIs(self.review.factor_yes(0.7), True)
        self.assertIs(self.review.factor_yes(0.3), False)
        self.assertIs(self.review.factor_yes(1.0), True)
        self.assertIs(self.review.factor_yes(0.0), False)
        self.assertIsNone(self.review.factor_yes(0.6999999999999999))
        self.assertIsNone(self.review.factor_yes(0.30000000000000004))
        self.assertIsNone(self.review.factor_yes(0.5))

        driver_prose = {
            "id": "local-runner",
            "name": "Local runner",
            "summary": "A driver that starts and stops OpenWiz agents.",
            "plugs_into": "OpenWiz driver v1",
            "tags": ["mcp-server"],
        }
        at_yes = self.review.proof_reading(driver_prose, self._kind(0.7, 0.3, 0.3))
        self.assertEqual((at_yes["source"], at_yes["read"]), ("jev", "receipt"))
        self.assertIn("prose reads as receipt, tags say none", at_yes["finding"])

        below_yes = self.review.proof_reading(driver_prose, self._kind(0.6999999999999999, 0.3, 0.3))
        self.assertEqual((below_yes["source"], below_yes["read"], below_yes["finding"]), ("fallback", "none", None))

        non_driver_prose = {
            "id": "mcp-tagged-driver",
            "name": "Browser tools",
            "summary": "An MCP server exposing browser tools.",
            "plugs_into": "The agent's MCP servers",
            "tags": ["driver"],
        }
        at_no = self.review.proof_reading(non_driver_prose, self._kind(0.3, 0.3, 0.3))
        self.assertEqual((at_no["source"], at_no["read"]), ("jev", "none"))
        self.assertIn("prose reads as none, tags say receipt", at_no["finding"])

        above_no = self.review.proof_reading(non_driver_prose, self._kind(0.30000000000000004, 0.3, 0.3))
        self.assertEqual((above_no["source"], above_no["read"], above_no["finding"]), ("fallback", "receipt", None))

    def test_timeout_stops_calling_jev_and_falls_back_for_remaining_listings(self):
        calls = []

        def stalled(request, timeout):
            calls.append(timeout)
            raise TimeoutError("timed out")

        entries = [
            {"id": f"tool-{i:02d}", "name": f"Tool {i}", "summary": "A tool.",
             "plugs_into": "The agent's MCP servers", "tags": ["mcp-server"]}
            for i in range(12)
        ]
        client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=stalled, sleep=lambda d: None)
        lines, findings = self.review.review_lines(entries, client, lambda text: False)
        self.assertEqual(len(calls), 1)
        self.assertTrue(client.unavailable)
        self.assertEqual(findings, [])
        self.assertEqual(sum("(fallback)" in line for line in lines), 12)
        self.assertTrue(any("stopped calling TypeSafe" in line for line in lines))
        self.assertEqual(lines[-1], "review: 12 listings, 0 findings")

    def test_service_wide_http_failures_stop_sweep_while_per_listing_400_continues(self):
        entries = [
            {"id": f"tool-{i:02d}", "name": f"Tool {i}", "summary": "A tool.",
             "plugs_into": "The agent's MCP servers", "tags": ["mcp-server"]}
            for i in range(5)
        ]
        cases = [
            ("urlerror", 1, lambda req, t: (_ for _ in ()).throw(urllib.error.URLError("dns down"))),
            ("401", 1, lambda req, t: (_ for _ in ()).throw(
                urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"")))),
            ("503", 3, lambda req, t: (_ for _ in ()).throw(
                urllib.error.HTTPError(req.full_url, 503, "Unavailable", {}, io.BytesIO(b"")))),
            ("529-long-retry", 1, lambda req, t: (_ for _ in ()).throw(
                urllib.error.HTTPError(req.full_url, 529, "Overloaded", {"Retry-After": "30"}, io.BytesIO(b"")))),
        ]
        for label, expected_calls, opener in cases:
            with self.subTest(label):
                count = []

                def wrapped(req, timeout, fn=opener, counter=count):
                    counter.append(1)
                    return fn(req, timeout)

                client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=wrapped, sleep=lambda d: None)
                lines, findings = self.review.review_lines(entries, client, lambda text: False)
                self.assertEqual(len(count), expected_calls)
                self.assertTrue(client.unavailable)
                self.assertEqual(findings, [])
                self.assertEqual(lines[-1], "review: 5 listings, 0 findings")

        fake_calls = []

        class FailingFake:
            def ask(self, state, questions):
                fake_calls.append(state)
                raise RuntimeError("down")

        lines, findings = self.review.review_lines(entries, FailingFake(), lambda text: False)
        self.assertEqual(len(fake_calls), 1)
        self.assertEqual(findings, [])

        mixed_calls = []

        def first_400_then_ok(req, timeout):
            mixed_calls.append(1)
            if len(mixed_calls) == 1:
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b""))
            return _Body(json.dumps({"answers": self._kind(0.05, 0.05, 0.05)}).encode())

        client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=first_400_then_ok, sleep=lambda d: None)
        lines, findings = self.review.review_lines(entries[:3], client, lambda text: False)
        self.assertEqual(len(mixed_calls), 3)
        self.assertFalse(client.unavailable)
        proof_lines = [line for line in lines if ": proof kind " in line]
        self.assertEqual(len(proof_lines), 3)
        self.assertIn("(fallback)", proof_lines[0])
        self.assertIn("(jev)", proof_lines[1])
        self.assertIn("(jev)", proof_lines[2])

    def test_overall_deadline_caps_request_timeouts_and_falls_back(self):
        now = [0.0]
        seen_timeouts = []

        def fake_clock():
            return now[0]

        def slow_opener(req, timeout):
            seen_timeouts.append(timeout)
            now[0] += 10.0
            return _Body(json.dumps({"answers": self._kind(0.05, 0.05, 0.05)}).encode())

        entries = [
            {"id": f"tool-{i:02d}", "name": f"Tool {i}", "summary": "A tool.",
             "plugs_into": "The agent's MCP servers", "tags": ["mcp-server"]}
            for i in range(6)
        ]
        client = self.client_mod.HttpSystemOneClient(
            "unit-test-key", opener=slow_opener, sleep=lambda d: None, clock=fake_clock)
        lines, findings = self.review.review_lines(
            entries, client, lambda text: False, deadline=25.0, clock=fake_clock)
        self.assertEqual(seen_timeouts, [20, 15.0, 5.0])
        self.assertEqual(findings, [])
        self.assertEqual(sum("(jev)" in line for line in lines), 3)
        self.assertEqual(sum("(fallback)" in line for line in lines), 3)
        self.assertTrue(any("deadline" in line for line in lines))

        bad_deadline = run("review", "--deadline", "0", cwd=FIXTURES / "valid" / "verified-driver")
        self.assertNotEqual(bad_deadline.returncode, 0)

    def test_review_skips_unpublished_drafts_edits_and_unmerged_commits_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = self._synthetic_checkout(Path(tmp) / "repo")
            sent = []

            def opener(request, timeout):
                body = json.loads(request.data.decode())
                sent.append(body["state"])
                return _Body(json.dumps({"answers": self._kind(0.9, 0.05, 0.05)}).encode())

            client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener, sleep=lambda d: None)
            code, out = self._run_review_cli(reg, [], client)
            self.assertEqual(code, 0, out)
            self.assertEqual([item["name"] for item in sent], ["Example driver"])
            self.assertNotIn("Embargoed", json.dumps(sent))
            self.assertNotIn("Local branch runner", json.dumps(sent))
            self.assertIn("embargoed-draft: proof kind declared none, read none (fallback, unpublished)", out)
            self.assertIn("embargoed-draft: summary not judged", out)
            self.assertIn("local-branch-runner: proof kind declared none, read none (fallback, unpublished)", out)
            self.assertIn("example-driver: proof kind declared receipt, read receipt (jev)", out)
            self.assertIn("unpublished", out)

            # Locally modifying the published listing makes it unpublished until committed/merged.
            sent.clear()
            driver_path = reg / "listings" / "example-driver.json"
            data = json.loads(driver_path.read_text())
            data["summary"] = "Embargoed local edit to an existing published listing."
            driver_path.write_text(json.dumps(data) + "\n")
            client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener, sleep=lambda d: None)
            code, out = self._run_review_cli(reg, [], client)
            self.assertEqual(code, 0, out)
            self.assertEqual(sent, [])
            self.assertIn("example-driver: proof kind declared receipt, read receipt (fallback, unpublished)", out)

            # Outside a git repo (or without origin/main), nothing is sent by default.
            nongit = Path(tmp) / "nongit"
            shutil.copytree(FIXTURES / "valid" / "listed-available", nongit)
            client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener, sleep=lambda d: None)
            code, out = self._run_review_cli(nongit, [], client)
            self.assertEqual(code, 0, out)
            self.assertEqual(sent, [])
            self.assertIn("(fallback, unpublished)", out)

    def test_review_sends_selected_ids_rev_and_include_unpublished_on_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = self._synthetic_checkout(Path(tmp) / "repo")
            sent = []

            def opener(request, timeout):
                body = json.loads(request.data.decode())
                sent.append(body["state"])
                return _Body(json.dumps({"answers": self._kind(0.7, 0.3, 0.3)}).encode())

            # Selecting a draft by id sends only that draft and reports its finding.
            client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener, sleep=lambda d: None)
            code, out = self._run_review_cli(reg, ["embargoed-draft"], client)
            self.assertEqual(code, 1, out)
            self.assertEqual([item["name"] for item in sent], ["Embargoed Draft Tool"])
            self.assertIn("finding: embargoed-draft: prose reads as receipt, tags say none", out)
            self.assertIn("review: 1 listings, 1 findings", out)

            # --rev HEAD reads only committed listings from HEAD, never untracked drafts.
            sent.clear()
            client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener, sleep=lambda d: None)
            code, out = self._run_review_cli(reg, ["--rev", "HEAD"], client)
            self.assertEqual(code, 1, out)
            self.assertEqual(sorted(item["name"] for item in sent), ["Example driver", "Local branch runner"])
            self.assertNotIn("Embargoed", json.dumps(sent))

            # --include-unpublished explicitly opts all working-tree listings in.
            sent.clear()
            client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener, sleep=lambda d: None)
            code, out = self._run_review_cli(reg, ["--include-unpublished"], client)
            self.assertEqual(code, 1, out)
            self.assertEqual(
                sorted(item["name"] for item in sent),
                ["Embargoed Draft Tool", "Example driver", "Local branch runner"],
            )

            # Invalid and missing listing ids are refused without calling TypeSafe.
            sent.clear()
            client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener, sleep=lambda d: None)
            code, out = self._run_review_cli(reg, ["Bad_Id"], client)
            self.assertEqual(code, 1)
            self.assertEqual(sent, [])
            self.assertIn("not a listing id", out)

            code, out = self._run_review_cli(reg, ["missing-tool"], client)
            self.assertEqual(code, 1)
            self.assertEqual(sent, [])
            self.assertIn("listings/missing-tool.json is not there", out)

            # Even with opt-in, private credential patterns stay blocked and never reach TypeSafe.
            leaky = reg / "listings" / "leaky-draft.json"
            leaky.write_text(json.dumps({
                "name": "Leaky",
                "summary": "Uses password: supersecretvalue here.",
                "tags": ["mcp-server"],
                "url": "https://example.com/leaky",
                "plugs_into": "The agent's MCP servers",
                "publisher": "example-publisher",
                "stage": "available",
                "status": "listed",
            }) + "\n")
            client = self.client_mod.HttpSystemOneClient("unit-test-key", opener=opener, sleep=lambda d: None)
            code, out = self._run_review_cli(reg, ["--include-unpublished"], client)
            self.assertEqual(code, 1)
            self.assertEqual(sent, [])
            self.assertIn("a token", out)


class JevWorkLink(Temp):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "check"))
        import jev_bench
        import review
        cls.bench = jev_bench
        cls.review = review

    def _listing(self, item=None, about=None):
        listing = {"id": "example-harness", "name": "Example harness", "summary": "A synthetic harness still being built.",
                   "plugs_into": "The local driver", "tags": ["harness"], "stage": "being-built",
                   "links": [{"label": "Docs", "url": "https://example.com/docs"}]}
        if item is None:
            return listing, None
        answers = {"is_work_item": {"type": "noul", "noul": item},
                   "is_about_this_work": {"type": "noul", "noul": item if about is None else about}}
        return listing, answers

    def test_no_answer_leaves_the_link_unjudged(self):
        listing, answers = self._listing()
        reading = self.review.work_link_reading(listing, answers)
        self.assertEqual(reading["source"], "fallback")
        self.assertIsNone(reading["finding"])
        self.assertIsNone(self.review.work_link_reading({"id": "x", "stage": "available"}, answers))

    def test_confident_no_is_a_finding_and_a_yes_or_a_middle_value_is_not(self):
        listing, no = self._listing(0.12, 0.08)
        reading = self.review.work_link_reading(listing, no)
        self.assertEqual(reading["yes"], False)
        self.assertIn("does not read as the work's pull request or ticket", reading["finding"])
        listing, yes = self._listing(0.91, 0.88)
        self.assertIsNone(self.review.work_link_reading(listing, yes)["finding"])
        self.assertEqual(self.review.work_link_reading(listing, yes)["yes"], True)
        listing, middle = self._listing(0.5, 0.91)
        middle_reading = self.review.work_link_reading(listing, middle)
        self.assertEqual(middle_reading["source"], "fallback")
        self.assertIsNone(middle_reading["finding"])
        mixed = self.review.work_link_reading(listing, self._listing(0.91, 0.12)[1])
        self.assertEqual(mixed["source"], "fallback")
        self.assertIsNone(mixed["finding"])

    def test_a_private_link_is_not_sent(self):
        sent = []

        class Fake:
            def ask(self, state, questions):
                sent.append(questions)
                return None

        listing, _ = self._listing()
        listing["links"] = [{"label": "Ticket", "url": "https://example.com/password: hunter2"}]
        self.review.ask_listing(listing, Fake(), lambda text: "password:" in text)
        self.assertEqual(len(sent), 1)
        self.assertNotIn("is_work_item", sent[0])
        self.assertNotIn("is_about_this_work", sent[0])
        self.assertNotIn("hunter2", json.dumps(sent[0]))

    def test_work_link_questions_share_the_listing_request_and_state(self):
        seen = []

        class Fake:
            def ask(self, state, questions):
                seen.append((state, questions))
                return None

        listing, _ = self._listing()
        self.review.ask_listing(listing, Fake(), lambda text: False)
        self.assertEqual(len(seen), 1)
        state, questions = seen[0]
        self.assertEqual(state["first_link"]["url"], "https://example.com/docs")
        self.assertTrue({"is_driver", "is_harness", "is_skill", "is_work_item", "is_about_this_work"} <= set(questions))

    def test_review_of_a_being_built_fixture_does_not_judge_the_link_offline(self):
        env = os.environ.copy()
        env.pop("TYPESAFE_API_KEY", None)
        result = run("review", cwd=FIXTURES / "valid" / "listed-being-built", env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("example-harness: work link not judged\n", result.stdout)
        self.assertIn("review: 1 listings, 0 findings\n", result.stdout)

    def test_bench_counts(self):
        work = self.bench.score_work_link(self.bench.load()["work_link"])
        self.assertEqual((work["url_only"], work["heuristic"], work["n"]), (6, 9, 10))

    def test_review_does_not_send_work_link_without_public_confirmation(self):
        seen = []
        work_link = "https://github.com/example-owner/example-harness/pull/1"

        class Fake:
            def ask(self, state, questions):
                seen.append((state, questions))
                return {"is_driver": {"type": "noul", "noul": 0.05},
                        "is_harness": {"type": "noul", "noul": 0.91},
                        "is_skill": {"type": "noul", "noul": 0.05},
                        "is_work_item": {"type": "noul", "noul": 0.91},
                        "is_about_this_work": {"type": "noul", "noul": 0.91}}

        import check as check_mod
        reg = self.registry("valid/listed-being-built")
        code, text = self.review.run(reg, Fake(),
                                     check_mod.check_tree, check_mod.worktree_files, check_mod.private)
        self.assertEqual(code, 0, text)
        self.assertEqual(len(seen), 1)
        state, questions = seen[0]
        self.assertNotIn("first_link", state)
        self.assertNotIn(work_link, json.dumps((state, questions)))
        self.assertNotIn("is_work_item", questions)
        self.assertNotIn("is_about_this_work", questions)
        self.assertIn("example-harness: work link not judged\n", text)

        seen.clear()
        code, text = self.review.run(reg, Fake(),
                                     check_mod.check_tree, check_mod.worktree_files, check_mod.private,
                                     include_work_links=True)
        self.assertEqual(code, 0, text)
        self.assertEqual(len(seen), 1)
        state, questions = seen[0]
        self.assertEqual(state["first_link"]["url"], work_link)
        self.assertIn("is_work_item", questions)
        self.assertIn("is_about_this_work", questions)
        self.assertIn("example-harness: work link yes (jev 1.00)\n", text)

    def test_credential_bearing_and_private_work_links_are_never_sent(self):
        import check as check_mod
        urls = [
            ("https://tracker.example.com/org/repo/-/issues/1?token=secret123", "secret123"),
            ("https://tracker.example.com/org/repo/-/issues/1?api_key=abc123", "abc123"),
            ("https://tracker.example.com/org/repo/-/issues/1#token=fragsecret", "fragsecret"),
            ("https://tracker.example.com/org/repo/-/issues/1?sig=deadbeef", "deadbeef"),
            ("https://user:pass@tracker.example.com/org/repo/-/issues/1", "user:pass"),
            ("https://user@tracker.example.com/org/repo/-/issues/1", "user@"),
            ("https://localhost/org/repo/issues/1", "localhost"),
            ("https://tracker.internal/org/repo/issues/1", "tracker.internal"),
            ("https://tracker.local/org/repo/issues/1", "tracker.local"),
            ("https://10.0.0.1/org/repo/issues/1", "10.0.0.1"),
            ("https://127.0.0.1/org/repo/issues/1", "127.0.0.1"),
            ("https://tracker.example.com/org/password%3A%20hunter2", "hunter2"),
        ]
        for url, secret in urls:
            with self.subTest(url=url):
                seen = []

                class Fake:
                    def ask(self, state, questions):
                        seen.append((state, questions))
                        return None

                listing, _ = self._listing()
                listing["links"] = [{"label": "Ticket", "url": url}]
                self.review.ask_listing(listing, Fake(), check_mod.private)
                self.assertEqual(len(seen), 1)
                state, questions = seen[0]
                self.assertNotIn("first_link", state)
                self.assertNotIn("is_work_item", questions)
                self.assertNotIn("is_about_this_work", questions)
                self.assertNotIn(secret, json.dumps(state))

    def test_query_and_fragment_are_stripped_from_sent_work_link(self):
        seen = []

        class Fake:
            def ask(self, state, questions):
                seen.append(state)
                return None

        listing, _ = self._listing()
        listing["links"] = [{"label": "Ticket",
                             "url": "https://tracker.example.com/example-owner/example-harness/-/issues/1?view=full#note-2"}]
        self.review.ask_listing(listing, Fake(), lambda text: False)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["first_link"]["url"],
                         "https://tracker.example.com/example-owner/example-harness/-/issues/1")
        self.assertNotIn("view=full", json.dumps(seen[0]))
        self.assertNotIn("note-2", json.dumps(seen[0]))

    def test_live_bench_uses_listing_prose_and_scores_item_and_about_separately(self):
        work_states = []

        class Fake:
            def ask(self, state, questions):
                if "is_work_item" in questions:
                    work_states.append(state)
                    item = 0.91 if "pull" in state["first_link"]["url"] or "issues" in state["first_link"]["url"] else 0.09
                    return {"is_work_item": {"type": "noul", "noul": item},
                            "is_about_this_work": {"type": "noul", "noul": 0.91}}
                return {"is_driver": {"type": "noul", "noul": 0.91},
                        "is_harness": {"type": "noul", "noul": 0.05},
                        "is_skill": {"type": "noul", "noul": 0.05}}

        data = self.bench.load()["work_link"]
        for case in data:
            self.assertIn("name", case)
            self.assertIn("summary", case)
            self.assertIn("plugs_into", case)
            self.assertIn("is_work_item", case)
            self.assertIn("is_about_this_work", case)
            self.assertNotEqual(case["name"], case["id"])
            self.assertNotEqual(case["summary"], "Being built.")

        text = self.bench.report(live=True, client=Fake())
        self.assertEqual(len(work_states), len(data))
        self.assertEqual(work_states[0]["name"], data[0]["name"])
        self.assertEqual(work_states[0]["summary"], data[0]["summary"])
        self.assertNotIn("view=full", json.dumps(work_states))
        self.assertIn("work_link jev (", text)
        self.assertIn("work_link item jev (", text)
        self.assertIn("work_link about jev (", text)


class JevSummary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "check"))
        import review
        cls.review = review

    def _answers(self, does, does_confidence, plug, plug_confidence):
        def score(value, confidence):
            return {"type": "score", "score": value, "confidence": confidence,
                    "legend": {"0": "low"}, "probabilities": {"0": 1}}
        return {"says_what": score(does, does_confidence), "says_plug": score(plug, plug_confidence)}

    def test_a_confident_empty_summary_is_a_finding(self):
        listing = {"id": "example-tool", "summary": "Tool"}
        empty = self.review.summary_reading(listing, self._answers(0.2, 0.9, 0.2, 0.9))
        self.assertEqual(empty["source"], "jev")
        self.assertIn("does not say what the listing does", empty["finding"])
        specific = self.review.summary_reading(listing, self._answers(2.0, 0.8, 1.6, 0.8))
        self.assertIsNone(specific["finding"])
        unsure = self.review.summary_reading(listing, self._answers(0.1, 0.4, 2.0, 0.9))
        self.assertEqual(unsure["source"], "fallback")
        self.assertIsNone(unsure["finding"])
        self.assertIsNone(self.review.summary_reading(listing, None)["finding"])


class Featured(Temp):
    def test_featured_positive_integer_is_accepted_on_v1_and_v2_and_projected_in_index(self):
        reg = self.registry("valid/listed-available", "valid/verified-driver", "v2/valid/listed-driver",
                            "valid/verified-skill", commit=False)
        edit_json(reg / "listings/example-tool.json", lambda d: d.update({"featured": 1}))
        edit_json(reg / "listings/example-driver.json", lambda d: d.update({"featured": 2}))
        edit_json(reg / "listings/pinned-driver.json", lambda d: d.update({"featured": 5}))
        git(reg, "init", "-q", "-b", "main")
        git(reg, "add", "-A")
        git(reg, "commit", "-q", "-m", "featured")
        git(reg, "update-ref", "refs/remotes/origin/main", "HEAD")

        checked = run("check", "--rev", "HEAD", cwd=reg)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertEqual(checked.stdout, "check: ok, 4 listings and 1 receipts checked\n")

        indexed = run("index", cwd=reg)
        self.assertEqual(indexed.returncode, 0, indexed.stdout + indexed.stderr)
        by_id = {entry["id"]: entry for entry in json.loads(indexed.stdout)["listings"]}
        self.assertEqual(by_id["example-tool"]["featured"], 1)
        self.assertEqual(by_id["example-driver"]["featured"], 2)
        self.assertEqual(by_id["pinned-driver"]["featured"], 5)
        self.assertEqual(by_id["pinned-driver"]["contract"], "listing.v2")
        self.assertNotIn("featured", by_id["example-skill"])

        edit_json(reg / "listings/example-driver.json", lambda d: d.pop("proof"))
        missing_proof = run("check", cwd=reg)
        lines = failures(missing_proof)
        self.assertEqual((missing_proof.returncode, len(lines)), (1, 1), missing_proof.stdout)
        self.assertTrue(lines[0].endswith(FALSE_VERIFIED_FIX), lines[0])

        shutil.rmtree(reg)
        reg = self.registry("valid/verified-driver", commit=False)
        edit_json(reg / "listings/example-driver.json", lambda d: d.update({"status": "listed", "featured": 1}))
        listed_proof = run("check", cwd=reg)
        lines = failures(listed_proof)
        self.assertEqual((listed_proof.returncode, len(lines)), (1, 1), listed_proof.stdout)
        self.assertIn('"listed" has no proof', lines[0])

    def test_featured_refuses_invalid_values_and_matches_v3_schema(self):
        v3 = json.loads((ROOT / "schema" / "listing.v3.json").read_text())
        listing_fields = v3["$defs"]["listing_fields"]
        self.assertEqual(listing_fields["properties"].get("featured"), {"type": "integer", "minimum": 1})
        self.assertNotIn("featured", listing_fields["required"])

        secret = "gh" + "p_" + "A1b2" * 9
        bad_values = [
            ("zero", 0, 1), ("negative", -1, 1), ("true", True, 1), ("false", False, 1),
            ("float-int", 1.0, 1), ("float", 1.5, 1), ("string", "1", 1), ("null", None, 1),
            ("list", [1], 1), ("object", {"order": 1}, 1), ("secret-string", secret, 2),
        ]
        for label, value, expected_count in bad_values:
            with self.subTest(case=label):
                reg = self.registry("valid/listed-available", commit=False)
                edit_json(reg / "listings/example-tool.json", lambda d: d.update({"featured": value}))
                result = run("check", cwd=reg)
                lines = failures(result)
                self.assertEqual((result.returncode, result.stderr, len(lines)), (1, "", expected_count),
                                 result.stdout + result.stderr)
                self.assertTrue(all("; fix: " in line for line in lines), result.stdout)
                self.assertIn('"featured" must be an integer >= 1', lines[0])
                self.assertNotIn(secret, result.stdout)
                shutil.rmtree(reg)

    def test_duplicate_featured_order_and_repeated_key_fail_closed_and_retry_keeps_files(self):
        reg = self.registry("valid/listed-available", "valid/verified-driver", "valid/verified-skill", commit=False)
        keeper = reg / "listings/example-skill.json"
        before_keeper = keeper.read_bytes()
        edit_json(reg / "listings/example-driver.json", lambda d: d.update({"featured": 1}))
        edit_json(reg / "listings/example-tool.json", lambda d: d.update({"featured": 1}))
        git(reg, "init", "-q", "-b", "main")
        git(reg, "add", "-A")
        git(reg, "commit", "-q", "-m", "duplicate featured")
        git(reg, "update-ref", "refs/remotes/origin/main", "HEAD")

        dup = run("check", cwd=reg)
        lines = failures(dup)
        self.assertEqual((dup.returncode, dup.stderr, len(lines)), (1, "", 1), dup.stdout + dup.stderr)
        self.assertTrue(lines[0].startswith("listings/example-tool.json: "), lines[0])
        self.assertIn('"featured" order 1 is already used by example-driver', lines[0])
        self.assertIn("; fix: ", lines[0])

        bad_index = run("index", cwd=reg)
        self.assertEqual((bad_index.returncode, failures(bad_index)), (1, lines), bad_index.stdout + bad_index.stderr)
        self.assertIn("index: HEAD does not pass check", bad_index.stderr)
        self.assertEqual(keeper.read_bytes(), before_keeper)

        edit_json(reg / "listings/example-tool.json", lambda d: d.update({"featured": 2}))
        git(reg, "add", "listings/example-tool.json")
        git(reg, "commit", "-q", "-m", "resolve featured order")
        git(reg, "update-ref", "refs/remotes/origin/main", "HEAD")
        retry_check = run("check", "--rev", "HEAD", cwd=reg)
        self.assertEqual(retry_check.returncode, 0, retry_check.stdout + retry_check.stderr)
        retry_index = run("index", cwd=reg)
        self.assertEqual(retry_index.returncode, 0, retry_index.stdout + retry_index.stderr)
        by_id = {entry["id"]: entry for entry in json.loads(retry_index.stdout)["listings"]}
        self.assertEqual((by_id["example-driver"]["featured"], by_id["example-tool"]["featured"]), (1, 2))
        self.assertEqual(keeper.read_bytes(), before_keeper)

        shutil.rmtree(reg)
        reg = self.registry("valid/listed-available", commit=False)
        tool = reg / "listings/example-tool.json"
        tool.write_text(tool.read_text().replace("{", '{"featured": 1, "featured": 2,', 1))
        repeated = run("check", cwd=reg)
        lines = failures(repeated)
        self.assertEqual((repeated.returncode, len(lines)), (1, 1), repeated.stdout)
        self.assertIn('key "featured" appears twice', lines[0])

        shutil.rmtree(reg)
        reg = self.registry("valid/listed-available", "valid/verified-driver", commit=False)
        planted = "thr_syn-planted_4"
        edit_json(reg / "listings/example-driver.json", lambda d: d.update({"featured": 1}))
        edit_json(reg / "listings/example-tool.json", lambda d: d.update({"featured": 1}))
        (reg / "listings/example-driver.json").rename(reg / f"listings/{planted}.json")
        hidden = run("check", cwd=reg)
        self.assertEqual(hidden.returncode, 1, hidden.stdout)
        self.assertNotIn(planted, hidden.stdout)

    def test_featured_rank_cases_pass(self):
        result = subprocess.run([sys.executable, "-I", str(ROOT / "check" / "test_rank.py")],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK", result.stderr)


class FleetSettings(unittest.TestCase):
    def test_fleet_settings_declares_ci_checks_record_authors_and_models(self):
        fleet_path = ROOT / "docs" / "agents" / "fleet.md"
        self.assertTrue(fleet_path.is_file(), f"missing {fleet_path}")
        text = fleet_path.read_text(encoding="utf-8")
        sections = {}
        heading = None
        for line in text.splitlines():
            if line.startswith("## "):
                heading = line.strip()
                sections[heading] = []
            elif heading is not None:
                sections[heading].append(line)

        ci_lines = sections.get("## CI checks", [])
        checks = []
        for line in ci_lines:
            match = re.match(r"^\| *`([^`]+)` *\|", line)
            if match:
                checks.append(match.group(1))
        self.assertEqual(checks, ["check", "candidate-check", "skill-check"])

        workflow = (ROOT / ".github" / "workflows" / "check.yml").read_text(encoding="utf-8")
        job_names = set(re.findall(r"(?m)^    name: ([A-Za-z0-9_.-]+)\s*$", workflow))
        for check_name in checks:
            self.assertIn(check_name, job_names)

        identity_lines = sections.get("## GitHub identity", [])
        author_rows = [line for line in identity_lines if re.match(r"^\| *Record authors *\|", line)]
        self.assertEqual(len(author_rows), 1)
        parts = author_rows[0].split("|")
        self.assertEqual(len(parts), 4)
        self.assertEqual(parts[3].strip(), "")
        login = r"`[A-Za-z0-9](?:-?[A-Za-z0-9])*(?:\[bot\])?`"
        self.assertRegex(parts[2], rf"^\s*{login}(?:\s*,\s*{login})*\s*$")
        authors = [a.lower() for a in re.findall(r"`([^`]*)`", parts[2])]
        self.assertEqual(authors, ["openwiz[bot]", "jparker2006"])

        for section_name in (
            "## Models",
            "## Builder",
            "## Builder for small tickets",
            "## Reviewer for Claude-built",
            "## Reviewer for GPT-built",
            "## Fixer",
        ):
            body = "\n".join(sections.get(section_name, []))
            self.assertIn("--provider ", body, section_name)
            self.assertIn("--model ", body, section_name)
            self.assertIn("--reasoning-level ", body, section_name)

        self.assertNotRegex(text, r"\bthr_[A-Za-z0-9_-]+")
        self.assertNotIn("ClosedWiz", text)


class BuilderAttribution(unittest.TestCase):
    def _run_builder(self, body, *, via_stdin=False):
        if via_stdin:
            return subprocess.run(
                [sys.executable, "-I", str(CHECK), "check-builder", "--body-file", "-"],
                cwd=ROOT, input=body, capture_output=True, text=True, timeout=120,
            )
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as fh:
            fh.write(body)
            path = Path(fh.name)
        try:
            return run("check-builder", "--body-file", str(path), cwd=ROOT)
        finally:
            path.unlink(missing_ok=True)

    def test_pr_template_and_agents_md_require_builder_family_attribution(self):
        template_path = ROOT / ".github" / "pull_request_template.md"
        self.assertTrue(template_path.is_file(), f"missing {template_path}")
        template = template_path.read_text(encoding="utf-8")
        self.assertRegex(template, r"(?m)^## Builder\s*$")
        self.assertRegex(template, r"(?m)^Builder:\s+")
        checklist_lines = [line for line in template.splitlines() if line.lstrip().startswith("- [ ]")]
        self.assertTrue(
            any("Builder:" in line and "Built-by:" in line and "non-merge commit" in line.lower()
                for line in checklist_lines),
            "PR template checklist must explain where Builder: and Built-by: belong",
        )
        self.assertNotRegex(template, r"\bthr_[A-Za-z0-9_-]+")

        raw_result = self._run_builder(template)
        self.assertEqual(raw_result.returncode, 1, raw_result.stdout + raw_result.stderr)
        self.assertIn("check-builder: refused", raw_result.stdout + raw_result.stderr)
        for replacement in ("Builder: Cursor / Claude Opus 5.5", "Builder: human"):
            filled = re.sub(r"(?m)^Builder:.*$", replacement, template, count=1)
            filled_result = self._run_builder(filled)
            self.assertEqual(filled_result.returncode, 0, filled_result.stdout + filled_result.stderr)
            self.assertIn("check-builder: ok", filled_result.stdout)

        agents_path = ROOT / "AGENTS.md"
        self.assertTrue(agents_path.is_file(), f"missing {agents_path}")
        agents = agents_path.read_text(encoding="utf-8")
        self.assertRegex(agents, r"(?i)pull request description[^\n]*Builder:")
        self.assertRegex(agents, r"(?i)commit[^\n]*Built-by:[^\n]*non-merge commit")
        self.assertIn("noreply", agents.lower())
        self.assertIn("docs/agents/fleet.md", agents)
        self.assertIn("check-builder --body-file pr-body.md", agents)
        self.assertNotIn("--body-file <", agents)
        self.assertNotRegex(agents, r"\bthr_[A-Za-z0-9_-]+")
        sh_blocks = re.findall(r"```sh\n(.*?)```", agents, flags=re.S)
        self.assertTrue(sh_blocks, "AGENTS.md must include a sh command block")
        for block in sh_blocks:
            syntax = subprocess.run(["bash", "-n"], input=block, capture_output=True, text=True, timeout=30)
            self.assertEqual(syntax.returncode, 0, syntax.stderr)

    def test_check_builder_rejects_missing_placeholder_or_harness_only_bodies(self):
        bad_bodies = (
            ("missing-cursor-body",
             "<!-- CURSOR_AGENT_PR_BODY_BEGIN -->\n## My listing\nFive daily deals.\n<!-- CURSOR_AGENT_PR_BODY_END -->\n",
             False),
            ("unfilled-template",
             (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8"),
             False),
            ("harness-only-cursor", "## Builder\n\nBuilder: Cursor\n", False),
            ("harness-only-cursor-agent", "## Builder\n\nBuilder: Cursor Agent\n", False),
            ("harness-only-antigravity", "Builder: Antigravity\n", True),
            ("harness-only-google-antigravity", "## Builder\n\nBuilder: Google Antigravity\n", True),
            ("ambiguous-two-families-same-line", "## Builder\n\nBuilder: Claude / GPT\n", True),
            ("ambiguous-harness-and-two-families",
             "## Builder\n\nBuilder: Cursor / Claude Opus 5.5 + Gemini 4 Neon\n", True),
            ("non-exact-human-prefix", "## Builder\n\nBuilder: not human\n", True),
            ("non-exact-human-with-model", "## Builder\n\nBuilder: human / Claude Opus 5.5\n", True),
            ("non-exact-human-with-harness", "## Builder\n\nBuilder: human (Cursor)\n", True),
            ("conflicting-families-across-lines",
             "## Builder\n\nBuilder: Cursor / Claude Opus 5.5\n\nBuilt-by: gpt-6.2-sol\n", True),
            ("conflicting-human-and-model-across-lines",
             "## Builder\n\nBuilder: human\n\nBuilt-by: claude-opus-5-5\n", True),
            ("fenced-only", "## Summary\n\n```md\nBuilder: Claude Opus 5.5\n```\n", False),
            ("unclosed-fence", "## Summary\n\n```md\nBuilder: Claude Opus 5.5\n", True),
            ("indented-code-block", "## Summary\n\n    Builder: Claude Opus 5.5\n", True),
            ("html-comment-only", "<!-- Builder: Claude Opus 5.5 -->\n## My listing\nOne listing.\n", False),
            ("unclosed-html-comment", "<!--\nBuilder: Claude\n", True),
            ("unclosed-html-comment-with-heading",
             "<!-- forgot to close\n## Builder\nBuilder: Claude Opus 5.5\n", True),
            ("closed-comment-then-fenced-builder",
             "<!-- note -->\n```\nBuilder: Claude Opus 5.5\n```\n", True),
            ("mixed-placeholder", "Builder: Claude Opus 5.5\nBuilder: <human, or model>\n", False),
        )
        for label, body, via_stdin in bad_bodies:
            with self.subTest(case=label):
                result = self._run_builder(body, via_stdin=via_stdin)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("check-builder: refused", result.stdout + result.stderr)

    def test_check_builder_accepts_human_or_recognized_model_families(self):
        good_bodies = (
            ("human", "## Builder\n\nBuilder: human\n", False),
            ("human-case-insensitive", "## Builder\n\nBuilder: Human\n", True),
            ("cursor-claude", "## Builder\n\nBuilder: Cursor / Claude Opus 5.5\n", False),
            ("antigravity-claude", "## Builder\n\nBuilder: Google Antigravity, Claude Opus 5.5\n", True),
            ("codex", "## Facts\n\n- Builder: OpenAI Codex (gpt-6.2-sol)\n", False),
            ("gemini", "## Builder\n\nBuilder: Google Antigravity, Gemini 4 Neon, High\n", False),
            ("consistent-builder-and-built-by",
             "## Builder\n\nBuilder: Google Antigravity, Gemini 4 Neon, High\n\nBuilt-by: gemini-4-neon\n", True),
            ("cursor-grok", "## Builder\n\nBuilder: Cursor / Grok 4.7 High\n", False),
            ("built-by", "## My listing\n\nBuilt-by: claude-opus-5-5\n", False),
            ("fenced-comment-markers-around-visible-builder",
             "```html\n<!-- example opener\n```\nBuilder: Claude Opus 5.5\n```html\nexample closer -->\n```\n",
             True),
            ("fence-inside-html-comment-before-visible-builder",
             "<!--\n```\n-->\nBuilder: Claude Opus 5.5\n", True),
            ("inline-code-comment-opener-before-visible-builder",
             "Avoid leaving `<!--` unclosed.\n\nBuilder: Claude Opus 5.5\n", True),
            ("inline-comments-same-line-visible-builder",
             "<!-- note --> Builder: Claude Opus 5.5 <!-- trailing -->\n", True),
        )
        for label, body, via_stdin in good_bodies:
            with self.subTest(case=label):
                result = self._run_builder(body, via_stdin=via_stdin)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("check-builder: ok", result.stdout)


def _catches(reason):
    def mark(fn):
        fn._catches = reason
        return fn
    return mark


class CheckCommits(Temp):
    NOREPLY_AUTHOR = ("Synthetic Bot", "356443998+openwiz[bot]@users.noreply.github.com")
    NOREPLY_HUMAN = ("Synthetic Human", "123456+synthetic-human@users.noreply.github.com")

    def _repo(self):
        repo = Path(tempfile.mkdtemp(dir=self.tmp))
        self._git(repo, "init", "-q", "-b", "main")
        base = self._commit(
            repo,
            {"README.md": "base\n"},
            "initial base commit",
            author=self.NOREPLY_HUMAN,
            committer=self.NOREPLY_HUMAN,
        )
        return repo, base

    def _git(self, repo, *args, author=None, committer=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["HOME"] = str(self.tmp)
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_TERMINAL_PROMPT"] = "0"
        if author:
            env["GIT_AUTHOR_NAME"], env["GIT_AUTHOR_EMAIL"] = author
        if committer:
            env["GIT_COMMITTER_NAME"], env["GIT_COMMITTER_EMAIL"] = committer
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(repo), *args],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, f"git {' '.join(args)} failed: {result.stderr}")
        return result.stdout.strip()

    def _commit(self, repo, files, message, author=None, committer=None):
        author = author or self.NOREPLY_AUTHOR
        committer = committer or author
        for rel, content in files.items():
            self.write(repo / rel, content)
        self._git(repo, "add", "-A")
        self._git(repo, "commit", "-q", "--allow-empty", "-m", message, author=author, committer=committer)
        return self._git(repo, "rev-parse", "HEAD")

    def _run_commits(self, repo, base, body, *, rev="HEAD", via_stdin=False, omit_rev=False):
        args = ["check-commits", "--base", base]
        if not omit_rev:
            args += ["--rev", rev]
        if via_stdin:
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            return subprocess.run(
                [sys.executable, "-I", str(CHECK), *args, "--body-file", "-"],
                cwd=repo, input=body, capture_output=True, text=True, env=env, timeout=60,
            )
        body_path = Path(tempfile.mkdtemp(dir=self.tmp)) / "pr-body.md"
        body_path.write_text(body, encoding="utf-8")
        return run(*args, "--body-file", str(body_path), cwd=repo)

    @_catches("catches: non-noreply author or committer emails passing WizMarket CI or leaking offending emails in diagnostics")
    def test_c3_rejects_non_noreply_emails_without_echoing_address(self):
        cases = (
            ("vendor-author-and-committer", ("Bot", "agent@vendor.example"), ("Bot", "agent@vendor.example"), "author"),
            ("vendor-committer-only", self.NOREPLY_AUTHOR, ("Bot", "agent@vendor.example"), "committer"),
            ("github-noreply-as-author", ("Bot", "noreply@github.com"), self.NOREPLY_AUTHOR, "author"),
            ("zero-id-noreply", ("Bot", "0+bot@users.noreply.github.com"), self.NOREPLY_AUTHOR, "author"),
            ("lookalike-domain", ("Bot", "bot@users.noreply.github.com.evil.example"), self.NOREPLY_AUTHOR, "author"),
        )
        for label, author, committer, expected_role in cases:
            with self.subTest(case=label):
                repo, base = self._repo()
                sha = self._commit(
                    repo,
                    {"a.txt": f"{label}\n"},
                    "add listing\n\nBuilt-by: grok-4.7\n",
                    author=author,
                    committer=committer,
                )
                result = self._run_commits(repo, base, "Builder: Cursor / Grok 4.7\n", via_stdin=True)
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, output)
                self.assertIn("check-commits: refused", output)
                self.assertIn(sha[:12], output)
                self.assertIn(expected_role, output)
                self.assertNotIn(author[1], output)
                self.assertNotIn(committer[1], output)
                self.assertNotIn("vendor.example", output)

    @_catches("catches: GitHub noreply author/committer variants or committer-only noreply@github.com being falsely rejected")
    def test_c3_accepts_github_noreply_variants_and_committer_noreply_github(self):
        cases = (
            ("id-bot-noreply", self.NOREPLY_AUTHOR, self.NOREPLY_AUTHOR),
            ("id-user-noreply", self.NOREPLY_HUMAN, self.NOREPLY_HUMAN),
            ("plain-user-noreply", ("User", "octocat@users.noreply.github.com"), ("User", "octocat@users.noreply.github.com")),
            ("github-web-committer", self.NOREPLY_HUMAN, ("GitHub", "noreply@github.com")),
        )
        for label, author, committer in cases:
            with self.subTest(case=label):
                repo, base = self._repo()
                self._commit(
                    repo,
                    {"a.txt": f"{label}\n"},
                    "add listing\n\nBuilt-by: gemini-4-neon\n",
                    author=author,
                    committer=committer,
                )
                result = self._run_commits(repo, base, "Builder: Google Antigravity, Gemini 4 Neon\n")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("check-commits: ok", result.stdout)

    @_catches("catches: agent PR non-merge commits missing or faking Built-by/Fixed-by trailers passing CI")
    def test_agent_pr_requires_recognized_trailer_on_non_merge_commits(self):
        bad_messages = (
            ("no-trailer", "daily deals update\n"),
            ("trailer-without-blank-line", "daily deals update\nBuilt-by: grok-4.7\n"),
            ("trailer-in-earlier-paragraph", "daily deals update\n\nBuilt-by: grok-4.7\n\nTrailing prose paragraph.\n"),
            ("harness-only-cursor", "daily deals update\n\nBuilt-by: cursor\n"),
            ("harness-only-antigravity", "daily deals update\n\nBuilt-by: antigravity\n"),
            ("human-trailer-on-agent-pr", "daily deals update\n\nBuilt-by: human\n"),
            ("placeholder-trailer", "daily deals update\n\nBuilt-by: <model>\n"),
        )
        for label, message in bad_messages:
            with self.subTest(case=label):
                repo, base = self._repo()
                sha = self._commit(repo, {"a.txt": f"{label}\n"}, message)
                result = self._run_commits(repo, base, "Builder: Cursor / Grok 4.7\n", via_stdin=True)
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, output)
                self.assertIn("check-commits: refused", output)
                self.assertIn(sha[:12], output)

        good_messages = (
            ("built-by-claude", "add listing\n\nBuilt-by: claude-opus-5-5\nRequested-by: Wiz (Delivery)\n"),
            ("fixed-by-gpt", "fix listing\n\nFixed-by: gpt-6.2-sol\n"),
            ("built-by-grok", "add listing\n\nBuilt-by: grok-4.7\n"),
            ("built-by-gemini", "add listing\n\nBuilt-by: gemini-4-neon\n"),
        )
        for label, message in good_messages:
            with self.subTest(good=label):
                repo, base = self._repo()
                self._commit(repo, {"a.txt": f"{label}\n"}, message)
                result = self._run_commits(repo, base, "Builder: OpenAI Codex (gpt-6.2-sol)\n", omit_rev=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("check-commits: ok", result.stdout)

    @_catches("catches: merge commits being falsely refused for missing trailers or bypassing C3 email checks")
    def test_merge_commits_skip_trailer_check_but_keep_c3_check(self):
        repo, base = self._repo()
        self._git(repo, "checkout", "-q", "-b", "feature")
        self._commit(repo, {"feat.txt": "feature\n"}, "feature work\n\nBuilt-by: gemini-4-neon\n")
        self._git(repo, "checkout", "-q", "main")
        new_base = self._commit(repo, {"main.txt": "main update\n"}, "main work", author=self.NOREPLY_HUMAN)
        self._git(repo, "checkout", "-q", "feature")
        self._git(
            repo, "merge", "-q", "--no-ff", "main", "-m", "Merge branch 'main' into feature",
            author=self.NOREPLY_HUMAN, committer=("GitHub", "noreply@github.com"),
        )
        ok = self._run_commits(repo, new_base, "Builder: Google Antigravity, Gemini 4 Neon\n", via_stdin=True)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        # A merge commit with a non-noreply author must still fail C3.
        self._git(repo, "checkout", "-q", "main")
        newer_base = self._commit(repo, {"main2.txt": "main 2\n"}, "main work 2", author=self.NOREPLY_HUMAN)
        self._git(repo, "checkout", "-q", "feature")
        self._git(
            repo, "merge", "-q", "--no-ff", "main", "-m", "Merge main with bad email",
            author=("Bad Merger", "merger@vendor.example"), committer=("GitHub", "noreply@github.com"),
        )
        bad = self._run_commits(repo, newer_base, "Builder: Google Antigravity, Gemini 4 Neon\n", via_stdin=True)
        output = bad.stdout + bad.stderr
        self.assertEqual(bad.returncode, 1, output)
        self.assertIn("author", output)
        self.assertNotIn("merger@vendor.example", output)

    @_catches("catches: Builder: human exemption failing for real humans or being smuggled via malformed/conflicting PR bodies")
    def test_human_exemption_and_anti_bypass_boundaries(self):
        repo, base = self._repo()
        self._commit(repo, {"human.txt": "hi\n"}, "plain human commit without trailer", author=self.NOREPLY_HUMAN)

        for label, body in (("exact-human", "Builder: human\n"), ("case-insensitive-human", "## Builder\n\nBuilder: Human\n")):
            with self.subTest(human=label):
                ok = self._run_commits(repo, base, body, via_stdin=True)
                self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        # Malformed, missing, hidden, or conflicting human lines must NOT bypass trailer enforcement.
        for label, body in (
            ("empty-body", ""),
            ("missing-builder", "## Summary\nNo builder line.\n"),
            ("html-comment-human", "<!-- Builder: human -->\n"),
            ("fenced-human", "```md\nBuilder: human\n```\n"),
            ("non-exact-human", "Builder: human (Cursor)\n"),
            ("conflicting-human-and-agent", "Builder: human\nBuilt-by: claude-opus-5-5\n"),
        ):
            with self.subTest(bypass=label):
                bad = self._run_commits(repo, base, body, via_stdin=True)
                self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
                self.assertIn("check-commits: refused", bad.stdout + bad.stderr)

        # Builder: human must still enforce C3 commit emails.
        repo2, base2 = self._repo()
        self._commit(repo2, {"human.txt": "bad\n"}, "human commit", author=("Human", "person@personal.example"))
        bad_c3 = self._run_commits(repo2, base2, "Builder: human\n", via_stdin=True)
        output = bad_c3.stdout + bad_c3.stderr
        self.assertEqual(bad_c3.returncode, 1, output)
        self.assertNotIn("person@personal.example", output)

    @_catches("catches: empty range, unreadable body file, or invalid base/rev crashing or failing open")
    def test_empty_range_and_failure_paths_fail_closed(self):
        repo, base = self._repo()
        marker = repo / "untouched.txt"
        marker.write_text("keep\n", encoding="utf-8")

        empty = self._run_commits(repo, base, "Builder: Google Antigravity, Gemini 4 Neon\n", rev=base)
        self.assertEqual(empty.returncode, 0, empty.stdout + empty.stderr)
        self.assertIn("0 commits checked", empty.stdout)

        missing_body = run("check-commits", "--base", base, "--rev", "HEAD", "--body-file", str(self.tmp / "missing.md"), cwd=repo)
        self.assertEqual(missing_body.returncode, 1, missing_body.stdout + missing_body.stderr)
        self.assertIn("check-commits: refused", missing_body.stdout + missing_body.stderr)

        bad_base = self._run_commits(repo, "e" * 40, "Builder: human\n")
        self.assertEqual(bad_base.returncode, 1, bad_base.stdout + bad_base.stderr)
        self.assertIn("check-commits: refused", bad_base.stdout + bad_base.stderr)

        body_path = Path(tempfile.mkdtemp(dir=self.tmp)) / "body.md"
        body_path.write_text("Builder: human\n", encoding="utf-8")
        flag_base = run("check-commits", "--base=--all", "--rev", "HEAD", "--body-file", str(body_path), cwd=repo)
        self.assertEqual(flag_base.returncode, 1, flag_base.stdout + flag_base.stderr)
        self.assertIn("check-commits: refused", flag_base.stdout + flag_base.stderr)

        flag_rev = run("check-commits", "--base", base, "--rev=--all", "--body-file", str(body_path), cwd=repo)
        self.assertEqual(flag_rev.returncode, 1, flag_rev.stdout + flag_rev.stderr)
        self.assertIn("check-commits: refused", flag_rev.stdout + flag_rev.stderr)

        # Multiple bad commits in base..rev are all reported in one run without echoing emails.
        c_c3 = self._commit(
            repo, {"one.txt": "1\n"}, "like #87: has trailer, bad email\n\nBuilt-by: grok-4.7\n",
            author=("Bot", "agent@vendor.example"), committer=("Bot", "agent@vendor.example"),
        )
        c_tr = self._commit(repo, {"two.txt": "2\n"}, "like #72: valid email, missing trailer\n")
        multi = self._run_commits(repo, base, "Builder: Cursor / Grok 4.7\n", via_stdin=True)
        multi_out = multi.stdout + multi.stderr
        self.assertEqual(multi.returncode, 1, multi_out)
        self.assertIn(c_c3[:12], multi_out)
        self.assertIn(c_tr[:12], multi_out)
        self.assertNotIn("agent@vendor.example", multi_out)

        self.assertEqual(marker.read_text(encoding="utf-8"), "keep\n")

    @_catches("catches: check.yml missing check-commits wiring, unsafe ${{ }} shell interpolation, or broken base-revision fallback")
    def test_workflow_wires_check_commits_safely_with_env_and_fallback(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertRegex(text, r"pull_request:\s*\n(?:[ ]+#.*\n)*[ ]+types:\s*\[opened,\s*synchronize,\s*reopened,\s*edited\]")
        self.assertEqual(text.count("PR_BODY: ${{ github.event.pull_request.body }}"), 2)

        steps = workflow_steps()
        check_commit_steps = [s for s in steps["check"] if "check-commits" in s["run"]]
        self.assertEqual(len(check_commit_steps), 1, "check job must run check-commits in one step")
        step_run = check_commit_steps[0]["run"]
        self.assertIn("../trusted/check/check.py", step_run)
        self.assertIn("--body-file -", step_run)
        self.assertNotIn("${{", step_run, "PR body must come from env, never ${{ }} shell interpolation")

        cand_steps = [s for s in steps["candidate-check"] if "check-commits" in s["run"]]
        self.assertEqual(len(cand_steps), 1, "candidate-check must run check-commits when gate changes")
        self.assertNotIn("${{", cand_steps[0]["run"])
        self.assertIn('[ "$EVENT" = pull_request ]', cand_steps[0]["run"])

        # Execute the actual check job step script on a synthetic repo:
        # 1) Old base check without check-commits -> exits 0 with fallback notice.
        work = self.tmp / "wf"
        repo = work / "candidate"
        trusted = work / "trusted/check"
        repo.mkdir(parents=True)
        trusted.mkdir(parents=True)
        shutil.copytree(ROOT / "schema", work / "trusted/schema")
        self._git(repo, "init", "-q", "-b", "main")
        base = self._commit(repo, {"README.md": "base\n"}, "base", author=self.NOREPLY_HUMAN)
        self._commit(repo, {"a.txt": "ok\n"}, "work\n\nBuilt-by: gemini-4-neon\n")

        old_check = trusted / "check.py"
        old_check.write_text("import sys\nprint('usage: check.py {check,index,check-builder}')\n", encoding="utf-8")
        tricky_body = "-n $(echo INJECTED) `uname` 'quotes' \"double\"\n\nBuilder: Google Antigravity, Gemini 4 Neon\n"
        env = {"PATH": os.environ["PATH"], "HOME": str(self.tmp), "RECEIPT_BASE": base, "PR_BODY": tricky_body}
        fallback = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step_run],
            cwd=repo, env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(fallback.returncode, 0, fallback.stdout + fallback.stderr)
        self.assertIn("no check-commits", fallback.stdout)
        self.assertNotIn("INJECTED", fallback.stdout)

        # 2) Current check.py in trusted/ -> passes on valid commits and refuses bad commits without shell expansion.
        shutil.copy2(CHECK, old_check)
        passed = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step_run],
            cwd=repo, env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        self.assertIn("check-commits: ok", passed.stdout)
        self.assertNotIn("INJECTED", passed.stdout)

        self._commit(repo, {"b.txt": "bad\n"}, "no trailer commit")
        failed = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step_run],
            cwd=repo, env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(failed.returncode, 1, failed.stdout + failed.stderr)
        self.assertIn("check-commits: refused", failed.stdout + failed.stderr)


class Relationships(Temp):
    def _fresh_registry(self, *folders, commit=False):
        reg = Path(tempfile.mkdtemp(dir=self.tmp))
        for folder in folders:
            shutil.copytree(FIXTURES / folder, reg, dirs_exist_ok=True)
        if commit:
            git(reg, "init", "-q", "-b", "main")
            git(reg, "add", "-A")
            git(reg, "commit", "-q", "-m", "registry")
            git(reg, "update-ref", "refs/remotes/origin/main", "HEAD")
        return reg

    def _sample(self, **overrides):
        record = {
            "id": "example-driver",
            "relationship": "partner",
            "disclosure": "OpenWiz and Example Driver co-maintain the integration.",
            "partner_ok": True,
            "recorded_at": "2026-12-16T00:00:00Z",
        }
        record.update(overrides)
        return record

    @_catches("catches: check.py failing on a valid relationships/<id>.json sidecar, rejecting relationships/README.md, or breaking the empty-relationships baseline")
    def test_valid_relationship_files_and_empty_baseline_pass(self):
        schema_path = ROOT / "schema" / "relationship.v1.json"
        self.assertTrue(schema_path.is_file(), "schema/relationship.v1.json must exist")
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual(schema.get("additionalProperties"), False)
        self.assertEqual(
            schema.get("required"),
            ["id", "relationship", "disclosure", "partner_ok", "recorded_at"],
        )
        self.assertEqual(
            schema["properties"]["relationship"]["enum"],
            ["partner", "affiliate", "none"],
        )
        self.assertEqual(schema["properties"]["partner_ok"]["type"], "boolean")
        self.assertTrue((ROOT / "relationships" / "README.md").is_file(), "relationships/README.md must exist")

        baseline = self._fresh_registry("valid/verified-driver", commit=True)
        res_empty = run("check", cwd=baseline)
        self.assertEqual(res_empty.returncode, 0, res_empty.stdout + res_empty.stderr)
        self.assertEqual(res_empty.stdout, "check: ok, 1 listings and 1 receipts checked\n")

        self.write(baseline / "relationships/README.md", "# Relationships\n\nPublic per-listing disclosures.\n")
        git(baseline, "add", "-A")
        git(baseline, "commit", "-q", "-m", "readme")
        git(baseline, "update-ref", "refs/remotes/origin/main", "HEAD")
        res_readme = run("check", "--rev", "HEAD", cwd=baseline)
        self.assertEqual(res_readme.returncode, 0, res_readme.stdout + res_readme.stderr)
        self.assertEqual(res_readme.stdout, "check: ok, 1 listings and 1 receipts checked\n")

        for rel_value, partner_ok in (("partner", True), ("affiliate", False), ("none", False)):
            with self.subTest(relationship=rel_value, partner_ok=partner_ok):
                reg = self._fresh_registry("valid/verified-driver", commit=False)
                self.write(reg / "relationships/README.md", "# Relationships\n")
                self.write(
                    reg / "relationships/example-driver.json",
                    json.dumps(self._sample(relationship=rel_value, partner_ok=partner_ok), indent=2) + "\n",
                )
                work = run("check", cwd=reg)
                self.assertEqual(work.returncode, 0, work.stdout + work.stderr)
                self.assertEqual(work.stdout, "check: ok, 1 listings and 1 receipts checked\n")
                git(reg, "init", "-q", "-b", "main")
                git(reg, "add", "-A")
                git(reg, "commit", "-q", "-m", "with relationship")
                git(reg, "update-ref", "refs/remotes/origin/main", "HEAD")
                rev = run("check", "--rev", "HEAD", cwd=reg)
                self.assertEqual(rev.returncode, 0, rev.stdout + rev.stderr)
                idx = run("index", cwd=reg)
                self.assertEqual(idx.returncode, 0, idx.stdout + idx.stderr)
                indexed = json.loads(idx.stdout)
                self.assertNotIn("partner_ok", indexed["listings"][0])
                self.assertNotIn("relationship", indexed["listings"][0])

    @_catches("catches: check.py accepting a relationship sidecar with a missing required field, extra field, unknown relationship enum, non-boolean partner_ok, invalid disclosure or recorded_at, malformed JSON, or repeated keys")
    def test_relationship_rejects_missing_unknown_and_invalid_fields(self):
        cases = []
        for field in ("id", "relationship", "disclosure", "partner_ok", "recorded_at"):
            doc = self._sample()
            del doc[field]
            cases.append((f"missing-{field}", json.dumps(doc), f'missing field "{field}"'))
        cases.extend([
            ("unknown-field", json.dumps(self._sample(evidence="private note")), 'unknown field "evidence"'),
            ("unknown-relationship", json.dumps(self._sample(relationship="sponsor")), '"relationship" must be'),
            ("non-string-relationship", json.dumps(self._sample(relationship=123)), '"relationship" must be'),
            ("string-partner-ok", json.dumps(self._sample(partner_ok="true")), '"partner_ok" must be a boolean'),
            ("int-partner-ok", json.dumps(self._sample(partner_ok=1)), '"partner_ok" must be a boolean'),
            ("null-partner-ok", json.dumps(self._sample(partner_ok=None)), '"partner_ok" must be a boolean'),
            ("empty-disclosure", json.dumps(self._sample(disclosure="")), '"disclosure" must be'),
            ("blank-disclosure", json.dumps(self._sample(disclosure="   ")), '"disclosure" must be'),
            ("multiline-disclosure", json.dumps(self._sample(disclosure="Line 1\nLine 2")), '"disclosure" must be'),
            ("date-only-recorded-at", json.dumps(self._sample(recorded_at="2026-12-16")), '"recorded_at" must be'),
            ("offset-recorded-at", json.dumps(self._sample(recorded_at="2026-12-16T00:00:00+02:00")), '"recorded_at" must be'),
            ("impossible-date-recorded-at", json.dumps(self._sample(recorded_at="2026-02-30T00:00:00Z")), '"recorded_at" must be'),
            ("year-zero-recorded-at", json.dumps(self._sample(recorded_at="0000-01-01T00:00:00Z")), '"recorded_at" must be'),
            ("newline-recorded-at", json.dumps(self._sample(recorded_at="2026-12-16T00:00:00Z\n")), '"recorded_at" must be'),
            ("non-object-json", "[]", "must be one JSON object"),
            ("invalid-json", "{not json", "is not standard JSON"),
            (
                "repeated-key",
                '{"id":"example-driver","relationship":"partner","relationship":"none",'
                '"disclosure":"One sentence.","partner_ok":true,"recorded_at":"2026-12-16T00:00:00Z"}',
                'key "relationship" appears twice',
            ),
        ])
        for label, payload, expected in cases:
            with self.subTest(case=label):
                reg = self._fresh_registry("valid/verified-driver", commit=False)
                self.write(reg / "relationships/example-driver.json", payload)
                result = run("check", cwd=reg)
                lines = failures(result)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertTrue(
                    any(line.startswith("relationships/example-driver.json: ") and expected in line for line in lines),
                    lines,
                )

    @_catches("catches: check.py accepting a relationship file whose id names no listing, disagrees with the file name, or uses an invalid or symlinked path under relationships/")
    def test_relationship_rejects_missing_listing_filename_mismatch_and_bad_paths(self):
        reg = self._fresh_registry("valid/verified-driver", commit=False)
        self.write(
            reg / "relationships/no-such-listing.json",
            json.dumps(self._sample(id="no-such-listing")) + "\n",
        )
        res_missing = run("check", cwd=reg)
        self.assertEqual(res_missing.returncode, 1, res_missing.stdout)
        self.assertTrue(
            any(line.startswith("relationships/no-such-listing.json: ") and "names no listing" in line
                for line in failures(res_missing)),
            res_missing.stdout,
        )
        git(reg, "init", "-q", "-b", "main")
        git(reg, "add", "-A")
        git(reg, "commit", "-q", "-m", "missing listing")
        res_missing_rev = run("check", "--rev", "HEAD", cwd=reg)
        self.assertEqual(res_missing_rev.returncode, 1, res_missing_rev.stdout)
        self.assertIn("names no listing", res_missing_rev.stdout)

        reg2 = self._fresh_registry("valid/verified-driver", "valid/listed-available", commit=False)
        self.write(
            reg2 / "relationships/example-driver.json",
            json.dumps(self._sample(id="example-tool")) + "\n",
        )
        res_mismatch = run("check", cwd=reg2)
        self.assertEqual(res_mismatch.returncode, 1, res_mismatch.stdout)
        self.assertIn("does not match file name", res_mismatch.stdout)

        reg3 = self._fresh_registry("valid/verified-driver", commit=False)
        self.write(reg3 / "relationships/Example_Driver.json", json.dumps(self._sample()) + "\n")
        res_bad_name = run("check", cwd=reg3)
        self.assertEqual(res_bad_name.returncode, 1, res_bad_name.stdout)
        self.assertIn("is not a valid id", res_bad_name.stdout)

        reg4 = self._fresh_registry("valid/verified-driver", commit=False)
        self.write(reg4 / "relationships/nested/example-driver.json", json.dumps(self._sample()) + "\n")
        self.write(reg4 / "relationships/notes.txt", "extra\n")
        res_stray = run("check", cwd=reg4)
        self.assertEqual(res_stray.returncode, 1, res_stray.stdout)
        self.assertIn("relationships/ holds only README.md and <id>.json files", res_stray.stdout)

        reg5 = self._fresh_registry("valid/verified-driver", commit=False)
        (reg5 / "relationships").mkdir(parents=True, exist_ok=True)
        (reg5 / "relationships/example-driver.json").symlink_to("../listings/example-driver.json")
        res_symlink = run("check", cwd=reg5)
        self.assertEqual(res_symlink.returncode, 1, res_symlink.stdout)
        self.assertIn("must be a regular file or folder, not a link or submodule", res_symlink.stdout)

        reg6 = self._fresh_registry("valid/verified-driver", commit=False)
        (reg6 / "relationships").write_text("not a folder\n")
        res_file = run("check", cwd=reg6)
        self.assertEqual(res_file.returncode, 1, res_file.stdout)
        self.assertIn("must be a folder, not a file, link or submodule", res_file.stdout)

    @_catches("catches: secrets, private ids, machine paths, or personal email addresses leaking through relationships files (raw or JSON-escaped, working tree or committed --rev HEAD) or a failed relationship check corrupting listings on retry")
    def test_relationship_privacy_scan_and_safe_retry_after_broken_sidecar(self):
        token = "gh" + "p_" + "A1b2" * 9
        private_cases = (
            ("raw-token", json.dumps(self._sample(disclosure=f"Partner note with {token}.")), "a token"),
            ("private-id", json.dumps(self._sample(disclosure="Agreed in thr_" + "a1b2c3d4e5.")), "a private id"),
            ("machine-path", json.dumps(self._sample(disclosure="Stored at /home/example-user/doc.md.")), "a machine path"),
            (
                "json-escaped-path",
                '{"id":"example-driver","relationship":"partner",'
                '"disclosure":"Stored at \\u002fhome\\u002fexample-user\\u002fdoc.md.",'
                '"partner_ok":true,"recorded_at":"2026-12-16T00:00:00Z"}',
                "a machine path",
            ),
            ("raw-email", json.dumps(self._sample(disclosure="Contact person@example.com for partner details.")), "an email address"),
            (
                "json-escaped-email",
                '{"id":"example-driver","relationship":"partner",'
                '"disclosure":"Contact person\\u0040example.com for partner details.",'
                '"partner_ok":true,"recorded_at":"2026-12-16T00:00:00Z"}',
                "an email address",
            ),
        )
        for label, payload, expected in private_cases:
            with self.subTest(case=label):
                reg = self._fresh_registry("valid/verified-driver", commit=False)
                self.write(reg / "relationships/example-driver.json", payload)
                result = run("check", cwd=reg)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(expected, result.stdout)
                if "email" in label:
                    git(reg, "init", "-q", "-b", "main")
                    git(reg, "add", "-A")
                    git(reg, "commit", "-q", "-m", "email disclosure")
                    rev = run("check", "--rev", "HEAD", cwd=reg)
                    self.assertEqual(rev.returncode, 1, rev.stdout)
                    self.assertIn(expected, rev.stdout)

        reg_readme = self._fresh_registry("valid/verified-driver", commit=False)
        self.write(reg_readme / "relationships/README.md", f"Private token {token}\n")
        res_readme = run("check", cwd=reg_readme)
        self.assertEqual(res_readme.returncode, 1, res_readme.stdout)
        self.assertIn("a token", res_readme.stdout)

        reg_readme_email = self._fresh_registry("valid/verified-driver", commit=False)
        self.write(reg_readme_email / "relationships/README.md", "Contact person@example.com\n")
        res_readme_email = run("check", cwd=reg_readme_email)
        self.assertEqual(res_readme_email.returncode, 1, res_readme_email.stdout)
        self.assertIn("an email address", res_readme_email.stdout)

        reg_retry = self._fresh_registry("valid/verified-driver", commit=False)
        listing_path = reg_retry / "listings/example-driver.json"
        listing_before = listing_path.read_bytes()
        sidecar = reg_retry / "relationships/example-driver.json"
        self.write(sidecar, '{"id": "example-driver", "relationship": "partner"')
        failed = run("check", cwd=reg_retry)
        self.assertEqual(failed.returncode, 1, failed.stdout)
        self.assertIn("is not standard JSON", failed.stdout)
        self.assertEqual(listing_path.read_bytes(), listing_before)
        self.write(sidecar, json.dumps(self._sample(), indent=2) + "\n")
        passed = run("check", cwd=reg_retry)
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        self.assertEqual(listing_path.read_bytes(), listing_before)

    @_catches("catches: test_valid_relationship_files_and_empty_baseline_pass failing once the live repository contains a valid relationships/<id>.json sidecar")
    def test_live_tree_with_valid_sidecar_does_not_break_relationship_tests(self):
        copy = Path(tempfile.mkdtemp(dir=self.tmp))
        for folder in ("check", "schema", "relationships", "fixtures"):
            shutil.copytree(ROOT / folder, copy / folder)
        self.write(
            copy / "relationships/example-driver.json",
            json.dumps(self._sample(), indent=2) + "\n",
        )
        result = subprocess.run(
            [
                sys.executable, "-I", str(copy / "check" / "test_check.py"),
                "Relationships.test_valid_relationship_files_and_empty_baseline_pass",
            ],
            cwd=copy,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)



class Mcp(Temp):
    PINNED = "v2/valid/verified-driver"

    def _fresh(self, *folders, commit=False):
        reg = Path(tempfile.mkdtemp(dir=self.tmp))
        for folder in folders:
            shutil.copytree(FIXTURES / folder, reg, dirs_exist_ok=True)
        if commit:
            self._commit(reg, "registry")
        return reg

    def _commit(self, reg, message):
        if not (reg / ".git").exists():
            git(reg, "init", "-q", "-b", "main")
        git(reg, "add", "-A")
        git(reg, "commit", "-q", "--allow-empty", "-m", message)
        git(reg, "update-ref", "refs/remotes/origin/main", "HEAD")

    def _stdio(self, **overrides):
        record = {
            "id": "verified-pinned",
            "transport": "stdio",
            "command": "npx",
            "args": ["-y", "@example/mcp-server@1.2.3"],
            "env_names": ["EXAMPLE_API_KEY"],
            "scope_hint": "project",
            "touches": ["network", "secrets"],
        }
        record.update(overrides)
        return {k: v for k, v in record.items() if v is not ...}

    def _http(self, **overrides):
        record = {
            "id": "verified-pinned",
            "transport": "http",
            "url": "https://mcp.example.com/v1",
            "env_names": [],
            "scope_hint": "user",
            "touches": [],
        }
        record.update(overrides)
        return {k: v for k, v in record.items() if v is not ...}

    def _sidecar_check(self, payload, name="verified-pinned", folders=None):
        reg = self._fresh(*(folders or (self.PINNED,)))
        self.write(reg / f"mcp/{name}.json", payload if isinstance(payload, str) else json.dumps(payload, indent=2) + "\n")
        return reg, run("check", cwd=reg)

    def _assert_refused(self, result, expected, name="verified-pinned"):
        lines = failures(result)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue(any(line.startswith(f"mcp/{name}.json: ") and expected in line for line in lines), lines)

    @_catches("catches: the market check refusing a valid stdio or http mcp sidecar for a verified listing, refusing mcp/README.md, or changing its output when there are no mcp files")
    def test_valid_sidecar_passes_and_no_mcp_files_change_nothing(self):
        schema = json.loads((ROOT / "schema" / "mcp.v1.json").read_text(encoding="utf-8"))
        self.assertEqual(schema.get("additionalProperties"), False)
        self.assertEqual(schema["required"], ["id", "transport", "env_names", "scope_hint", "touches"])
        self.assertEqual(schema["properties"]["transport"]["enum"], ["stdio", "http"])
        self.assertEqual(schema["properties"]["scope_hint"]["enum"], ["project", "user"])
        self.assertEqual(schema["properties"]["touches"]["items"]["enum"], ["repos", "network", "secrets", "money"])
        self.assertTrue((ROOT / "mcp" / "README.md").is_file(), "mcp/README.md must exist")

        baseline = self._fresh(self.PINNED, commit=True)
        before = (run("check", cwd=baseline), run("check", "--rev", "HEAD", cwd=baseline), run("index", cwd=baseline))
        for result in before[:2]:
            self.assertEqual((result.returncode, result.stdout), (0, "check: ok, 1 listings and 1 receipts checked\n"))
        self.write(baseline / "mcp/README.md", "# MCP server records\n")
        self._commit(baseline, "readme only")
        after = (run("check", cwd=baseline), run("check", "--rev", "HEAD", cwd=baseline), run("index", cwd=baseline))
        self.assertEqual([(r.returncode, r.stdout, r.stderr) for r in after[:2]],
                         [(r.returncode, r.stdout, r.stderr) for r in before[:2]])
        index_before, index_after = (r.stdout.replace(json.loads(r.stdout)["commit"], "<head>") for r in (before[2], after[2]))
        self.assertEqual((after[2].returncode, index_after), (0, index_before))
        self.assertIn('"commit": "<head>"', index_after)

        for label, record in (("stdio", self._stdio()), ("http", self._http()),
                              ("stdio-no-args-no-env", self._stdio(args=[], env_names=[], touches=[], scope_hint="user")),
                              ("every-touch", self._stdio(touches=["repos", "network", "secrets", "money"]))):
            with self.subTest(case=label):
                reg = self._fresh(self.PINNED, "valid/listed-available")
                self.write(reg / "mcp/README.md", "# MCP server records\n")
                self.write(reg / "mcp/verified-pinned.json", json.dumps(record, indent=2) + "\n")
                work = run("check", cwd=reg)
                self.assertEqual((work.returncode, work.stdout), (0, "check: ok, 2 listings and 1 receipts checked\n"),
                                 work.stdout + work.stderr)
                self._commit(reg, "with mcp")
                rev = run("check", "--rev", "HEAD", cwd=reg)
                self.assertEqual(rev.returncode, 0, rev.stdout + rev.stderr)
                indexed = json.loads(run("index", cwd=reg).stdout)
                self.assertFalse({"transport", "env_names", "touches"} & set(indexed["listings"][0]))

    @_catches("catches: an mcp.v1 schema pattern that a JSON Schema validator's search lets through with a trailing newline, which the check's fullmatch refuses, so the contract and the check disagree")
    def test_schema_patterns_refuse_a_trailing_newline(self):
        props = json.loads((ROOT / "schema" / "mcp.v1.json").read_text(encoding="utf-8"))["properties"]
        samples = (("id", props["id"], "verified-pinned"), ("command", props["command"], "npx"),
                   ("args", props["args"]["items"], "-y"), ("url", props["url"], "https://mcp.example.com/"),
                   ("env_names", props["env_names"]["items"], "EXAMPLE_API_KEY"))
        for key, prop, good in samples:
            with self.subTest(field=key):
                self.assertIsNotNone(re.search(prop["pattern"], good))
                self.assertIsNone(re.search(prop["pattern"], good + "\n"))

    @_catches("catches: the market check accepting an mcp sidecar with a missing field, an unknown field, an unknown transport, the wrong fields for its transport, a value in env_names, or a malformed shape")
    def test_sidecar_refuses_missing_unknown_and_invalid_fields(self):
        cases = []
        for field in ("id", "transport", "env_names", "scope_hint", "touches"):
            cases.append((f"missing-{field}", self._stdio(**{field: ...}), f'missing field "{field}"'))
        cases += [
            ("stdio-missing-command", self._stdio(command=...), 'missing field "command"'),
            ("stdio-missing-args", self._stdio(args=...), 'missing field "args"'),
            ("http-missing-url", self._http(url=...), 'missing field "url"'),
            ("stdio-with-url", self._stdio(url="https://mcp.example.com/"), '"url" is only for transport "http"'),
            ("http-with-command", self._http(command="npx"), '"command" is only for transport "stdio"'),
            ("http-with-args", self._http(args=[]), '"args" is only for transport "stdio"'),
            ("unknown-field", self._stdio(env={"EXAMPLE_API_KEY": "x"}), 'unknown field "env"'),
            ("unknown-transport", self._stdio(transport="sse"), '"transport" must be "stdio" or "http"'),
            ("transport-not-string", self._stdio(transport=["stdio"]), '"transport" must be "stdio" or "http"'),
            ("transport-case", self._stdio(transport="STDIO"), '"transport" must be "stdio" or "http"'),
            ("env-value-assignment", self._stdio(env_names=["EXAMPLE_API_KEY=abc123"]), '"env_names[0]" must be'),
            ("env-value-lowercase", self._stdio(env_names=["EXAMPLE_API_KEY", "abc123def456"]), '"env_names[1]" must be'),
            ("env-value-empty", self._stdio(env_names=[""]), '"env_names[0]" must be'),
            ("env-leading-digit", self._stdio(env_names=["1KEY"]), '"env_names[0]" must be'),
            ("env-names-twice", self._stdio(env_names=["EXAMPLE_API_KEY", "EXAMPLE_API_KEY"]), '"env_names" names "EXAMPLE_API_KEY" twice'),
            ("env-names-object", self._stdio(env_names={"EXAMPLE_API_KEY": "abc"}), '"env_names" must be a list'),
            ("env-names-number", self._stdio(env_names=[7]), '"env_names[0]" must be'),
            ("unknown-scope", self._stdio(scope_hint="global"), '"scope_hint" must be "project" or "user"'),
            ("unknown-touch", self._stdio(touches=["filesystem"]), '"touches[0]" must be'),
            ("touch-twice", self._stdio(touches=["network", "network"]), '"touches" names "network" twice'),
            ("touches-string", self._stdio(touches="network"), '"touches" must be a list'),
            ("command-empty", self._stdio(command=""), '"command" must be'),
            ("command-with-space", self._stdio(command="npx -y pkg"), '"command" must be'),
            ("command-flag", self._stdio(command="--yes"), '"command" must be'),
            ("command-not-string", self._stdio(command=["npx"]), '"command" must be'),
            ("args-string", self._stdio(args="-y pkg"), '"args" must be a list'),
            ("arg-multiline", self._stdio(args=["-y", "pkg\n--evil"]), '"args[1]" must be'),
            ("arg-empty", self._stdio(args=[""]), '"args[0]" must be'),
            ("arg-number", self._stdio(args=[3]), '"args[0]" must be'),
            ("http-plain-url", self._http(url="http://mcp.example.com/"), '"url" must be an https:// URL'),
            ("http-url-newline", self._http(url="https://mcp.example.com/\n"), '"url" must be an https:// URL'),
            ("non-object", "[]", "must be one JSON object"),
            ("invalid-json", "{not json", "is not standard JSON"),
            ("repeated-id", '{"id":"verified-pinned","id":"example-tool","transport":"http","url":"https://mcp.example.com/",'
                            '"env_names":[],"scope_hint":"user","touches":[]}', 'key "id" appears twice'),
        ]
        for label, payload, expected in cases:
            with self.subTest(case=label):
                _, result = self._sidecar_check(payload, folders=(self.PINNED, "valid/listed-available"))
                self._assert_refused(result, expected)
        _, shown = self._sidecar_check(self._stdio(env_names=["EXAMPLE_API_KEY=abc123"]))
        self.assertNotIn("abc123", shown.stdout)

    @_catches("catches: the market check accepting an mcp sidecar whose id names a listing that is not verified, no listing, another file's listing, or a stray path under mcp/")
    def test_sidecar_refuses_unverified_or_missing_listing_and_bad_paths(self):
        _, unverified = self._sidecar_check(self._stdio(id="example-tool"), name="example-tool",
                                            folders=(self.PINNED, "valid/listed-available"))
        self._assert_refused(unverified, 'names listing "example-tool", which is not verified', name="example-tool")
        reg, missing = self._sidecar_check(self._stdio(id="no-such-listing"), name="no-such-listing")
        self._assert_refused(missing, '"id" "no-such-listing" names no listing', name="no-such-listing")
        self._commit(reg, "missing listing")
        missing_rev = run("check", "--rev", "HEAD", cwd=reg)
        self._assert_refused(missing_rev, "names no listing", name="no-such-listing")
        _, mismatch = self._sidecar_check(self._stdio(id="example-tool"),
                                          folders=(self.PINNED, "valid/listed-available"))
        self._assert_refused(mismatch, 'does not match file name "verified-pinned"')
        _, bad_name = self._sidecar_check(self._stdio(), name="Example_Driver")
        self.assertEqual(bad_name.returncode, 1, bad_name.stdout)
        self.assertIn('the file name "Example_Driver" is not a valid id', bad_name.stdout)

        stray = self._fresh(self.PINNED)
        self.write(stray / "mcp/nested/verified-pinned.json", json.dumps(self._stdio()) + "\n")
        self.write(stray / "mcp/notes.txt", "extra\n")
        result = run("check", cwd=stray)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(result.stdout.count("mcp/ holds only README.md and <id>.json files"), 2, result.stdout)
        link = self._fresh(self.PINNED)
        (link / "mcp").mkdir()
        (link / "mcp/verified-pinned.json").symlink_to("../listings/verified-pinned.json")
        result = run("check", cwd=link)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("mcp/verified-pinned.json: must be a regular file or folder, not a link", result.stdout)
        as_file = self._fresh(self.PINNED)
        (as_file / "mcp").write_text("not a folder\n")
        result = run("check", cwd=as_file)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("mcp: must be a folder, not a file, link or submodule", result.stdout)

    @_catches("catches: the market check accepting an mcp sidecar that carries a secret value in command, args or url (raw, JSON-escaped or committed), printing that value, or a failed check changing the listing so a retry loses data")
    def test_sidecar_refuses_secret_values_and_retry_keeps_listing(self):
        token = "gh" + "p_" + "Z9y8" * 9
        cases = (
            ("token-in-args", self._stdio(args=["--token", token]), "holds what looks like a token"),
            ("env-assignment-in-args", self._stdio(args=["-y", "@example/mcp-server@1.2.3", "EXAMPLE_TOKEN=s3cr3tvalue"]),
             '"args[2]" looks like it holds a secret value'),
            ("flag-equals-value", self._stdio(args=["--api-key=s3cr3tvalue"]), '"args[0]" looks like it holds a secret value'),
            ("flag-then-value", self._stdio(args=["--api-key", "s3cr3tvalue"]), '"args[1]" looks like it holds a secret value'),
            ("password-flag-then-value", self._stdio(args=["--password", "s3cr3tvalue"]), '"args[1]" looks like it holds a secret value'),
            ("url-query-token", self._http(url="https://mcp.example.com/v1?token=s3cr3tvalue"), '"url" looks like it holds a secret value'),
            ("url-userinfo", self._http(url="https://user:s3cr3tvalue@mcp.example.com/"), "a token"),
            ("command-assignment", self._stdio(command="SECRET=s3cr3tvalue"), '"command" looks like it holds a secret value'),
            ("escaped-token", json.dumps(self._stdio(args=[token])).replace("gh", "\\u0067h"), "holds what looks like a token"),
        )
        for label, payload, expected in cases:
            with self.subTest(case=label):
                reg, result = self._sidecar_check(payload)
                self._assert_refused(result, expected)
                self.assertNotIn("s3cr3tvalue", result.stdout)
                self.assertNotIn(token, result.stdout)
                self._commit(reg, "secret")
                committed = run("check", "--rev", "HEAD", cwd=reg)
                self.assertEqual(committed.returncode, 1, committed.stdout)
        for label, record in (("flag-then-flag", self._stdio(args=["--api-key", "--verbose"])),
                              ("max-tokens", self._stdio(args=["--max-tokens=100"])),
                              ("token-file", self._stdio(args=["--token-file", "token.txt"]))):
            with self.subTest(allowed=label):
                _, result = self._sidecar_check(record)
                self.assertEqual(result.returncode, 0, result.stdout)

        reg = self._fresh(self.PINNED)
        listing = reg / "listings/verified-pinned.json"
        listing_before = listing.read_bytes()
        sidecar = reg / "mcp/verified-pinned.json"
        self.write(sidecar, '{"id": "verified-pinned", "transport": "stdio"')
        failed = run("check", cwd=reg)
        self._assert_refused(failed, "is not standard JSON")
        self.assertEqual(listing.read_bytes(), listing_before)
        self.write(sidecar, json.dumps(self._stdio(), indent=2) + "\n")
        passed = run("check", cwd=reg)
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        self.assertEqual(listing.read_bytes(), listing_before)
        self.assertEqual(json.loads(sidecar.read_text()), self._stdio())


    @_catches("catches: an mcp sidecar counting for a verified listing with no valid package pin (a driver pinned only by its receipt, a skill, or a package block the check cannot read), or for a listing whose own file is ambiguous")
    def test_sidecar_needs_a_verified_listing_with_a_package_pin(self):
        no_pin = 'which has no valid package pin'
        _, eligible = self._sidecar_check(self._stdio())
        self.assertEqual((eligible.returncode, eligible.stdout), (0, "check: ok, 1 listings and 1 receipts checked\n"),
                         eligible.stdout + eligible.stderr)
        _, receipt_only = self._sidecar_check(self._stdio(id="example-driver"), name="example-driver",
                                              folders=("valid/verified-driver",))
        self._assert_refused(receipt_only, f'names listing "example-driver", {no_pin}', name="example-driver")
        _, skill = self._sidecar_check(self._stdio(id="example-skill"), name="example-skill",
                                       folders=("valid/verified-skill",))
        self._assert_refused(skill, f'names listing "example-skill", {no_pin}', name="example-skill")
        _, listed = self._sidecar_check(self._stdio(id="pinned-driver"), name="pinned-driver",
                                        folders=("v2/valid/listed-driver",))
        self._assert_refused(listed, 'names listing "pinned-driver", which is not verified', name="pinned-driver")

        incomplete = self._fresh(self.PINNED)
        listing = incomplete / "listings/verified-pinned.json"
        data = json.loads(listing.read_text())
        del data["package"]["sha256"]
        self.write(listing, json.dumps(data, indent=2) + "\n")
        self.write(incomplete / "mcp/verified-pinned.json", json.dumps(self._stdio()) + "\n")
        self._assert_refused(run("check", cwd=incomplete), f'names listing "verified-pinned", {no_pin}')

        ambiguous = self._fresh(self.PINNED)
        listing = ambiguous / "listings/verified-pinned.json"
        listing.write_text(listing.read_text().replace('"status": "verified",', '"status": "listed", "status": "verified",'))
        self.write(ambiguous / "mcp/verified-pinned.json", json.dumps(self._stdio()) + "\n")
        result = run("check", cwd=ambiguous)
        self._assert_refused(result, '"id" "verified-pinned" names no listing')
        self.assertIn('listings/verified-pinned.json: key "status" appears twice', result.stdout)
        self._commit(ambiguous, "ambiguous listing")
        self._assert_refused(run("check", "--rev", "HEAD", cwd=ambiguous), "names no listing")

    @_catches("catches: a boolean negation option such as --no-token treated as a credential flag, so a credential-free positional argument after it is refused")
    def test_negated_boolean_flag_is_not_a_credential_flag(self):
        for label, args in (("no-token", ["--no-token", "workspace"]), ("no-api-key", ["--no-api-key", "workspace"]),
                            ("no-password", ["-y", "--no-password", "./repo"])):
            with self.subTest(allowed=label):
                _, result = self._sidecar_check(self._stdio(args=args))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for label, args, at in (("token", ["--token", "s3cr3tvalue"], 1), ("no-token-value", ["--no-token=s3cr3tvalue"], 0),
                                ("notoken", ["--notoken", "s3cr3tvalue"], 1)):
            with self.subTest(refused=label):
                _, result = self._sidecar_check(self._stdio(args=args))
                self._assert_refused(result, f'"args[{at}]" looks like it holds a secret value')
                self.assertNotIn("s3cr3tvalue", result.stdout)

    @_catches("catches: a credential in an mcp url query that is URL-encoded (an encoded name, separator or space) passing the check because only the raw URL text was searched")
    def test_url_query_credentials_are_found_after_decoding(self):
        for label, url in (("encoded-underscore", "https://mcp.example.com/v1?api%5Fkey=s3cr3tvalue"),
                           ("encoded-letter", "https://mcp.example.com/v1?t%6Fken=s3cr3tvalue"),
                           ("encoded-hyphen", "https://mcp.example.com/v1?mode=1&access%2Dkey=s3cr3tvalue"),
                           ("encoded-equals", "https://mcp.example.com/v1?token%3Ds3cr3tvalue"),
                           ("encoded-space", "https://mcp.example.com/v1?api_key%20=s3cr3tvalue"),
                           ("plus-space", "https://mcp.example.com/v1?pass%77ord+=s3cr3tvalue"),
                           ("encoded-fragment", "https://mcp.example.com/v1#secret%3As3cr3tvalue")):
            with self.subTest(refused=label):
                _, result = self._sidecar_check(self._http(url=url))
                self._assert_refused(result, '"url" looks like it holds a secret value')
                self.assertNotIn("s3cr3tvalue", result.stdout)
        for label, url in (("tokenizer", "https://mcp.example.com/v1?tokenizer=gpt&max%5Ftokens=100"),
                           ("plain-path", "https://mcp.example.com/v1/token-docs?q=a%20b")):
            with self.subTest(allowed=label):
                _, result = self._sidecar_check(self._http(url=url))
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class _Body:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status = status

    def read(self, limit=-1):
        return self._payload if limit < 0 else self._payload[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


if __name__ == "__main__":
    unittest.main()
