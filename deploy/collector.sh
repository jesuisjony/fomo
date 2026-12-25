#!/bin/bash
set -uo pipefail
APP=${FOMO_APP_DIR:-/app}
STORE=${FOMO_ARCHIVE_DIR:-/data/archives}
VOLUME=${FOMO_VOLUME_DIR:-/data}
export TZ=UTC PYTHONUNBUFFERED=1
export FOMO_ARCHIVE_UNIT=${FOMO_ARCHIVE_UNIT:-1000}
cd "$APP" || exit 1

log() { echo "$(date -u '+%F %T UTC') [collector] $*"; }

mkdir -p "$STORE" || exit 1

probe() {
  python3 - <<'PY'
from urllib.error import HTTPError
from urllib.request import urlopen
url = "https://api.geckoterminal.com/api/v2/networks/solana/trending_pools"
try:
    with urlopen(url, timeout=20) as response:
        print(f"probe geckoterminal http={response.status}", flush=True)
except HTTPError as error:
    print(f"probe geckoterminal http={error.code}", flush=True)
except OSError as error:
    print(f"probe geckoterminal error={type(error).__name__}", flush=True)
PY
}

summarize() {
  python3 - "$STORE" "$VOLUME" <<'PY'
import json
import sys
from collections import Counter
from pathlib import Path
store, volume = Path(sys.argv[1]), Path(sys.argv[2])
slots = sorted(p for p in store.iterdir() if p.is_dir() and p.name.isdigit())
used = sum(p.stat().st_size for p in volume.rglob("*") if p.is_file()) if volume.is_dir() else 0
if not slots:
    print(f"latest=none pools=0 solana=0 base=0 slots=0 manifests=0 store_bytes={used}")
    raise SystemExit
latest = slots[-1]
pools = latest / "pools.jsonl"
rows = [json.loads(line) for line in pools.read_text().splitlines() if line.strip()] if pools.exists() else []
chains = Counter(row.get("chain") for row in rows)
manifests = sum(1 for p in slots if (p / "SHA256SUMS").is_file())
print(f"latest={latest.name} pools={len(rows)} solana={chains.get('solana', 0)} base={chains.get('base', 0)} "
      f"slots={len(slots)} manifests={manifests} store_bytes={used}")
PY
}

log "starting; archive_dir=$STORE"
probe 2>&1 | while read -r line; do log "$line"; done

cleanup() {
  log "stopping"
  pkill -P $$ 2>/dev/null
  exit 0
}
trap cleanup TERM INT

last_slot=""
while true; do
  slot=$(( $(date -u +%s) / 900 ))
  if [[ "$slot" != "$last_slot" ]]; then
    last_slot=$slot
    log "archive start slot=$(( slot * 900 ))"
    timeout 600 scripts/collect_memecoin_archive.sh --directory "$STORE"
    rc=$?
    log "archive exit=$rc $(summarize)"
  fi
  sleep $(( 60 - 10#$(date -u +%S) + 1 )) &
  wait $!
done
