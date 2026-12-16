"""Stage official public Binance files outside the checkout before offline evaluation."""

import argparse
from datetime import date, datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from zipfile import ZipFile


def requests_for(year, through):
    for month in range(1, through + 1):
        for kind, path, topic in (
            ("spot", "spot", "klines/BTCUSDT/1d/BTCUSDT-1d"),
            ("futures", "futures/um", "klines/BTCUSDT/1d/BTCUSDT-1d"),
            ("funding", "futures/um", "fundingRate/BTCUSDT/BTCUSDT-fundingRate"),
        ):
            remote = f"{path}/monthly/{topic}-{year}-{month:02}.zip"
            yield f"{kind}-{month:02}.zip", f"https://data.binance.vision/data/{remote}"


def download(url):
    return subprocess.check_output([
        "curl", "--fail", "--silent", "--show-error", "--retry", "3",
        "--max-time", "30", "--max-filesize", "1048576", url,
    ])


def checked(url):
    expected = download(url + ".CHECKSUM").decode("ascii").split()
    payload = download(url)
    if not expected or expected[0].lower() != sha256(payload).hexdigest():
        raise ValueError("Archive checksum mismatch")
    with ZipFile(BytesIO(payload)) as archive:
        member, = archive.infolist()
        if member.filename != url.rsplit("/", 1)[1][:-4] + ".csv" or member.file_size > 1048576:
            raise ValueError("Unexpected archive content")
    return payload


def stage(root, today):
    periods = [(2024, 12)]
    if today >= date(2027, 2, 1):
        periods.append((2027, 1))
    for year, through in periods:
        destination = root / str(year)
        destination.mkdir()
        for name, url in requests_for(year, through):
            (destination / name).write_bytes(checked(url))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    stage(parser.parse_args().root, datetime.now(timezone.utc).date())
