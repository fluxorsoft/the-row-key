#!/usr/bin/env bash
# Verification for chapter 16: switch on DATA_WRITE audit logs for the service named in $1 (default
# bigtableadmin.googleapis.com), and see which setting records a bulk delete. Then make one bulk
# delete (DropRowRange) on a throwaway table, find the log entry, then switch the setting off again.
set -uo pipefail
SVC="${1:-bigtableadmin.googleapis.com}"
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
hide_project
W="${TMPDIR:-/tmp}/rowkey-audit"; mkdir -p "$W"
policy() { gcloud projects get-iam-policy "$BT_PROJECT" --format=json > "$W/$1.json"; }
setp() { gcloud projects set-iam-policy "$BT_PROJECT" "$W/$1.json" --format="value(etag)" >/dev/null && echo "policy set"; }

say "1. the setting before"
policy before; py labs/verify/audit_config.py remove "$W/before.json" "$W/check.json" | sed 's/^remove/now/'
say "2. switch on DATA_WRITE for $SVC (nothing else in the policy changes)"
py labs/verify/audit_config.py add "$W/before.json" "$W/on.json" "$SVC"; setp on
echo "(waiting 90 s for the setting to take effect)"; sleep 90
say "3. a throwaway table, two rows, one bulk delete by prefix"
bt createtable audit_test "families=f:maxversions=1"
bt set audit_test "a#1" f:x=1; bt set audit_test "b#1" f:x=1
bt deleteallrows audit_test 2>/dev/null || true
START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
PYTHONPATH="$REPO" py -c "
from rowkey.clients import admin_client; from rowkey.config import INSTANCE
admin_client().instance(INSTANCE).table('audit_test').drop_by_prefix(b'a#'); print('DropRowRange sent: prefix a#')"
echo "(waiting 60 s for the log entry)"; sleep 60
say "4. the Data Access log: every Bigtable entry since the delete (service, method, resource, permission)"
gcloud logging read "logName=\"projects/$BT_PROJECT/logs/cloudaudit.googleapis.com%2Fdata_access\" timestamp>=\"$START\"" \
  --project="$BT_PROJECT" --limit=5 --format="value(protoPayload.serviceName,protoPayload.methodName.basename(),protoPayload.resourceName.basename(),protoPayload.authorizationInfo[0].permission)"
say "5. switch the setting off again and delete the table"
policy now; py labs/verify/audit_config.py remove "$W/now.json" "$W/off.json" "$SVC"; setp off
bt deletetable audit_test && echo "deleted audit_test"
policy after; py -c "import json,sys; print('after: auditConfigs', json.dumps(json.load(open(sys.argv[1])).get('auditConfigs', [])))" "$W/after.json"
