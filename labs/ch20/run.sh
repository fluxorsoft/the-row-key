#!/usr/bin/env bash
# Chapter 20, monitoring: the metrics that matter read from Cloud Monitoring with Python, the client's own metrics,
# request stats, the replicated instance of chapter 19 (its metrics outlive it), the hot tablets tool on a table
# of about 1.5 GB (made for it, free on the trial instance), and an alert policy created, shown and deleted.
# Run from the repo root (after the chapter 19 lab, for step 3): bash labs/ch20/run.sh 2>&1 | tee labs/ch20/run.out.txt
# The table ch20_bulk is KEPT afterwards so Key Visualizer can be looked at later; delete it with
#   PYTHONPATH=. python labs/ch20/monitoring.py drop-bulk
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch20/monitoring.py "$@"; }

say "1. the instance's health, the last 6 hours (rowkey-lab): CPU, storage, latency, errors, sizes, query stats"
lab metrics

say "2. request stats: what one read made the server do (rows and cells seen against returned)"
lab request-stats

say "3. replication metrics of the chapter 19 instance, read after it was deleted"
HOURS=${REPL_HOURS:-24} lab replicated

say "4. client-side metrics: latency as the application saw it, retries, connection errors"
lab client

say "5. a table big enough to split: about 1.5 GB of 1 KB rows (the hot tablets tool and Key Visualizer need 1 GB or more)"
lab bulk

say "6. a hotspot made on purpose, then the hot tablets tool"
lab hot
gcloud bigtable hot-tablets list "$BT_INSTANCE-c1" --instance "$BT_INSTANCE" --project "$BT_PROJECT" \
  --format="table(tableName.basename(),startKey,endKey,nodeCpuUsagePercent)" 2>&1 | head -8

say "7. Key Visualizer"
echo "Key Visualizer has no API: it is a page in the console (Bigtable > Key Visualizer). It draws a scan only for"
echo "a table that has crossed its thresholds; see docs/lab-notes.md (chapter 20) for what it showed and when."

say "8. an alert worth having: cluster CPU over 70% for five minutes (created, shown, deleted)"
lab alert
