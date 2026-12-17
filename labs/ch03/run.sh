#!/usr/bin/env bash
# Chapter 3, your first instance: look around, create a table, write a row and read it back, with cbt and Python.
# Run from the repo root: bash labs/ch03/run.sh 2>&1 | tee labs/ch03/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"

say "1. the instance and its one cluster"
gcloud bigtable instances list --project "$BT_PROJECT" --format="table(name.basename(),displayName,state)"
gcloud bigtable clusters list --instances "$BT_INSTANCE" --project "$BT_PROJECT" --format="table(name.basename(),location.basename():label=ZONE,serveNodes:label=NODES,defaultStorageType:label=STORAGE,state)"

say "2. the tables already there (a free trial instance comes with a sample)"
bt ls

say "3. create a table with one column family, tx, keeping one version of each cell"
bt deletetable first_table 2>/dev/null || true
bt createtable first_table "families=tx:maxversions=1"
bt ls first_table

say "4. write two payments: the row key is card#<card>#<day>"
bt set first_table "card#1042#2026-12-14" tx:amount=12.50 tx:merchant=m-001
bt set first_table "card#2718#2026-12-17" tx:amount=3.20  tx:merchant=m-001

say "5. read one row by its key"
bt lookup first_table "card#1042#2026-12-14"

say "6. the same table from Python: write a third payment, read card 1042's rows"
PYTHONPATH="$REPO" py labs/ch03/first_table.py

say "7. every row, in row key order"
bt read first_table

say "8. count the rows, then delete the table"
bt count first_table
bt deletetable first_table
bt ls
