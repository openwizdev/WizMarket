import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from downloads import total_downloads


class DownloadTotals(unittest.TestCase):
    def test_empty_and_zero_download_snapshots(self):
        # comment-ok: catches: an empty snapshot or zero downloads producing a nonzero total.
        self.assertEqual(total_downloads([]), 0)
        self.assertEqual(total_downloads([{"id": 1, "download_count": 0}]), 0)

    def test_distinct_assets_are_summed_by_id(self):
        # comment-ok: catches: counting releases, names, or equal download counts instead of asset IDs.
        assets = [
            {"id": 1, "download_count": 4, "name": "linux.tar.gz"},
            {"id": 2, "download_count": 9, "name": "macos.tar.gz"},
            {"id": 3, "download_count": 4, "name": "linux.tar.gz"},
        ]
        self.assertEqual(total_downloads(assets), 17)

    def test_repeated_asset_counts_once(self):
        # comment-ok: catches: double-counting an asset repeated anywhere in the snapshot.
        first = {"id": 1, "download_count": 4, "name": "assets.zip"}
        duplicate = {"id": 1, "download_count": 4, "name": "renamed.zip"}
        second = {"id": 2, "download_count": 7}
        self.assertEqual(total_downloads([first, second, duplicate]), 11)

    def test_conflicting_duplicate_counts_are_refused(self):
        # comment-ok: catches: letting either count win when the same ID has conflicting counts.
        zero = {"id": 1, "download_count": 0}
        nonzero = {"id": 1, "download_count": 7}
        for assets in ([zero, nonzero], [nonzero, zero]):
            with self.subTest(assets=assets), self.assertRaisesRegex(ValueError, "conflicting download counts"):
                total_downloads(assets)

    def test_invalid_asset_ids_and_counts_are_refused(self):
        # comment-ok: catches: silently dropping malformed assets or coercing invalid ID or count values.
        cases = [
            ({"download_count": 2}, "asset ID"),
            ({"id": 2}, "download count"),
            (None, "asset must be an object"),
        ]
        cases.extend(({"id": value, "download_count": 2}, "asset ID")
                     for value in (None, False, True, 0, -1, 1.0, "1"))
        cases.extend(({"id": 2, "download_count": value}, "download count")
                     for value in (None, False, True, -1, 1.0, "1"))
        for asset, reason in cases:
            with self.subTest(asset=asset), self.assertRaisesRegex(ValueError, reason):
                total_downloads([{"id": 1, "download_count": 5}, asset])

    def test_non_snapshot_inputs_are_refused(self):
        # comment-ok: catches: mistaking an empty string or mapping for an empty snapshot.
        for assets in ({}, "", b"", None):
            with self.subTest(assets=assets), self.assertRaisesRegex(ValueError, "snapshot"):
                total_downloads(assets)

    def test_replaying_snapshot_is_read_only(self):
        # comment-ok: catches: modifying input, keeping counts between calls, or using files or sockets.
        assets = [{"id": 1, "download_count": 4}, {"id": 2, "download_count": 7}]
        with patch("builtins.open", side_effect=AssertionError("opened a file")), \
                patch("socket.socket", side_effect=AssertionError("opened a socket")):
            self.assertEqual(total_downloads(assets), 11)
            self.assertEqual(total_downloads(assets), 11)
            self.assertEqual(total_downloads(iter(assets)), 11)
        self.assertEqual(assets, [{"id": 1, "download_count": 4}, {"id": 2, "download_count": 7}])


if __name__ == "__main__":
    unittest.main()
