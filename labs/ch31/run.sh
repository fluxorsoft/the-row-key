#!/usr/bin/env bash
# Chapter 31, Fernhollow end to end: one payment for a test card (0031) followed through everything the book
# built; the risk alert from a change stream, live, with Google's Dataflow template; how a counter increment shows
# in the stream; then three bad-day drills that are safe on the free instance.
# PAID: two Dataflow jobs one after the other (one e2-standard-2 worker each, about 25 minutes in all), a bucket,
# a topic: well under USD 1.
# Run from the repo root (after chapters 6, 12 and 13): bash labs/ch31/run.sh 2>&1 | tee labs/ch31/run.out.txt
# Everything it creates is removed at the end, also when a step fails (labs/ch31/teardown.sh does the same by hand).
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
. labs/ch31/alert_infra.sh
hide_project
lab() { py labs/ch31/end_to_end.py "$@"; }
FRAUD="rowkey-fraud@$BT_PROJECT.iam.gserviceaccount.com"
CLUSTER="$(g bigtable clusters list --instances "$BT_INSTANCE" --format='value(name.basename())')"
BACKUP=ch31-card-profile
on_exit() {
  set +e
  echo; echo "== teardown (runs on every exit)"
  alert_down
  for t in ch31_drill ch31_restored; do
    g bigtable instances tables update "$t" --instance "$BT_INSTANCE" --no-deletion-protection > /dev/null 2>&1
    bt deletetable "$t" > /dev/null 2>&1 && echo "deleted table $t"
  done
  g bigtable backups delete "$BACKUP" --instance "$BT_INSTANCE" --cluster "$CLUSTER" > /dev/null 2>&1 && echo "deleted backup $BACKUP"
  lab cleanup
  echo "-- what is left (the proof)"
  alert_listing
  echo "backups on the instance:     $(g bigtable backups list --instance "$BT_INSTANCE" --format='value(name.basename())' | tr '\n' ' ' | grep . || echo none)"
  echo "tables:                      $(bt ls | tr '\n' ' ')"
  echo "finished at $(date -u +%H:%M:%S) UTC"
}
trap 'on_exit; exec >&- 2>&-; wait' EXIT
echo "started at $(date -u +%H:%M:%S) UTC"

say "1. one payment, followed: the write, the counter, the fraud check, the merchant totals"
lab follow

say "2. the two teams: the fraud team through its authorized view, and SQL on the logical view"
FRAUD_TOKEN="$(gcloud auth print-access-token --impersonate-service-account="$FRAUD" 2>/dev/null)" lab teams

say "3. the risk alert, set up: a network, a bucket, a topic, an identity, an app profile, the change stream (PAID from here)"
alert_up

say "4. the Dataflow job from Google's template Bigtable_Change_Streams_to_PubSub (the profile family ignored)"
alert_launch rowkey-ch31-alert profile

say "5. wait for the pipeline to read the stream: write a score every 20 s until the first alert arrives"
lab wait-stream

say "6. the risk score jumps: how long until the alert?"
lab alert

say "7. the open question: how does a counter increment (AddToCell on the aggregate family vel) show in the stream?"
lab counter
echo "... two minutes for the dead-letter folder and the retries"
sleep 120
lab dlq
lab late 30
echo "the job's log:"
alert_job_log "$CH31_JOB_ID"
echo "the first job ran for $(( $(date -u +%s) - CH31_LAUNCHED )) s from launch to this point"

say "7b. would ignoring the family vel help? A second job with profile AND vel ignored"
alert_cancel
alert_launch rowkey-ch31-alert2 profile,vel
lab wait-stream
lab counter-ignored
lab late 30
echo "the second job's log:"
alert_job_log "$CH31_JOB_ID"
echo "the second job ran for $(( $(date -u +%s) - CH31_LAUNCHED )) s from launch to this point"

say "8. tear the alert down now (the paid part ends here)"
alert_down
echo "paid resources gone at $(date -u +%H:%M:%S) UTC"

say "9. bad day, drill 1: a schema change gone wrong, caught by deletion protection"
lab protect

say "10. bad day, drill 2: the table is deleted anyway, and brought back with undelete"
g bigtable instances tables update ch31_drill --instance "$BT_INSTANCE" --no-deletion-protection > /dev/null 2>&1
echo "deletion protection turned off (as a hurried operator would); the table deleted:"
g bigtable instances tables delete ch31_drill --instance "$BT_INSTANCE" 2>&1 | tail -1
echo "tables now: $(bt ls | tr '\n' ' ')"
t0=$SECONDS
g bigtable instances tables undelete ch31_drill --instance "$BT_INSTANCE" > /dev/null 2>&1
echo "undelete took $((SECONDS - t0)) s; tables now: $(bt ls | tr '\n' ' ')"
lab checksum ch31_drill
echo "deletion protection of the table that came back: $(g bigtable instances tables describe ch31_drill --instance "$BT_INSTANCE" --format='value(deletionProtection)')"
g bigtable instances tables update ch31_drill --instance "$BT_INSTANCE" --no-deletion-protection > /dev/null 2>&1
bt deletetable ch31_drill && echo "ch31_drill deleted again (it can be undeleted for about seven days)"

say "11. bad day, drill 3: restore card_profile from a backup into a new table, and compare"
t0=$SECONDS
g bigtable backups create "$BACKUP" --instance "$BT_INSTANCE" --cluster "$CLUSTER" --table card_profile --retention-period 7h 2>&1 | tail -1
echo "backup created in $((SECONDS - t0)) s"
g bigtable backups describe "$BACKUP" --instance "$BT_INSTANCE" --cluster "$CLUSTER" --format='value(name.basename(),sizeBytes,state,backupType)'
t0=$SECONDS
g bigtable instances tables restore --source "projects/$BT_PROJECT/instances/$BT_INSTANCE/clusters/$CLUSTER/backups/$BACKUP" \
  --destination ch31_restored --destination-instance "$BT_INSTANCE" 2>&1 | tail -1
echo "restored into ch31_restored in $((SECONDS - t0)) s"
lab checksum card_profile
lab checksum ch31_restored
echo "column families of card_profile, then of the restored table straight away and two minutes later:"
bt ls card_profile | tail -n +3
bt ls ch31_restored | tail -n +3
sleep 120
bt ls ch31_restored | tail -n +3
bt deletetable ch31_restored && echo "ch31_restored deleted"
g bigtable backups delete "$BACKUP" --instance "$BT_INSTANCE" --cluster "$CLUSTER" > /dev/null 2>&1 && echo "backup $BACKUP deleted"

say "12. clean up the test card (and everything else, in the teardown below)"
