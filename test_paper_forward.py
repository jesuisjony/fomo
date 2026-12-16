import calendar
from datetime import date
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from paper_archives import checked, requests_for, stage
from paper_forward import evaluate, stress


def sample(year, month, market):
    first = (date(year, month, 1) - date(1970, 1, 1)).days
    days = calendar.monthrange(year, month)[1]
    lines = [] if market == "spot" else ["header"]
    for day in range(first, first + days):
        start = day * 86400000
        if market == "funding":
            lines.extend(f"{start + hour * 3600000},8,0" for hour in range(0, 24, 8))
        else:
            if market == "spot" and year >= 2025:
                start *= 1000
            value = days + (1 if day % 2 else -1)
            lines.append(f"{start},{days},,,{value},1,,,,1")
    return "\n".join(lines)


def archive(name, contents):
    output = BytesIO()
    with ZipFile(output, "w") as dest:
        dest.writestr(name, contents)
    return output.getvalue()


class ForwardTest(unittest.TestCase):
    def test_integrity_and_member_identity(self):
        _, url = next(requests_for(2024, 1))
        expected = "BTCUSDT-1d-2024-01.csv"
        good = archive(expected, "mock")
        wrong = archive("other.csv", "mock")
        for body, checksum in ((good, b""), (wrong, sha256(wrong).hexdigest().encode())):
            with patch("paper_archives.download", side_effect=[checksum, body]):
                with self.assertRaises(ValueError):
                    checked(url)
        with patch("paper_archives.download", side_effect=[sha256(good).hexdigest().encode(), good]):
            self.assertEqual(checked(url), good)

    def test_closed_month_only(self):
        for today, count in [(date(2027, 1, 31), 36), (date(2027, 2, 1), 39)]:
            with TemporaryDirectory() as tmp, patch("paper_archives.checked", return_value=b"") as fetch:
                stage(Path(tmp), today)
                self.assertEqual(fetch.call_count, count)
                self.assertEqual((Path(tmp) / "2027").exists(), count == 39)

    def test_offline_replay_requires_consistent_cost_and_complete_archives(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            root = Path(tmp)
            for year, through in [(2024, 12), (2027, 1)]:
                directory = root / str(year)
                directory.mkdir()
                for name, url in requests_for(year, through):
                    market, month = name[:-4].split("-")
                    payload = sample(year, int(month), market)
                    (directory / name).write_bytes(archive(url.split("/")[-1][:-4] + ".csv", payload))
            cutoff = date(2027, 2, 1)
            with self.assertRaises(KeyError):
                evaluate(root, cutoff)
            for invalid in ("nan", "", "0"):
                os.environ["FOMO_PAPER_COSTS"] = invalid
                with self.assertRaises(ValueError):
                    evaluate(root, cutoff)
            os.environ["FOMO_PAPER_COSTS"] = str(stress(root))
            base = evaluate(root, date(2027, 1, 31))
            report = evaluate(root, cutoff)
            self.assertEqual(len(base), 8)
            self.assertEqual(report[:8], base)
            self.assertEqual(len(report), 16)
            for row in report[8:]:
                self.assertEqual(row["window"], "prospective")
                self.assertEqual(row["completed"], 29)
                self.assertNotIn("cost", row)
            for free, paid in zip(report[::2], report[1::2]):
                self.assertLess(paid["pnl"], free["pnl"])
            (root / "2027" / "funding-01.zip").write_bytes(archive("blank.csv", "header"))
            with self.assertRaisesRegex(ValueError, "Incomplete funding"):
                evaluate(root, cutoff)


if __name__ == "__main__":
    unittest.main()
