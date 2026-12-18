#!/usr/bin/env bash
# Verification for chapter 22: when does the first automated backup appear after the policy is switched on?
#   bash labs/verify/run_ch22_policy.sh on      2>&1 | tee labs/verify/run_ch22_policy.out.txt
#   bash labs/verify/run_ch22_policy.sh watch   2>&1 | tee -a labs/verify/run_ch22_policy.out.txt   (as often as wanted)
#   bash labs/verify/run_ch22_policy.sh cleanup 2>&1 | tee -a labs/verify/run_ch22_policy.out.txt
# Scratch table vfy_backup_policy (3 rows) on the trial instance (free; backup storage of a few bytes).
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
hide_project
T=vfy_backup_policy
g() { gcloud --project "$BT_PROJECT" "$@"; }
backups() {
  echo "every backup on $BT_INSTANCE (all clusters; an empty list prints nothing):"
  g bigtable backups list --instance "$BT_INSTANCE" \
    --format="table(name.basename(),sourceTable.basename(),backupType,state,startTime,expireTime)" 2>&1
}
events() {
  echo "system event log entries for automated backups of $T (last ${1:-2} hours):"
  g logging read "logName=\"projects/$BT_PROJECT/logs/cloudaudit.googleapis.com%2Fsystem_event\" AND \
protoPayload.methodName:\"AutomatedBackup\" AND protoPayload.resourceName:\"$T\"" --freshness="${1:-2}h" \
    --format="table(timestamp,protoPayload.methodName,protoPayload.resourceName.basename())" 2>&1 || true
}

case "${1:-on}" in
on)
  say "1. a scratch table $T with 3 rows (started $(date -u +%H:%M:%S) UTC)"
  bt createtable "$T" families=f:maxversions=1
  for r in 1 2 3; do bt set "$T" "row$r" f:c="value $r"; done
  bt count "$T"
  say "2. switch on the default automated backup policy with gcloud ($(date -u +%H:%M:%S) UTC)"
  g bigtable instances tables update "$T" --instance "$BT_INSTANCE" --enable-automated-backup 2>&1
  g bigtable instances tables describe "$T" --instance "$BT_INSTANCE" --view full \
    --format="yaml(automatedBackupPolicy)"
  say "3. straight after ($(date -u +%H:%M:%S) UTC)"
  backups
  sleep 120
  say "4. two minutes later ($(date -u +%H:%M:%S) UTC)"
  backups
  events 1
  ;;
watch)
  say "watch at $(date -u +%Y-%m-%d\ %H:%M:%S) UTC"
  backups
  events "${HOURS:-6}"
  ;;
cleanup)
  say "cleanup at $(date -u +%Y-%m-%d\ %H:%M:%S) UTC: policy off, the table and any backups of it deleted"
  g bigtable instances tables update "$T" --instance "$BT_INSTANCE" --disable-automated-backup 2>&1 || true
  # the list prints backup names without their cluster, so look in each cluster in turn
  for c in $(g bigtable clusters list --instances "$BT_INSTANCE" --format="value(name.basename())"); do
    for b in $(g bigtable backups list --instance "$BT_INSTANCE" --cluster "$c" --format="value(name.basename(),sourceTable.basename())" | awk -v t="$T" '$2 == t {print $1}'); do
      g bigtable backups delete "$b" --instance "$BT_INSTANCE" --cluster "$c" --quiet 2>&1
    done
  done
  bt deletetable "$T"
  backups
  ;;
esac
