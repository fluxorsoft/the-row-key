#!/usr/bin/env bash
# Chapter 5, row key design: sorted order, where the writes land with two keys, the patterns, and "latest N".
# Run from the repo root: bash labs/ch05/run.sh 2>&1 | tee labs/ch05/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch05/row_keys.py "$@"; }
CLUSTER="$BT_INSTANCE-c1"

say "1. two tables for the same payments: one keyed time first, one keyed card first"
lab create

say "2. rows come back sorted by the bytes of the key, whatever order they were written in"
lab sorted

say "3. one payment, seven ways to write its key"
lab patterns

say "4. where do today's writes land? (worked out from the keys: 10 equal ranges of the stored rows)"
lab landing

say "5. the same 53,924 payments written to both tables in time order, as fast as one client can"
lab burst

say "6. what Bigtable says about the two tables: tablet boundaries (sample_row_keys)"
lab tablets

say "7. the hot tablets tool, straight after the burst (a free one-node instance)"
gcloud bigtable hot-tablets list "$CLUSTER" --instance "$BT_INSTANCE" --project "$BT_PROJECT"

say "8. the latest 5 payments of card 1042, with each key"
lab latest

say "9. the hot tablets tool again, two minutes later (it reports with a delay)"
sleep 120
gcloud bigtable hot-tablets list "$CLUSTER" --instance "$BT_INSTANCE" --project "$BT_PROJECT"

say "10. delete the two tables"
lab drop
