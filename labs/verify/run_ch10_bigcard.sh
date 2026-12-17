#!/usr/bin/env bash
# Verification for chapter 10, section 10.4: the card's oldest five payments on a card with 10,000 payments,
# SQL ORDER BY _key DESC LIMIT 5 against reading the whole card. Scratch table vfy_bigcard, deleted at the end.
#   bash labs/verify/run_ch10_bigcard.sh 2>&1 | tee labs/verify/run_ch10_bigcard.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
trap 'py labs/verify/big_card.py drop; exec >&- 2>&-; wait' EXIT
say "1. one test card (0010) with 10,000 payments, seven cells each, in a scratch table"
py labs/verify/big_card.py load
say "2. the oldest five: 5 runs of each route, taken in turn (3 warm-up calls each first); laptop to London"
py labs/verify/big_card.py time
say "3. the same again, a few minutes later"
sleep 120
py labs/verify/big_card.py time
say "4. delete the scratch table"
