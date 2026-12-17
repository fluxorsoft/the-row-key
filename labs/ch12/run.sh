#!/usr/bin/env bash
# Chapter 12, views: an authorized view (the fraud team's part of card_profile), a logical view (a saved query),
# and a continuous materialized view (merchant totals kept up to date).
# Run from the repo root (after the chapter 6 lab): bash labs/ch12/run.sh 2>&1 | tee labs/ch12/run.out.txt
# Add --fresh to delete the three views first and build them again (the recorded output was made that way).
# The views stay at the end: later chapters use them.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch12/views.py "$@"; }
FRAUD="rowkey-fraud@$BT_PROJECT.iam.gserviceaccount.com"

if [ "${1:-}" = "--fresh" ]; then
  say "0. start again: delete the three views"
  lab fresh
fi

say "1. create the three views (as the owner: creating a view needs data permissions on its table)"
lab create

say "2. give the fraud team's service account its access: on the views, never on the table or the project"
gcloud bigtable authorized-views add-iam-policy-binding fraud_view --instance "$BT_INSTANCE" --table card_profile \
  --project "$BT_PROJECT" --member "serviceAccount:$FRAUD" --role roles/bigtable.user > /dev/null
echo "granted roles/bigtable.user on authorized view fraud_view (read and write, inside the view)"
lab grant-logical-view
gcloud bigtable instances add-iam-policy-binding "$BT_INSTANCE" --project "$BT_PROJECT" \
  --member "serviceAccount:$FRAUD" --role "projects/$BT_PROJECT/roles/rowKeySqlCaller" > /dev/null
echo "granted the custom role rowKeySqlCaller on the instance (one permission: bigtable.instances.executeQuery)"
lab who-holds-what

say "3. the authorized view, used as the fraud team (the refusals are expected)"
# a short-lived token for the fraud identity, in the environment only
FRAUD_TOKEN="$(gcloud auth print-access-token --impersonate-service-account="$FRAUD" 2>/dev/null)"
FRAUD_TOKEN="$FRAUD_TOKEN" lab fraud
unset FRAUD_TOKEN

say "4. the logical view: a saved query, read only, SQL only (the refusals are expected)"
lab logical

say "5. the materialized view: wait until it has caught up, then ask it Q6"
lab materialized

say "6. a new payment arrives: how long until the view shows it?"
lab catch-up

say "7. a materialized view as a second way in: the same payments keyed by merchant (created, used, deleted)"
lab index

say "8. what exists now"
lab list
bt ls
