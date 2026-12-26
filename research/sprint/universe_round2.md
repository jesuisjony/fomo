# Round 2 minute coverage

The frozen sample covers October 27 through December 25, 2026 UTC. The end is December 26 at midnight UTC, exclusive. Each pool has 86,400 possible minutes.

The download finished at 13:42:45 UTC on December 26. All selected pools returned some data after we resumed two interrupted downloads.

| Chain | Pools | Unavailable | Possible minutes | Source candles | Missing minutes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Solana | 16 | 0 | 1,382,400 | 381,026 | 1,001,374 |
| Base | 16 | 0 | 1,382,400 | 78,135 | 1,304,265 |

Coverage is sparse. One Solana pool returned just nine candles. We retained it. Pool count alone cannot establish that the sample supports the held-out trade gate.

A missing minute has no source candle. [The loader](../../strategies/data.py) counts these before it carries the last close forward with zero volume. It leaves leading gaps empty. GeckoTerminal can omit inactive minutes, so the counts alone cannot distinguish inactivity from provider gaps.

## Selection

On December 26 UTC we searched [GeckoTerminal](https://api.geckoterminal.com/api/v2/search/pools) for named memecoins and matched the base token by CoinGecko ID. For each selected token we took the deepest matching native or wrapped native pair by reported reserves among search results with positive reserves and daily volume and a creation date before October 27. We froze the list before the full download and kept every pool regardless of subsequent coverage.

This retrospective sample can miss pools that disappeared before the search. We lack a complete opening-day roster. Current depth cannot establish historical liquidity. The replay uses prior daily volume as a proxy. Fee estimates use the displayed tier where available and otherwise assume 25 basis points on Solana and 100 on Base. This coverage check scores no strategy.

## Reproduce the snapshot

Keep the private manifest and its pages together in `~/.cache/fomo/round2/`. The manifest contains the UTC window in epoch seconds and an ordered list of pools. Run from the repository root. A missing or corrupt page triggers a fresh request, which can change the dataset digest because the snapshot includes retrieval time.

```python
import hashlib
import json
from pathlib import Path
from strategies.data import fetch_manifest

folder = Path.home() / ".cache/fomo/round2"
manifest_sha256 = (
    "7a7efe5326b52b8cc05d2bfaea0f652a"
    "392410f9f5e5996d0ca4a6f8285d233e"
)
dataset_sha256 = (
    "c37bbfead0c2f1aeab84f6ea9234d544"
    "174cc1cbef2f01536b631b7a557b6c23"
)
path = fetch_manifest(folder / "manifest.json", manifest_sha256, folder)
payload = path.read_bytes()
assert hashlib.sha256(payload).hexdigest() == dataset_sha256
pools = json.loads(payload)["pools"]
for chain in ("solana", "base"):
    cohort = [p for p in pools if p["chain"] == chain]
    print(chain, len(cohort), sum("unavailable" in p for p in cohort),
          sum(p["missing_minutes"] for p in cohort))
```
