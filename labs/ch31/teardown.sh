#!/usr/bin/env bash
# Remove everything chapter 31 can create, whatever state a run left it in, and list what is there afterwards.
# run.sh calls the same steps on exit; run this by hand only if a run was interrupted.
# Run from the repo root: bash labs/ch31/teardown.sh
set -uo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
. labs/ch31/alert_infra.sh
hide_project
alert_down
for t in ch31_drill ch31_restored; do
  g bigtable instances tables update "$t" --instance "$BT_INSTANCE" --no-deletion-protection > /dev/null 2>&1 || true
  bt deletetable "$t" > /dev/null 2>&1 && echo "deleted table $t" || true
done
g bigtable backups delete ch31-card-profile --instance "$BT_INSTANCE" --cluster "$(g bigtable clusters list --instances "$BT_INSTANCE" \
  --format='value(name.basename())')" > /dev/null 2>&1 && echo "deleted backup ch31-card-profile" || true
py labs/ch31/end_to_end.py cleanup
alert_listing
echo "tables: $(bt ls | tr '\n' ' ')"
