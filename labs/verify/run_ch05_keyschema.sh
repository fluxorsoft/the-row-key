#!/usr/bin/env bash
# Verification for chapter 5, section 5.8: is a write with a key that does not conform to the row key schema refused,
# and what does SQL return then? Creates the scratch table vfy_keyschema and deletes it at the end.
#   bash labs/verify/run_ch05_keyschema.sh 2>&1 | tee labs/verify/run_ch05_keyschema.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
trap 'py labs/verify/rowkey_schema.py drop; exec >&- 2>&-; wait' EXIT
say "1. a table with a row key schema: card_id and rev_ms, both strings, delimiter #"
py labs/verify/rowkey_schema.py create
gcloud bigtable instances tables describe vfy_keyschema --instance "$BT_INSTANCE" --project "$BT_PROJECT" \
  --format="yaml(rowKeySchema)"
say "2. writes with mutate_row: one key that conforms, three that do not"
py labs/verify/rowkey_schema.py write
say "3. SQL over the table"
py labs/verify/rowkey_schema.py query
say "4. only nokey left out of line: the two other keys that do not conform deleted"
py labs/verify/rowkey_schema.py only-nokey
say "5. delete the table"
