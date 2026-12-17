#!/usr/bin/env bash
# Verification for chapter 31, section 31.5: changes written while the change-streams job is starting: lost, or
# delivered late? PAID (cap USD 1): one Dataflow job (one e2-standard-2 worker, no public IP) for about 20 minutes,
# with the chapter 31 set-up and teardown (labs/ch31/alert_infra.sh), which runs on every exit.
# Write 0 is made before the launch; write 1 straight after the launch command is sent; write 2 when it returns;
# then one every 20 s until the job is Running, and one after. Then the subscription is pulled for up to 15 minutes.
#   bash labs/verify/run_ch31_warmup.sh 2>&1 | tee labs/verify/run_ch31_warmup.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
. labs/ch31/alert_infra.sh
hide_project
w() { py labs/verify/warmup.py "$@"; }
JOBFILE="$(mktemp)"; JOB=""
on_exit() {
  set +e
  echo; echo "== teardown (runs on every exit), $(date -u +%H:%M:%S) UTC"
  # alert_cancel only matches the chapter's job names (rowkey-ch31-alert*): cancel this job first
  JOB="${JOB:-$(cat "$JOBFILE" 2>/dev/null)}"
  if [ -n "$JOB" ]; then g dataflow jobs cancel "$JOB" --region "$BT_REGION" > /dev/null 2>&1 && echo "cancelled dataflow job $JOB"; sleep 60; fi
  alert_down
  py labs/ch31/end_to_end.py cleanup
  rm -f "$JOBFILE"
  echo "-- what is left (the proof)"
  alert_listing
  echo "tables:                      $(bt ls | tr '\n' ' ')"
  echo "paid resources gone; finished at $(date -u +%H:%M:%S) UTC"
}
trap 'on_exit; exec >&- 2>&-; wait' EXIT
echo "started at $(date -u +%H:%M:%S) UTC"

say "1. the chapter 31 set-up (PAID from here)"
alert_up

say "2. launch the job and keep writing while it starts"
subnet="https://www.googleapis.com/compute/v1/projects/$BT_PROJECT/regions/$BT_REGION/subnetworks/$CH31_SUBNET"
params="bigtableReadInstanceId=$BT_INSTANCE;bigtableReadTableId=card_profile;bigtableChangeStreamAppProfile=$CH31_PROFILE"
params+=";pubSubTopic=$CH31_TOPIC;bigtableChangeStreamIgnoreColumnFamilies=profile;dlqDirectory=gs://$CH31_BUCKET/dlq/;dlqRetryMinutes=1"
w write 0 "before the launch"
LAUNCHED=$(date -u +%s)
echo "  launch command sent at $(date -u +%H:%M:%S) UTC (job rowkey-ch31-warmup, template $CH31_TEMPLATE)"
g dataflow flex-template run rowkey-ch31-warmup --region "$BT_REGION" --template-file-gcs-location "$CH31_TEMPLATE" \
  --service-account-email "$CH31_SA" --subnetwork "$subnet" --disable-public-ips \
  --worker-machine-type e2-standard-2 --num-workers 1 --max-workers 1 \
  --staging-location "gs://$CH31_BUCKET/staging" --temp-location "gs://$CH31_BUCKET/temp" \
  --parameters "^;^$params" --format='value(job.id)' > "$JOBFILE" &
LAUNCH_PID=$!
w write 1 "the launch command is running"
wait "$LAUNCH_PID"
JOB="$(cat "$JOBFILE")"
echo "  the launch command returned at $(date -u +%H:%M:%S) UTC, $(( $(date -u +%s) - LAUNCHED )) s after it was sent"
w write 2 "the launch command has returned"
n=2; state=""
for _ in $(seq 1 60); do
  state="$(g dataflow jobs describe "$JOB" --region "$BT_REGION" --format='value(currentState)')"
  case "$state" in JOB_STATE_RUNNING|JOB_STATE_FAILED|JOB_STATE_CANCELLED) break ;; esac
  sleep 20
  n=$((n + 1)); w write "$n" "job state $state, $(( $(date -u +%s) - LAUNCHED )) s after the launch"
done
echo "  job state $state at $(date -u +%H:%M:%S) UTC, $(( $(date -u +%s) - LAUNCHED )) s after the launch"
[ "$state" = JOB_STATE_RUNNING ] || { alert_job_errors; exit 1; }
n=$((n + 1)); w write "$n" "the job has just reported Running"

say "3. pull the alert topic for up to 15 minutes: which of writes 0 to $n arrive, and when?"
w collect "$n" 900
echo "the job ran for $(( $(date -u +%s) - LAUNCHED )) s from launch to this point"
