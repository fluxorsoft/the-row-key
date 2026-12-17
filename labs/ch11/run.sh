#!/usr/bin/env bash
# Chapter 11, SQL on Bigtable: GoogleSQL through execute_query in Python.
# Run from the repo root (after the chapter 6 lab): bash labs/ch11/run.sh 2>&1 | tee labs/ch11/run.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
lab() { py labs/ch11/sql.py "$@"; }

say "1. the shape of a table in SQL: the key, and a map for each family"
lab shape

say "2. columns out of the maps, and casts (one refusal is expected)"
lab columns

say "3. the key in the WHERE clause: one row, a prefix, a range"
lab keys

say "4. versions: the latest by default, history when asked"
lab versions

say "5. aggregates"
lab aggregates

say "6. what SQL on Bigtable refuses (every refusal here is expected)"
lab refused

say "7. parameters (one refusal is expected)"
lab parameters

say "8. SQL next to the data API, measured"
lab measure
