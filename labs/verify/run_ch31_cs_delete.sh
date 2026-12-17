#!/usr/bin/env bash
# Verification for chapter 31, section 31.8: can a table with a change stream enabled be deleted?
# Scratch table ch31_cs_delete (one family, change stream kept 1 day); the stream is cleared and the table deleted.
#   bash labs/verify/run_ch31_cs_delete.sh 2>&1 | tee labs/verify/run_ch31_cs_delete.out.txt
set -uo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
hide_project
T=ch31_cs_delete
g() { gcloud --project "$BT_PROJECT" "$@"; }
say "1. a scratch table with one family and a change stream kept for 1 day"
g bigtable instances tables create "$T" --instance "$BT_INSTANCE" --column-families=risk \
  --change-stream-retention-period=1d 2>&1
g bigtable instances tables describe "$T" --instance "$BT_INSTANCE" --view full \
  --format="yaml(changeStreamConfig,deletionProtection)"
say "2. delete it with the stream still on (gcloud)"
g bigtable instances tables delete "$T" --instance "$BT_INSTANCE" --quiet 2>&1
echo "exit status: $?"
say "3. and with cbt"
bt deletetable "$T" 2>&1
echo "exit status: $?"
say "4. is it still there?"
bt ls | grep -x "$T" || echo "$T: not in the table list"
say "5. clear the stream, then delete"
if bt ls | grep -qx "$T"; then
  g bigtable instances tables update "$T" --instance "$BT_INSTANCE" --clear-change-stream-retention-period 2>&1
  g bigtable instances tables delete "$T" --instance "$BT_INSTANCE" --quiet 2>&1
  echo "exit status: $?"
fi
bt ls | grep -x "$T" || echo "$T: not in the table list"
