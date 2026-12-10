#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
node test_v10s.mjs
python3 -I test_pull_shadow.py
python3 -I test_paper_ledger.py
python3 -I test_check_health.py
python3 -I scripts/test_scan_wallets.py
python3 -I scripts/scan_wallets.py
bash scripts/gitleaks.sh
printf 'verify ok\n'
