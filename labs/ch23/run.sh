#!/usr/bin/env bash
# Chapter 23, security: where permissions can be set, the app team and the fraud team tried side by side, the TLS
# endpoint, the audit trail of this Part's admin changes. Customer-managed keys ran in the chapter 21 session
# (labs/ch23/cmek.out.txt). Runs on the trial instance; the one grant it adds is removed again at the end.
# Run from the repo root: bash labs/ch23/run.sh 2>&1 | tee labs/ch23/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch23/security.py "$@"; }
APP="rowkey-app@$BT_PROJECT.iam.gserviceaccount.com"
FRAUD="rowkey-fraud@$BT_PROJECT.iam.gserviceaccount.com"
W="${TMPDIR:-/tmp}/rowkey-ch23"; mkdir -p "$W"
mask() { sed -E 's/[A-Za-z0-9._%+-]+@(gmail|googlemail)\.com/(a person)/g'; }
ungrant() {
  gcloud bigtable instances remove-iam-policy-binding "$BT_INSTANCE" --project "$BT_PROJECT" \
    --member "serviceAccount:$APP" --role roles/bigtable.user >/dev/null 2>&1 || true
}
cleanup() {
  ungrant
  py -c "
from google.cloud.bigtable.data import DeleteAllFromRow
from rowkey.clients import data_client; from rowkey import keys; from rowkey.config import INSTANCE
with data_client() as c:
    c.get_table(INSTANCE, 'payments').mutate_row(keys.payment_key('0000', 1), DeleteAllFromRow())
    c.get_table(INSTANCE, 'card_profile').mutate_row(keys.profile_key('0000'), DeleteAllFromRow())" >/dev/null 2>&1 || true
}
trap 'cleanup; exec >&- 2>&-; wait' EXIT

say "1. where permissions are set: the instance, each table, each view (rowkey-lab as the earlier labs left it)"
gcloud bigtable instances get-iam-policy "$BT_INSTANCE" --project "$BT_PROJECT" --format=json > "$W/before.json"
lab where

say "2. the app team: roles/bigtable.user on the instance, for this lab only (removed at the end)"
gcloud bigtable instances add-iam-policy-binding "$BT_INSTANCE" --project "$BT_PROJECT" \
  --member "serviceAccount:$APP" --role roles/bigtable.user --format="value(etag)" >/dev/null 2>&1
echo "granted; waiting 130 s for it to come into force (chapter 12 measured 121 s)"
sleep 130

say "3. the same eight actions as each team (short-lived tokens, never printed)"
APP_TOKEN="$(gcloud auth print-access-token --impersonate-service-account="$APP" 2>/dev/null)" \
FRAUD_TOKEN="$(gcloud auth print-access-token --impersonate-service-account="$FRAUD" 2>/dev/null)" lab matrix

say "4. take the app team's grant away again; the instance policy is back to what it was"
ungrant
gcloud bigtable instances get-iam-policy "$BT_INSTANCE" --project "$BT_PROJECT" --format=json > "$W/after.json"
py -c "
import json, re, sys
book = lambda f: sorted((b['role'].split('/')[-1], m.split('@')[0]) for b in json.load(open(f))['bindings'] for m in b['members'] if re.search('rowkey-(app|fraud|deployer)@', m))
print('the book identities on the instance, before and after:', book(sys.argv[1]) == book(sys.argv[2]), book(sys.argv[2]))" "$W/before.json" "$W/after.json"

say "5. encryption in transit: the endpoint every client talks to"
if [ -n "${ROWKEY_CA_BUNDLE:-}" ]; then
  # this machine re-signs TLS for scanning; a container sees the real chain
  MSYS_NO_PATHCONV=1 docker run --rm -v "$(cygpath -w "$REPO/labs/ch23" 2>/dev/null || echo "$REPO/labs/ch23"):/lab:ro" \
    python:3.11-slim python /lab/security.py tls
else
  lab tls
fi

say "6. the audit trail: Admin Activity log entries for the instances and clusters of Part 5 (always on, free)"
gcloud logging read 'protoPayload.serviceName="bigtableadmin.googleapis.com" AND (protoPayload.methodName:"CreateInstance" OR protoPayload.methodName:"DeleteInstance" OR protoPayload.methodName:"DeleteCluster" OR protoPayload.methodName:"UpdateCluster")' \
  --project "$BT_PROJECT" --freshness=2d --limit=12 \
  --format="table(timestamp.date('%Y-%m-%d %H:%M:%S'),protoPayload.methodName.basename(),protoPayload.resourceName.basename(),protoPayload.authenticationInfo.principalEmail)" | mask

say "7. not run here"
echo "VPC Service Controls (a perimeter around the project's APIs) and Access Transparency (logs of Google staff"
echo "access) are set on an organisation; this project has none, so neither can be shown. Data Access audit logs"
echo "(off by default, paid by volume): labs/verify/run_audit_check.*.out.txt switched them on and off again."
