#!/usr/bin/env bash
# Chapter 31, a check on drill 3: does a table restored from a backup keep the garbage-collection rules of its
# families? cbt showed "<never>" for every family of the restored table; this asks the admin API directly.
# Run from the repo root: bash labs/ch31/restore_gc.sh 2>&1 | tee labs/ch31/restore_gc.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
. labs/ch31/alert_infra.sh
hide_project
CLUSTER="$(g bigtable clusters list --instances "$BT_INSTANCE" --format='value(name.basename())')"
cleanup() {
  bt deletetable ch31_restored > /dev/null 2>&1 || true
  g bigtable backups delete ch31-gc-check --instance "$BT_INSTANCE" --cluster "$CLUSTER" > /dev/null 2>&1 || true
}
trap 'cleanup; exec >&- 2>&-; wait' EXIT
g bigtable backups create ch31-gc-check --instance "$BT_INSTANCE" --cluster "$CLUSTER" --table card_profile --retention-period 7h > /dev/null 2>&1
g bigtable instances tables restore --source "projects/$BT_PROJECT/instances/$BT_INSTANCE/clusters/$CLUSTER/backups/ch31-gc-check" \
  --destination ch31_restored --destination-instance "$BT_INSTANCE" > /dev/null 2>&1
py - <<'EOF'
from google.cloud import bigtable_admin_v2 as adm
from rowkey import schema
from rowkey.clients import admin_client
admin = admin_client().table_admin_client
for table_id in ("card_profile", "ch31_restored"):
    t = admin.get_table(request={"name": schema.table_name(table_id), "view": adm.Table.View.FULL})
    rules = {name: (schema.describe_gc(f.gc_rule) if adm.GcRule.pb(f.gc_rule).WhichOneof("rule") else "no rule")
             for name, f in sorted(t.column_families.items())}
    print(f"{table_id:<14} {rules}  deletion protection {t.deletion_protection}")
EOF
echo "Google's backups page: \"A new table restored from a backup doesn't inherit the garbage collection policies of the source table.\""
