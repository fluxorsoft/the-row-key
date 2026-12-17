#!/usr/bin/env bash
# Chapter 21, performance: a repeatable load test on a PAID instance in London, at 1 node and after scaling to 3,
# with the cold start after scaling. The load comes from a small Spot VM in the same zone (labs/ch21/loadgen.sh):
# this laptop could not do it (docs/lab-notes.md, chapter 21). The instance is encrypted with a customer-managed key
# (chapter 23: those steps write labs/ch23/cmek.out.txt). Everything paid is deleted at the end, also on failure.
# Run from the repo root: bash labs/ch21/run.sh 2>&1 | tee labs/ch21/run.out.txt
# Cost: about 3 node-hours (USD 2.40) if it stays inside one clock hour, a few pence of VM, a key version.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO" BT_INSTANCE=rowkey-perf
. labs/ch21/loadgen.sh
hide_project
CMEK=labs/ch23/cmek.out.txt
teardown() {
  echo; echo "== teardown (runs also if a step failed)"
  py labs/ch21/session.py drop || true
  date -u +"instance deleted %Y-%m-%d %H:%M UTC"
  loadgen_down
  BT_INSTANCE_PAID=rowkey-perf bash labs/ch23/cmek.sh destroy >> "$CMEK" 2>&1 || true
  echo "left in the project: instances [$(gcloud bigtable instances list --project "$BT_PROJECT" --format="value(name.basename())" | tr '\n' ' ')]," \
    "VMs named rowkey-loadgen [$(gcloud compute instances list --project "$BT_PROJECT" --filter="name=rowkey-loadgen" --format="value(name)" 2>/dev/null)]"
}
trap 'teardown; exec >&- 2>&-; wait' EXIT

say "0. (chapter 23) the customer-managed key, before the instance"
BT_INSTANCE_PAID=rowkey-perf bash labs/ch23/cmek.sh key > "$CMEK" 2>&1 && echo "done: see $CMEK" || { echo "FAILED: see $CMEK"; exit 1; }

say "1. the instance (one node in London), a table split in 16, and the load generator next to it"
date -u +"started %Y-%m-%d %H:%M UTC"
py labs/ch21/session.py create
py labs/ch21/loadtest.py prepare
loadgen_up
granted=$(date +%s)
for _ in $(seq 30); do   # the VM's new grant takes up to two minutes to come into force
  out="$(remote probe)"; case "$out" in "probe ok"*) break ;; esac; sleep 10
done
echo "the VM could read the table $(( $(date +%s) - granted )) s after it was ready (last answer: $out)"

say "2. one node: writes (batches of 100 rows), then reads (100 random keys a request), then a mix"
remote run --mode write --seconds 180 --procs 4 --threads 16 --label "1 node"
remote run --mode read --seconds 120 --procs 4 --threads 16 --label "1 node"
remote run --mode mix --seconds 90 --procs 4 --threads 32 --label "1 node"
say "3. one node: scans (a sixteenth of the table each, filtered on the server to nothing): work for the nodes, not the client"
remote run --mode scan --seconds 120 --procs 4 --threads 16 --label "1 node"

say "4. scale to 3 nodes, then scan at once and for 8 minutes: the cold start"
date -u +"scaling at %H:%M:%S UTC"
py labs/ch21/loadtest.py scale --nodes 3
remote run --mode scan --seconds 480 --procs 4 --threads 16 --interval 30 --label "3 nodes, from the moment the scaling finished"

say "5. three nodes, warm: the same tests again"
remote run --mode scan --seconds 120 --procs 4 --threads 16 --label "3 nodes"
remote run --mode read --seconds 120 --procs 4 --threads 16 --label "3 nodes"
remote run --mode write --seconds 120 --procs 4 --threads 16 --label "3 nodes"

say "6. (chapter 23) the instance's encryption; the key disabled for five minutes"
{ BT_INSTANCE_PAID=rowkey-perf bash labs/ch23/cmek.sh show; BT_INSTANCE_PAID=rowkey-perf bash labs/ch23/cmek.sh disable; } >> "$CMEK" 2>&1 \
  && echo "done: see $CMEK" || echo "FAILED: see $CMEK"

say "7. the cluster's CPU and node count, minute by minute (Cloud Monitoring)"
py labs/ch21/loadtest.py cpu --minutes 70
