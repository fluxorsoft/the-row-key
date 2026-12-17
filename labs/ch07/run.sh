#!/usr/bin/env bash
# Chapter 7, under the hood: what Bigtable shows of itself: nodes, tablets, consistency, load.
# Run from the repo root (after the chapter 6 lab): bash labs/ch07/run.sh 2>&1 | tee labs/ch07/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch07/under_the_hood.py "$@"; }

say "1. instance, cluster, nodes: compute on one side, storage on the other"
gcloud bigtable instances describe "$BT_INSTANCE" --project "$BT_PROJECT" --format="yaml(displayName,edition,state,type)"
lab cluster

say "2. tablets: the pieces a table is cut into, as far as the API shows them"
lab tablets

say "3. a table created already split in four: the boundaries show up"
lab splits

say "4. what a table says about itself on its cluster"
lab states

say "5. consistency: read your own write, and a consistency token"
lab consistency

say "6. the node's load and the size on disk, from Cloud Monitoring"
lab load

say "7. the hot tablets tool"
gcloud bigtable hot-tablets list "$BT_INSTANCE-c1" --instance "$BT_INSTANCE" --project "$BT_PROJECT"
