"""Unit tests for the read-only legacy listing tag classifier."""

import builtins
import itertools
import os
import socket
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import category as mod


EXPECTED_CATEGORIES = frozenset({
    "driver",
    "harness",
    "agent-cloud",
    "compute",
    "ci",
    "model-provider",
    "skill",
    "loop",
    "plugin",
    "tool",
    "factory",
})


class TestCategoryForTags(unittest.TestCase):
    def test_explicit_category_tags(self):
        self.assertEqual(mod.CATEGORIES, EXPECTED_CATEGORIES)
        for cat in sorted(EXPECTED_CATEGORIES):
            with self.subTest(category=cat):
                self.assertEqual(mod.category_for_tags([cat]), cat)
                self.assertEqual(
                    mod.category_for_tags(["public-source", cat, "cloud", "local"]),
                    cat,
                )

    def test_witnessed_legacy_aliases_and_unrelated_tags(self):
        cases = [
            (["mcp-server"], "tool"),
            (["public-source", "mcp-server", "cloud", "docs"], "tool"),
            (["mcp-server", "scraping", "automation"], "tool"),
            (["skill-pack"], "skill"),
            (["skill-pack", "design", "community"], "skill"),
            (["wizskills"], "skill"),
            (["wizskills", "planning"], "skill"),
            (["wizloops"], "loop"),
            (["wizplugins"], "plugin"),
            (["plugin", "cloudroom", "sidebar", "wizplugins"], "plugin"),
            (["driver", "sandbox", "cloud"], "driver"),
            (["driver", "local", "vps"], "driver"),
            (["harness", "cli"], "harness"),
        ]
        for tags, expected in cases:
            with self.subTest(tags=tags):
                self.assertEqual(mod.category_for_tags(tags), expected)

    def test_order_and_duplicate_independence(self):
        base = ["docs", "skill-pack", "skill", "wizskills"]
        for perm in itertools.permutations(base):
            self.assertEqual(mod.category_for_tags(perm), "skill")
            self.assertEqual(mod.category_for_tags(t for t in perm), "skill")

        self.assertEqual(
            mod.category_for_tags(["mcp-server", "mcp-server", "tool", "search"]),
            "tool",
        )
        self.assertEqual(
            mod.category_for_tags(["wizloops", "loop", "wizloops"]),
            "loop",
        )
        self.assertEqual(
            mod.category_for_tags(["wizplugins", "plugin", "wizplugins"]),
            "plugin",
        )

    def test_unknown_input_raises_distinct_diagnostic_without_guessing(self):
        unknown_cases = [
            [],
            ["coding", "local"],
            ["model", "coding", "local"],
            ["public-source", "cloud", "docs"],
            ["sandbox", "vps", "cli"],
            ["Driver"],
            [" driver "],
            ["mcp_server"],
            ["mcp"],
            [""],
        ]
        for tags in unknown_cases:
            with self.subTest(tags=tags):
                with self.assertRaises(mod.UnknownCategoryError) as ctx:
                    mod.category_for_tags(tags)
                err = ctx.exception
                self.assertIsInstance(err, mod.CategoryError)
                self.assertIsInstance(err, ValueError)
                self.assertNotIsInstance(err, mod.AmbiguousCategoryError)
                self.assertEqual(err.kind, "unknown")
                self.assertEqual(err.candidates, ())
                self.assertEqual(err.matched_tags, ())
                self.assertIn("unknown", str(err).lower())

    def test_conflicting_tags_raise_ambiguous_diagnostic_with_candidates(self):
        cases = [
            (["driver", "harness"], ("driver", "harness"), ("driver", "harness")),
            (["harness", "driver", "driver"], ("driver", "harness"), ("driver", "harness")),
            (["skill", "mcp-server"], ("skill", "tool"), ("mcp-server", "skill")),
            (["wizskills", "wizloops"], ("loop", "skill"), ("wizloops", "wizskills")),
            (["mcp-server", "wizplugins"], ("plugin", "tool"), ("mcp-server", "wizplugins")),
            (
                ["loop", "driver", "mcp-server", "loop", "docs"],
                ("driver", "loop", "tool"),
                ("driver", "loop", "mcp-server"),
            ),
        ]
        for tags, expected_candidates, expected_matched in cases:
            with self.subTest(tags=tags):
                with self.assertRaises(mod.AmbiguousCategoryError) as ctx:
                    mod.category_for_tags(tags)
                err = ctx.exception
                self.assertIsInstance(err, mod.CategoryError)
                self.assertIsInstance(err, ValueError)
                self.assertNotIsInstance(err, mod.UnknownCategoryError)
                self.assertEqual(err.kind, "ambiguous")
                self.assertEqual(err.candidates, expected_candidates)
                self.assertEqual(err.matched_tags, expected_matched)
                text = str(err)
                self.assertIn("ambiguous", text.lower())
                for candidate in expected_candidates:
                    self.assertIn(candidate, text)

    def test_invalid_input_types_fail_closed(self):
        bad_inputs = [
            "driver",
            "mcp-server",
            b"driver",
            bytearray(b"driver"),
            {"driver": True},
            None,
            42,
            ["driver", None],
            ["mcp-server", 1],
        ]
        for bad in bad_inputs:
            with self.subTest(bad=bad):
                with self.assertRaises(TypeError):
                    mod.category_for_tags(bad)

    def test_read_only_offline_and_immutable_tables(self):
        self.assertIsInstance(mod.CATEGORIES, frozenset)
        self.assertTrue(mod.TAG_ALIASES)
        self.assertTrue(set(mod.TAG_ALIASES).isdisjoint(mod.CATEGORIES))
        self.assertTrue(set(mod.TAG_ALIASES.values()).issubset(mod.CATEGORIES))
        with self.assertRaises(TypeError):
            mod.TAG_ALIASES["synthetic"] = "tool"

        def forbid(*_args, **_kwargs):
            raise AssertionError("classifier must not touch files or network")

        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.getcwd()
            try:
                os.chdir(tmp)
                with (
                    mock.patch.object(builtins, "open", side_effect=forbid),
                    mock.patch.object(Path, "open", side_effect=forbid),
                    mock.patch.object(Path, "read_text", side_effect=forbid),
                    mock.patch.object(Path, "write_text", side_effect=forbid),
                    mock.patch.object(Path, "write_bytes", side_effect=forbid),
                    mock.patch.object(socket, "create_connection", side_effect=forbid),
                    mock.patch.object(urllib.request, "urlopen", side_effect=forbid),
                ):
                    self.assertEqual(mod.category_for_tags(["mcp-server"]), "tool")
                    with self.assertRaises(mod.UnknownCategoryError):
                        mod.category_for_tags(["unrelated"])
                    with self.assertRaises(mod.AmbiguousCategoryError):
                        mod.category_for_tags(["driver", "skill"])
                self.assertEqual(os.listdir(tmp), [])
            finally:
                os.chdir(cwd)


if __name__ == "__main__":
    unittest.main()
