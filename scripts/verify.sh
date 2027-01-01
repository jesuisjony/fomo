#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
python3 -I bundle.py --check
python3 -I scripts/check_file_size.py
node test_v10s.mjs
node test_classify_consistency.mjs
python3 -I test_pull_shadow.py
python3 -I test_paper_ledger.py
python3 -m unittest test_paper_replay
python3 -m unittest test_paper_forward
python3 -m unittest test_c1_paper
python3 -m unittest test_reclaim test_broadening
python3 -m unittest test_archive test_backfill_solana test_solana_bars test_solana_history test_data test_engine test_gate test_h1 test_h1_replay test_h2 test_h2_replay test_h3 test_h3_replay test_h4 test_h4_replay test_h5 test_round3 test_sprint_forward
python3 -I test_intent.py
python3 -I test_spot.py
python3 -I test_mcp_outcomes.py
python3 -I test_authorization.py
python3 -I test_check_health.py
python3 -I scripts/test_scan_wallets.py
python3 -I scripts/scan_wallets.py
bash scripts/gitleaks.sh
printf 'verify ok\n'
