#!/usr/bin/env bash
# Verification for chapter 20: table stats for payments, and the hot tablets tool again now that ch20_bulk has held
# more than 1 GB (table/bytes_used) for over an hour. Reads only, plus five minutes of scans on ch20_bulk.
# ch20_bulk is KEPT (Key Visualizer is still to be looked at in the console).
#   bash labs/verify/run_ch20_checks.sh 2>&1 | tee labs/verify/run_ch20_checks.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
g() { gcloud --project "$BT_PROJECT" "$@"; }
say "1. table stats (gcloud $(gcloud version 2>/dev/null | head -1 | awk '{print $NF}')), $(date -u +%Y-%m-%d\ %H:%M) UTC"
for t in payments card_profile ch20_bulk; do
  echo "--- $t"
  g bigtable instances tables describe "$t" --instance "$BT_INSTANCE" --view stats 2>&1
done
say "2. how big ch20_bulk is, by table/bytes_used, every 10 minutes of the last 3 hours"
STEP_MIN=10 HOURS=3 py labs/verify/ch20_size.py
say "3. the hotspot of chapter 20 again (labs/ch20/monitoring.py hot), started $(date -u +%H:%M:%S) UTC"
py labs/ch20/monitoring.py hot
say "4. gcloud hot-tablets list: default window, then the last 3 hours"
g bigtable hot-tablets list "$BT_INSTANCE-c1" --instance "$BT_INSTANCE" \
  --format="table(tableName.basename(),startKey,endKey,nodeCpuUsagePercent,startTime,endTime)" 2>&1 | head -12
g bigtable hot-tablets list "$BT_INSTANCE-c1" --instance "$BT_INSTANCE" \
  --start-time="$(date -u -d '-3 hours' +%Y-%m-%dT%H:%M:%SZ)" --end-time="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --format="table(tableName.basename(),startKey,endKey,nodeCpuUsagePercent,startTime,endTime)" 2>&1 | head -12
echo "finished $(date -u +%H:%M:%S) UTC"
