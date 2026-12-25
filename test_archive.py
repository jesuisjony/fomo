import fcntl
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from strategies import archive


STAMP = "2026-01-01T00:00:00Z"


def pool(chain, dex, token):
    return dict(attributes=dict(
        address="Pool" + chain, name=token + " / quote", pool_created_at=STAMP,
        reserve_in_usd="8", volume_usd=dict(h24="3"), base_token_price_usd="1"),
        relationships=dict(dex=dict(data=dict(id=dex)),
                           base_token=dict(data=dict(id=chain + "_mintpump"))))


def page(chain, dex, token, coin=None):
    item = pool(chain, dex, token)
    mint = "mintpump"
    return dict(data=[item], included=[dict(
        id=chain + "_" + mint, type="token",
        attributes=dict(address=mint, symbol=token, coingecko_coin_id=coin))])


def feed(url):
    if url.endswith("/trades"):
        return dict(data=[dict(attributes=dict(tx_from_address=sender, kind="buy",
                                               block_timestamp=STAMP))
                          for sender in ("Example", "example")])
    if ("/base/" in url or "network=base" in url):
        return page("base", "aerodrome-base", "BRETT", "based-brett")
    return page("solana", "raydium", "NEW")


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    @patch("time.time", return_value=1800000000)
    @patch("strategies.archive.get", side_effect=feed)
    def test_snapshots(self, get, clock):
        archive.archive(self.root, 2)
        get.reset_mock()
        archive.archive(self.root, 2)
        get.assert_not_called()
        slot = self.root / "1800000000"
        payload = (slot / "pools.jsonl").read_bytes()
        self.assertEqual((slot / "SHA256SUMS").read_text(),
                         hashlib.sha256(payload).hexdigest() + "  pools.jsonl\n")
        self.assertNotIn(b"Example", payload)
        rows = {row["chain"]: row for row in map(json.loads, payload.splitlines())}
        self.assertEqual(len(payload.splitlines()), 2)
        for chain, same in [("base", True), ("solana", False)]:
            row = rows[chain]
            self.assertEqual(row["liquidity"], 4)
            self.assertEqual(row["created_at"], 1767225600)
            first, second = row["trades"]
            self.assertEqual(first["participant"] == second["participant"], same)
        clock.return_value += 900
        archive.archive(self.root, 2)
        self.assertTrue((self.root / "1800000900" / "pools.jsonl").exists())
        self.assertEqual((slot / "pools.jsonl").read_bytes(), payload)

    def test_invalid_batch_can_retry(self):
        bad = page("base", "aerodrome-base", "BRETT", "based-brett")
        bad["data"][0]["attributes"]["volume_usd"]["h24"] = "NaN"
        with patch.object(archive, "get", side_effect=lambda url:
                          bad if ("/base/" in url or "network=base" in url) else feed(url)):
            with self.assertRaises(ValueError):
                archive.archive(self.root, 2)
        self.assertFalse(list(self.root.glob("[0-9]*")))
        with patch.object(archive, "get", side_effect=feed):
            archive.archive(self.root, 2)
        self.assertEqual(len(list(self.root.glob("[0-9]*"))), 1)

    @patch.dict(os.environ, FOMO_MEME_TOKENS="")
    def test_unlisted_base_launch_requires_approval(self):
        def source(url):
            if ("/base/" in url or "network=base" in url) and not url.endswith("/trades"):
                return page("base", "uniswap-v4-base", "BRETT")
            return feed(url)

        self.assertEqual([r["chain"] for r in archive.collect(2, source)], ["solana"])
        os.environ["FOMO_MEME_TOKENS"] = "base:mintpump"
        self.assertEqual([r["chain"] for r in archive.collect(2, source)], ["solana", "base"])

    def test_liquid_search_without_discovery_results(self):
        def source(url):
            if "/search/" in url or url.endswith("/trades"):
                return feed(url)
            return dict(data=[], included=[])

        rows = list(archive.collect(2, source))
        self.assertEqual([row["token"] for row in rows], ["NEW", "BRETT"])

    def test_checkout_rejected(self):
        with self.assertRaises(ValueError):
            archive.archive(Path.cwd(), 2)

    def test_busy_runner(self):
        with (self.root / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = subprocess.run(["scripts/collect_memecoin_archive.sh", "--directory", self.root],
                                    env=dict(os.environ, FOMO_ARCHIVE_UNIT="2"),
                                    capture_output=True, text=True, check=True)
            self.assertIn("busy", result.stdout)

    @patch("strategies.archive.time.sleep")
    @patch("strategies.archive.urlopen")
    def test_paced_retries(self, request, sleep):
        limited = HTTPError("fixture", 429, "", {}, None)
        request.side_effect = [limited, limited, BytesIO(b"{}")]
        self.assertEqual(archive.get("fixture"), {})
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, 2, 2, 4, 2])
