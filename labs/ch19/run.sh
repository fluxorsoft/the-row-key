#!/usr/bin/env bash
# Chapter 19, replication and app profiles: a PAID instance with clusters in London and Belgium (one node each),
# a copy of 20 cards of the card store, replication lag, a conflict, transactions, batch isolation, Data Boost,
# then fail over by deleting the London cluster under a running client. Everything is deleted at the end.
# The same session runs the chapter 22 steps that need a second region (labs/ch22/across.sh, its own output).
# Run from the repo root: bash labs/ch19/run.sh 2>&1 | tee labs/ch19/run.out.txt
# Cost: two nodes for up to two hours, about USD 1.60 to 3.20, plus pennies of replication traffic and backups.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO" BT_INSTANCE=rowkey-repl
hide_project
lab() { py labs/ch19/replication.py "$@"; }
teardown() {
  echo; echo "== teardown (runs also if a step failed)"
  py labs/ch19/replication.py drop || true
  date -u +"instance deleted %Y-%m-%d %H:%M UTC"
  echo "instances left in the project:"; gcloud bigtable instances list --project "$BT_PROJECT" --format="value(name.basename())"
}
trap 'teardown; exec >&- 2>&-; wait' EXIT

say "1. an instance with two clusters, London and Belgium; the tables; four app profiles"
date -u +"started %Y-%m-%d %H:%M UTC"
lab create

say "2. load 20 cards through London; a consistency token says when Belgium has it all"
lab load || echo "(this step failed: see the error above)"

say "3. eventual consistency: write in one region, read in the other at once (single-cluster profiles)"
lab lag || echo "(this step failed: see the error above)"

say "4. the same cell written in both regions: which value wins?"
lab conflict || echo "(this step failed: see the error above)"

say "5. single-row transactions: allowed on a single-cluster profile, refused on multi-cluster (errors expected)"
lab transactions || echo "(this step failed: see the error above)"

say "6. keep batch traffic away from serving: a scan on the same cluster, then on the other cluster"
lab isolation || echo "(this step failed: see the error above)"

say "7. Data Boost: reads that do not use the nodes"
lab boost || echo "(this step failed: see the error above)"

say "8. (chapter 22) backups copied to another region and instance; a deletion replicated; the drill"
bash labs/ch22/across.sh > labs/ch22/across.out.txt 2>&1 && echo "done: see labs/ch22/across.out.txt" || echo "FAILED: see labs/ch22/across.out.txt"

say "9. fail over: delete the London cluster while a client on profile 'any' writes and reads"
py labs/ch19/failover.py || echo "(this step failed: see the error above)"
